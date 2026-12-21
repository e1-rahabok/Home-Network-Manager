import pytest

from meshmgr import events
from meshmgr.parse import normalise, pick, rcpi_to_dbm
from meshmgr.router import ReadOnlyViolation, _guard
from tplinkrouterc6u.client.ex import TPLinkEXClient


MAIN, UNIT_A, UNIT_B = "00:00:5E:00:53:01", "00:00:5E:00:53:02", "00:00:5E:00:53:03"


def apdev(stack, m, ip, name, fw, ctrl="0", link="", parent="", rate="0", rcpi="0", up="5000", active="1"):
    # Field names as the HB710 returns them (firmware Build 240827 / 260721).
    return {"stack": stack, "MACAddress": m, "X_TP_IPAddress": ip, "X_TP_HostName": name,
            "softwareVersion": fw, "X_TP_IsController": ctrl, "backhaulLinkType": link,
            "backhaulMACAddress": parent, "X_TP_LinkRate": rate, "backhaulSignalStrength": rcpi,
            "X_TP_UpTime": up, "X_TP_Active": active, "X_TP_Band": "6GHz" if link == "Wi-Fi" else ""}


def raw(fw_b="0.5.0", b_uptime="5000", b_online="1"):
    return {
        "DEV2_DEV_INFO": [{"modelName": "HB710", "softwareVersion": "0.2.0", "upTime": "90000"}],
        "DEV2_WIFI_APDEV": [
            apdev("1,0,0,0,0,0", MAIN, "192.168.0.1", "Main", "0.2.0", ctrl="1"),
            apdev("2,0,0,0,0,0", UNIT_A, "192.168.0.4", "Room A", "0.2.0", link="Ethernet",
                  parent=MAIN, rate="100", rcpi="255"),
            apdev("3,0,0,0,0,0", UNIT_B, "192.168.0.7", "Room B", fw_b, link="Wi-Fi", parent=MAIN,
                  rate="648", rcpi="100", up=b_uptime, active=b_online),
        ],
        "DEV2_WIFI_APDEV_ASSOCDEV": [
            {"stack": "1,2,1,1,0,0", "X_TP_ApDeviceMac": MAIN, "MACAddress": "AA:AA:AA:AA:AA:01", "active": "1"},
            {"stack": "3,2,1,1,0,0", "X_TP_ApDeviceMac": UNIT_B, "MACAddress": "AA:AA:AA:AA:AA:02", "active": "1"},
            {"stack": "3,2,1,2,0,0", "X_TP_ApDeviceMac": UNIT_B, "MACAddress": "AA:AA:AA:AA:AA:03", "active": "0"},
        ],
        "DEV2_WIFI_APDEV_ETHASSOCDEV": [
            {"APDeviceMACAddress": UNIT_A, "MACAddress": "AA:AA:AA:AA:AA:04", "active": "0", "linkSpeed": "1000"},
            {"APDeviceMACAddress": MAIN, "MACAddress": UNIT_A, "active": "0", "linkSpeed": "100"},
            {"APDeviceMACAddress": MAIN, "MACAddress": "AA:AA:AA:AA:AA:05", "active": "0", "linkSpeed": "0"},
        ],
        "FW_AUTO_UPGRADE": [{"enable": "1", "retryCount": "2", "retryLimit": "5",
                             "retryYear": "2026", "retryMonth": "11", "retryDay": "25"}],
    }

def test_pick_is_lenient():
    assert pick({"X_TP_HostName": "a"}, "hostname") == "a"
    assert pick({"x": ""}, "x", default=1) == 1


def test_rcpi():
    assert rcpi_to_dbm("100") == -60
    assert rcpi_to_dbm("-55") == -55


def test_normalise_nodes():
    snap = normalise(raw())
    by = {n["name"]: n for n in snap["nodes"]}
    assert by["Main"]["role"] == "main"
    assert by["Room A"]["backhaul"] == "ethernet"
    assert by["Room A"]["backhaul_rate_mbps"] == 100
    assert by["Room A"]["clients_wired"] == 1
    assert by["Room B"]["backhaul"] == "wifi"
    assert by["Room B"]["backhaul_rate_mbps"] == 648
    assert by["Room B"]["parent_name"] == "Main"
    assert by["Main"]["clients_wired"] == 0  # the satellite on its port is not a client
    assert by["Room B"]["backhaul_signal_dbm"] == -60
    assert by["Room B"]["clients_wifi"] == 1
    assert snap["firmware"]["mismatch"] is True
    assert snap["firmware"]["auto_upgrade"] is True
    assert snap["firmware"]["auto_upgrade_last_retry"] == "2026-11-25"


def test_events_detect_changes():
    a = normalise(raw())
    first = {k for _, k, _, _ in events.diff(None, a)}
    assert "firmware_mismatch" in first
    b = normalise(raw(fw_b="0.2.0", b_uptime="30", b_online="0"))
    kinds = {k for _, k, _, _ in events.diff(a, b)}
    assert {"node_restarted", "node_offline", "firmware_changed", "firmware_aligned"} <= kinds
    # an unchanged slow link is reported once, not on every poll
    wired = {}
    assert "slow_ethernet" in {k for _, k, _, _ in events.track_wired(wired, a, 1)}
    assert events.track_wired(wired, a, 2) == []


