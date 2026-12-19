from fastapi.testclient import TestClient

from meshmgr.config import Settings
from meshmgr.links import device_ids, own_cable_speeds
from meshmgr.parse import normalise
from meshmgr.web import create_app, load_switch
from tests.test_parse_events import UNIT_A, MAIN, raw


def row(mac, name, wired, type_="laptop", online=1):
    return {"mac": mac, "name": name, "wired": wired, "type": type_, "online": online}


def host(m, name="Laptop-1", **kw):
    return {"physAddress": m, "hostName": name, "IPAddress": "192.168.0.2", "active": "1", "X_TP_LanConnType": "0",
            "interfaceType": "Ethernet", "layer1Interface": "Device.Ethernet.Interface.2.", **kw}


def test_a_laptop_on_cable_and_wifi_is_one_device():
    ids = device_ids([row("B", "Laptop-1", 1), row("A", "Laptop-1", 0)], {})
    assert ids == {"A": "A", "B": "A"}


def test_two_cameras_with_the_same_name_stay_separate():
    for wired in (0, 1):
        ids = device_ids([row("A", "C200", 0, "camera"), row("B", "C200", wired, "camera")], {})
        assert ids == {"A": "A", "B": "B"}


def test_two_laptops_with_the_same_name_stay_separate():
    ids = device_ids([row("A", "PC", 0), row("B", "PC", 0), row("C", "PC", 1)], {})
    assert len(set(ids.values())) == 3


def test_the_persons_choice_wins():
    rows = [row("A", "Laptop-1", 0), row("B", "Laptop-1", 1), row("C", "C200", 0, "camera"), row("D", "x", 1, "camera")]
    ids = device_ids(rows, {"A": "A", "B": "B", "C": "C", "D": "C"})
    assert ids == {"A": "A", "B": "B", "C": "C", "D": "C"}


def test_cabled_device_only_in_the_address_table_is_shown():
    r = raw()
    r["DEV2_HOST_ENTRY"] = [
        host("00:00:5E:00:53:11"),
        host("00:00:5E:00:53:12", active="0"),                 # unplugged
        host("00:00:5E:00:53:13", interfaceType="Wi-Fi"),      # Wi-Fi behind a cabled unit
        host("00:00:5E:00:53:14", X_TP_LanConnType="3"),       # Wi-Fi
        host("02:00:5E:00:53:21"),                             # private MAC: a phone or tablet
        host(UNIT_A, "Room A"), host("AA:AA:AA:AA:AA:01")]
    snap = normalise(r)
    main = next(n for n in snap["nodes"] if n["mac"] == MAIN)
    wired = [c for c in main["client_list"] if c["wired"]]
    assert [(c["mac"], c["name"], c["rate_mbps"]) for c in wired] == [("00:00:5E:00:53:11", "Laptop-1", None)]
    assert main["clients_wired"] == 1 and sum(c["mac"] == "AA:AA:AA:AA:AA:01" for c in snap["clients"]) == 1


def test_own_cable_speeds_never_fails():
    assert all(len(m) == 17 and s > 0 for m, s in own_cable_speeds().items())


def test_join_rename_and_separate(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db"))
    store = app.state.collector.store
    store.add_snapshot(1.0, {"nodes": [], "clients": [
        {"mac": "AA:00", "name": "tv", "type": "tv", "wired": True, "node": "Main"},
        {"mac": "BB:00", "name": "TV-wifi", "type": "tv", "wired": False, "node": "Unit 2", "band": "5GHz"}]})
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert len(c.get("/api/clients/AA:00").json()["links"]) == 1
    assert c.post("/api/clients/AA:00/join", json={"with": "BB:00"}).status_code == 200
    c.post("/api/clients/BB:00", json={"name": "Living room TV", "type": "tv"})
    for m in ("AA:00", "BB:00"):
        d = c.get(f"/api/clients/{m}").json()
        assert len(d["links"]) == 2 and d["custom_name"] == "Living room TV" and d["online"]
    c.post("/api/clients/AA:00/separate")
    assert len(c.get("/api/clients/AA:00").json()["links"]) == 1
    assert c.post("/api/clients/AA:00/join", json={"with": "nope"}).status_code == 404


def test_switch_file(tmp_path):
    f = tmp_path / "switch.json"
    assert load_switch(f) is None
    f.write_text("{broken")
    assert load_switch(f) is None
    f.write_text('{"name": "SW", "uplink": {"to": "Main", "port": 4}, "ports": [{"port": 1, "run": "A", "to": "Unit 2"}]}')
    assert load_switch(f)["ports"][0] == {"port": 1, "run": "A", "to": "Unit 2", "note": None}
    assert load_switch(f)["panel"] is None
    f.write_text('{"name": "SW", "uplink": {"to": "Main", "port": 4}, "ports": [], "panel": {"name": "Box", '
                 '"ports": [{"port": 5, "run": "Unit 2", "switch": 2}, {"port": 6, "to": "Unit 1"}]}}')
    assert [p["switch"] for p in load_switch(f)["panel"]["ports"]] == [2, None]
    assert load_switch(f)["panel"]["ports"][1]["to"] == "Unit 1"


def test_a_lost_type_does_not_split_a_computer(tmp_path):
    from meshmgr.store import Store
    assert len(set(device_ids([row("A", "PC", 0, "computer"), row("B", "PC", 1, "unknown")], {}).values())) == 1
    assert len(set(device_ids([row("A", "X", 0, "unknown"), row("B", "X", 1, "unknown")], {}).values())) == 2
    store = Store(tmp_path / "t.db")
    for ts, type_ in ((1.0, "computer"), (2.0, "unknown")):
        store.add_snapshot(ts, {"nodes": [], "clients": [{"mac": "A", "name": "PC", "type": type_, "wired": True}]})
    assert store.clients()[0]["type"] == "computer"


def test_main_unit_ports_show_their_negotiated_speed():
    r = raw()
    port = {"enable": "1", "status": "Up", "upstream": "0", "X_TP_IfNameAlias": "LAN1", "maxBitRate": "10000"}
    r["DEV2_ETH_INTF"] = [
        {**port, "enable": "0", "X_TP_IfNameAlias": "LAN"},
        port,
        {**port, "X_TP_IfNameAlias": "LAN2", "status": "Down", "maxBitRate": "-1"},
        {**port, "X_TP_IfNameAlias": "EWAN", "upstream": "1", "maxBitRate": "2500"}]
    main = next(n for n in normalise(r)["nodes"] if n["role"] == "main")
    assert main["ports"] == [
        {"name": "LAN1", "wan": False, "up": True, "rate_mbps": 10000},
        {"name": "LAN2", "wan": False, "up": False, "rate_mbps": None},
        {"name": "Internet port", "wan": True, "up": True, "rate_mbps": 2500}]


def test_main_unit_ports_are_empty_when_the_router_does_not_send_them():
    assert next(n for n in normalise(raw())["nodes"] if n["role"] == "main")["ports"] == []