@pytest.mark.parametrize("op,oid", [("so", "DEV2_WIFI"), ("op", "ACT_REBOOT"), ("add", "X"), ("del", "X"),
                                    ("do", "FW_AUTO_UPGRADE"), ("cgi", "/cgi/softup")])
def test_guard_blocks_writes(op, oid):
    with pytest.raises(ReadOnlyViolation):
        _guard([TPLinkEXClient.ActItem(op, oid)])


def test_guard_allows_only_the_band_steering_switch():
    act = TPLinkEXClient.ActItem
    _guard([act("so", "DEV2_WIFI_BANDSTEERING", attrs=['"enable":"0"'])])
    for bad in (act("so", "DEV2_WIFI_BANDSTEERING"), act("so", "DEV2_WIFI_BANDSTEERING", attrs=['"enable":"2"']),
                act("so", "DEV2_WIFI_BANDSTEERING", attrs=['"enable":"0"', '"x":"1"']),
                act("so", "DEV2_WIFI_BANDSTEERING", stack="1,0,0,0,0,0", attrs=['"enable":"0"']),
                act("so", "DEV2_X_TP_EASYMESH", attrs=['"enable":"0"'])):
        with pytest.raises(ReadOnlyViolation):
            _guard([bad])


def test_guard_allows_only_the_5ghz_name():
    act = lambda *attrs, stack="2,0,0,0,0,0": TPLinkEXClient.ActItem("so", "DEV2_ADT_WIFI_COMMON", stack=stack, attrs=list(attrs))
    _guard([act('"primarySSID":"Home"')])
    for bad in (act(), act('"primarySSID":""'), act('"primaryPSK":"x"'), act('"primarySSID":"Home","primaryEnable":"0"'),
                act('"primarySSID":"Home"', '"primaryEnable":"0"'), act('"primarySSID":"Home"', stack="1,0,0,0,0,0")):
        with pytest.raises(ReadOnlyViolation):
            _guard([bad])


def test_guard_allows_reads():
    _guard([TPLinkEXClient.ActItem("gl", "DEV2_WIFI_APDEV"), TPLinkEXClient.ActItem("go", "DEV2_DEV_INFO"),
            TPLinkEXClient.ActItem("cgi", "/cgi/logout")])


def test_device_types():
    from meshmgr.devices import classify
    assert classify("C200") == "camera"
    assert classify("C320WS") == "camera"
    assert classify("iPhone") == "phone"
    assert classify("iPad") == "tablet"
    assert classify("Laptop-1") == "laptop"
    assert classify("Mac", "0A:11:22:33:44:55") == "laptop"
    assert classify("", "0A:11:22:33:44:55") == "phone"  # private MAC
    assert classify("EPSON123456") == "printer"
    assert classify("", "00:11:22:33:44:55") == "unknown"


def test_client_list_per_node():
    by = {n["name"]: n for n in normalise(raw())["nodes"]}
    unit_b = by["Room B"]["client_list"]
    assert [c["mac"] for c in unit_b] == ["AA:AA:AA:AA:AA:02"]
    assert unit_b[0]["wired"] is False
    wired = by["Room A"]["client_list"]
    assert wired[0]["wired"] is True and wired[0]["rate_mbps"] == 1000


def test_unvetted_object_refused():
    import pytest
    from meshmgr.router import HB710, UnvettedObject
    r = HB710("https://192.168.0.1", "user", "x")
    with pytest.raises(UnvettedObject):
        r.read("WIFI_RADIO_STATS")


def test_store_series_and_clients(tmp_path):
    from meshmgr.store import Store
    s = Store(tmp_path / "t.db")
    snap = {"nodes": [{"mac": "AA", "key": "1", "name": "Main", "ip": "1.1.1.1", "role": "main", "online": True,
                       "firmware": "f", "backhaul": None, "backhaul_rate_mbps": None, "backhaul_signal_dbm": None,
                       "uptime_s": 1, "clients": 1, "clients_wifi": 1, "clients_wired": 0,
                       "radios": [{"band": "5GHz", "channel": 36, "width": "80MHz", "util_pct": 20, "noise": 4, "clients": 1}]}],
            "clients": [{"mac": "BB", "name": "Phone", "type": "phone", "node": "Main", "band": "5GHz", "wired": False,
                         "signal_dbm": -50, "rate_mbps": 600, "rx_bytes": 10, "tx_bytes": 20}]}
    s.add_snapshot(100.0, snap)
    snap["clients"][0].update(rx_bytes=110, tx_bytes=420)
    s.add_snapshot(160.0, snap)
    assert s.clients()[0]["online"] == 1
    assert s.client_traffic(0) == {"BB": {"up_bytes": 100, "down_bytes": 400}}
    out = s.series("radio_samples", "util_pct", 0, 200)
    assert list(out) == ["Main 5GHz"]
    s.set_override("BB", "Dad's phone", "phone")
    assert s.clients()[0]["custom_name"] == "Dad's phone"


def test_client_roam_event():
    from meshmgr.events import client_diff
    a = [{"mac": "BB", "name": "Phone", "node": "Main", "band": "5GHz"}]
    b = [{"mac": "BB", "name": "Phone", "node": "Unit 2", "band": "6GHz"}]
    assert client_diff(a, b)[0][1] == "client_roamed"
    assert client_diff(a, [])[0][1] == "client_disconnected"


def _sat(uptime, ip="192.168.0.5"):
    return {"nodes": [{"mac": "AA", "key": "1", "name": "Unit 1", "role": "satellite", "ip": ip, "uptime_s": uptime}],
            "firmware": {"mismatch": False, "versions": []}}


def test_placeholder_uptime_is_not_a_restart_but_a_real_one_is():
    from meshmgr.events import diff, settle
    a, b, same, real = _sat(5000), _sat(0, "192.168.0.1"), _sat(5100), _sat(40)
    settle(a, b)
    assert b["nodes"][0]["ip"] is None
    assert diff(a, b) == []
    assert diff(b, same) == []
    assert [e[1] for e in diff(b, real)] == ["node_restarted"]


def test_sleep_is_a_gap_not_an_outage_and_node_ip_wins(tmp_path, monkeypatch):
    from meshmgr import collector as c
    from meshmgr.config import Settings
    from meshmgr.store import Store
    s = Settings()
    s.extra_ping = {"192.168.0.4": "Unit 1", "192.168.0.50": "NAS"}
    s.internet_targets = {}
    col = c.Collector(s, Store(tmp_path / "t.db"))
    col.last = _sat(5000)
    assert set(col.ping_targets()) == {"192.168.0.1", "192.168.0.5", "192.168.0.50"}
    now = [1000.0]
    monkeypatch.setattr(c.time, "time", lambda: now[0])
    monkeypatch.setattr(c, "ping_all", lambda targets: {ip: None for ip in targets})
    col.ping_once()
    now[0] += 9000
    col.ping_once()
    assert [e["kind"] for e in col.store.events(since=1)] == ["monitor_gap"]
    for _ in range(3):
        now[0] += 15
        col.ping_once()
    assert "unreachable" in [e["kind"] for e in col.store.events(since=1)]


def test_old_traffic_history_is_corrected_once(tmp_path):
    from meshmgr.store import Store
    s = Store(tmp_path / "t.db")
    s._exec("INSERT INTO node_samples (ts, name, down_kbps, up_kbps) VALUES (1, 'Main', 800, 80)")
    s._exec("PRAGMA user_version = 0")
    s.db.close()
    for _ in range(2):
        s = Store(tmp_path / "t.db")
        assert s._query("SELECT down_kbps, up_kbps FROM node_samples") == [{"down_kbps": 100, "up_kbps": 10}]
        s.db.close()


def test_traffic_is_taken_as_kbits():
    r = raw()
    r["DEV2_WIFI_APDEV"][0]["X_TP_DownSpeed"] = "1500"
    assert 1500 in [n["down_kbps"] for n in normalise(r)["nodes"]]


def test_offline_node_keeps_its_last_address_by_mac(tmp_path):
    import meshmgr.collector as c
    from meshmgr.config import Settings
    from meshmgr.store import Store
    s = Settings()
    s.extra_ping = {"192.168.0.4": "Unit 1"}
    store = Store(tmp_path / "t.db")
    node = {"mac": "AA", "name": "Unit 1", "ip": "192.168.0.3"}
    store.set_kv("last_snapshot", {"nodes": [node]})
    col = c.Collector(s, store)
    col.last = {"nodes": [{**node, "ip": None}]}
    t = col.ping_targets()
    assert t["192.168.0.3"] == "Unit 1" and "192.168.0.4" not in t
    store.set_kv("last_snapshot", {"nodes": [{**node, "ip": None}]})
    assert "192.168.0.3" in c.Collector(s, store).ping_targets()
    col.last = {"nodes": [{**node, "ip": None}, {"mac": "BB", "name": "Unit 2", "ip": "192.168.0.3"}]}
    assert col.ping_targets()["192.168.0.3"] == "Unit 2"


def test_missing_signal_is_unknown():
    from meshmgr.parse import rcpi_to_dbm
    assert rcpi_to_dbm("0") is None and rcpi_to_dbm("80") == -70


def test_router_says_offline_but_unit_answers_ping(tmp_path):
    import meshmgr.collector as c
    from meshmgr.config import Settings
    from meshmgr.events import diff
    from meshmgr.store import Store
    col = c.Collector(Settings(), Store(tmp_path / "t.db"))
    for rtt, want in ((4.0, "node_unlisted"), (None, "node_offline")):
        was, now = normalise(raw()), normalise(raw(b_online="0"))
        unit_b = next(n for n in now["nodes"] if n["online"] is False)
        col.node_ips = {unit_b["mac"]: "192.168.0.3"}
        col.ping_last, col.ping_last_ts = {"192.168.0.3": rtt}, 1000.0
        unit_b["ip"] = None
        col._mark_answering(now, 1005.0)
        assert [e[1] for e in diff(was, now) if e[1] in ("node_offline", "node_unlisted")] == [want]
