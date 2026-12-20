import os
import struct
import time

import pytest
from fastapi.testclient import TestClient

from meshmgr import probes
from meshmgr import scan as scan_mod
from meshmgr.announce import guess_os, parse_dhcp, parse_mdns, parse_ssdp
from meshmgr.config import Settings
from meshmgr.listen import Listener
from meshmgr.makers import Makers, parse
from meshmgr.notify import wanted
from meshmgr.own import windows_name
from meshmgr.profiles import model_from_name, newcomers
from meshmgr.scan import Refused
from meshmgr.web import create_app

CAM, PHONE, UNIT = "00:00:5E:00:53:10", "02:00:5E:00:53:11", "00:00:5E:00:53:01"


def name(s):
    return b"".join(bytes([len(p)]) + p.encode() for p in s.split(".")) + b"\0"


def rr(owner, kind, data, ttl=120):
    return name(owner) + struct.pack("!HHIH", kind, 1, ttl, len(data)) + data


def mdns(*records):
    return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def txt(*items):
    return b"".join(bytes([len(i)]) + i.encode() for i in items)


def client(mac, ip, **kw):
    return {"mac": mac, "ip": ip, "name": "Cam-1", "type": "camera", "wired": False, "band": "5GHz", "node": "Unit 1", **kw}


@pytest.fixture
def app(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db"))
    col = app.state.collector
    snap = {"nodes": [{"mac": UNIT, "ip": "192.168.0.2", "name": "Unit 1"}], "clients": [client(CAM, "192.168.0.20")]}
    col.store.add_snapshot(time.time(), {"nodes": [], "clients": snap["clients"]})
    col.last, col.last_ts = snap, time.time()
    return app


@pytest.fixture
def web(app):  # not used as a context manager, so no thread starts and nothing touches the network
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))


def test_mdns_answer_and_damaged_packets():
    d = mdns(rr("_googlecast._tcp.local", 12, name("x._googlecast._tcp.local")),
             rr("x._googlecast._tcp.local", 16, txt("md=Model 5", "fn=Room A\x07 TV")),
             rr("gone._ssh._tcp.local", 16, txt("a=b"), ttl=0))
    assert parse_mdns(d) == {"model": "Model 5", "announced_name": "Room A TV", "services": ["Google Cast"]}
    for i in range(len(d)):
        parse_mdns(d[:i])  # never raises
    assert parse_mdns(struct.pack("!6H", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c") == {}  # points at itself
    assert parse_mdns(probes._question([(["_ssh", "_tcp", "local"], 12)])) == {}


def test_ssdp_only_announcements():
    head = "HOST: 239.255.255.250:1900\r\nNTS: ssdp:alive\r\nSERVER: Linux UPnP/1.0 Box/2\r\nNT: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n"
    assert parse_ssdp(("NOTIFY * HTTP/1.1\r\n" + head).encode()) == {"software": "Linux UPnP/1.0 Box/2", "services": ["UPnP MediaRenderer"]}
    assert parse_ssdp(("M-SEARCH * HTTP/1.1\r\n" + head).encode()) == {}


def test_dhcp_request():
    d = bytearray(240)
    d[0:3], d[28:34], d[236:240] = b"\1\1\6", bytes.fromhex(CAM.replace(":", "")), b"\x63\x82\x53\x63"
    d += b"\x0c\x05Cam-1" + b"\x3c\x08MSFT 5.0" + b"\x37\x03\x01\x03\x06" + b"\xff"
    assert parse_dhcp(bytes(d)) == (CAM, {"hostname": "Cam-1", "vendor_class": "MSFT 5.0", "options": "1,3,6"})
    for i in range(len(d)):
        parse_dhcp(bytes(d[:i]))


def test_os_is_claimed_only_on_clear_evidence():
    assert guess_os("android-dhcp-16", None, [], "phone") == "Android 16"
    assert guess_os("MSFT 5.0", None, ["Cam-1"], "camera") is None  # cameras send this too
    assert guess_os("MSFT 5.0", None, ["Laptop-1"], "laptop") == "Windows"
    assert guess_os(None, None, ["iPhone"], "phone") == "iOS"
    assert guess_os(None, None, [None], "unknown") is None


def test_model_from_name_and_own_details(app, web):
    assert model_from_name(["PIXEL-Model-1"], "phone") == "PIXEL Model 1"
    assert model_from_name(["C999"], "camera") == "C999" and model_from_name(["C999"], "laptop") is None
    assert model_from_name(["Vivo-phone", None, "Laptop-1"], "phone") is None
    assert windows_name("Windows 10 Home", 26300) == "Windows 11 Home"
    assert windows_name("Windows 10 Home", 19045) == "Windows 10 Home"
    app.state.collector.store.add_facts(CAM, "self", {"maker": "Maker One", "model": "L1", "os": "Windows 11 Home", "cpu": "CPU-1", "ram_gb": 16})
    p = web.get(f"/api/clients/{CAM}").json()["profile"]
    assert (p["maker"], p["model"]["value"], p["os"], p["os_exact"], p["hardware"]) == \
        ("Maker One", "L1", "Windows 11 Home", "self", "CPU-1, 16 GB memory")


def test_network_chip_maker_is_not_shown_as_the_device_maker(web, tmp_path):
    (tmp_path / "makers.txt").write_text("00:00:5E\tx\tIntel Corporate\n")
    assert web.get(f"/api/clients/{CAM}").json()["profile"]["chip_maker"] == "Intel Corporate"


def test_makers_longest_prefix_wins_and_private_addresses_have_none(tmp_path):
    text = "# comment\n00:00:5E         \tShort       \tMaker One\n00:00:5E:00:50:00/36\tSub\tMaker Two\n02:00:5E\tX\tNever\n"
    assert parse(text) == {"00005E": "Maker One", "00005E005": "Maker Two", "02005E": "Never"}
    m = Makers(tmp_path / "makers.txt")
    assert m.lookup(CAM) is None and m.status() == {"entries": 0, "updated": None}
    (tmp_path / "makers.txt").write_text(text)
    m = Makers(tmp_path / "makers.txt")
    assert (m.lookup(CAM), m.lookup("00:00:5E:11:22:33"), m.lookup(PHONE)) == ("Maker Two", "Maker One", None)


def test_maker_list_is_fetched_when_missing_or_a_month_old(tmp_path):
    f = tmp_path / "makers.txt"
    assert Makers(f).due()
    f.write_text("00:00:5E\tShort\tMaker One\n")
    assert not Makers(f).due()
    old = time.time() - 31 * 86400
    os.utime(f, (old, old))
    assert Makers(f).due()


def test_new_device_alert_rules():
    known = [{"mac": CAM, "name": "Cam-1"}, {"mac": "02:00:5E:00:53:20", "name": "Phone-1"}, {"mac": "02:00:5E:00:53:21", "name": "iPhone"}]
    kinds = lambda c, k=known: [e[1] for e in newcomers([c], k)]  # noqa: E731
    assert kinds(client(CAM, "x"), []) == []  # first run: everything is new, so nothing is
    assert kinds(client(CAM, "x")) == []
    assert kinds(client(PHONE, "x", name="Phone-1")) == ["new_address"]
    assert kinds(client(PHONE, "x", name="iPhone")) == ["new_device"]  # a visitor's phone has this name too
    assert kinds(client("00:00:5E:00:53:99", "x", name="Phone-1")) == ["new_device"]
    assert wanted({"severity": "warning", "kind": "new_device"})


def test_new_device_stays_until_recognised(app, web):
    store = app.state.collector.store
    store.add_new_device(CAM, 1)
    assert [d["mac"] for d in web.get("/api/status").json()["new_devices"]] == [CAM]
    assert web.get(f"/api/clients/{CAM}").json()["new"]
    web.post(f"/api/clients/{CAM}/accept")
    assert web.get("/api/status").json()["new_devices"] == []
    store.add_new_device(CAM, 1)
    web.post(f"/api/clients/{CAM}", json={"name": "Porch"})
    assert store.new_devices() == {}


def test_announcements_reach_the_right_card(app, web):
    col = app.state.collector
    li = Listener("http://192.168.0.1", col)
    d = mdns(rr("Cam-1._airplay._tcp.local", 16, txt("model=M1")))
    li.handle("mDNS", d, "192.168.0.77")  # nobody has this address
    assert col.store.facts() == {}
    li.handle("mDNS", d, "192.168.0.20")
    assert web.get(f"/api/clients/{CAM}").json()["profile"]["model"] == {"value": "M1", "source": "mDNS"}
    assert web.get("/api/clients").json()[0]["profile"]["services"] == ["AirPlay"]
    col.last_ts -= 3600  # an old list may match the address to the wrong device
    assert col.mac_at("192.168.0.20", 300) is None


def test_labels_are_saved_outside_the_database(app, web, tmp_path):
    web.post(f"/api/clients/{CAM}/labels", json={"owner": "Person A", "room": "Room A", "other": "x"})
    assert web.get(f"/api/clients/{CAM}").json()["profile"]["labels"] == {"owner": "Person A", "room": "Room A"}
    (tmp_path / "devices.json").write_text("{broken")
    assert web.post(f"/api/clients/{CAM}/labels", json={"owner": "B"}).status_code == 500
    assert (tmp_path / "devices.json").read_text() == "{broken"


def test_scan_refuses_units_old_lists_and_parallel_runs(app, web, monkeypatch):
    col, sc = app.state.collector, app.state.scanner
    for ip in ("192.168.0.1", "192.168.0.2", "8.8.8.8", "127.0.0.1", None):
        col.last["clients"][0]["ip"] = ip
        with pytest.raises(Refused):
            sc.target(CAM)
    col.last["clients"][0]["ip"] = "192.168.0.20"
    col.node_ips["00:00:5E:00:53:02"] = "192.168.0.20"  # last address of a unit that is offline
    with pytest.raises(Refused):
        sc.target(CAM)
    col.node_ips.clear()
    assert sc.target(CAM) == "192.168.0.20"
    sc.running = PHONE
    assert web.post(f"/api/clients/{CAM}/scan", json={}).status_code == 409
    sc.running = None
    assert web.post(f"/api/clients/{CAM}/scan").status_code == 422  # a plain cross-site form can't start one
    col.last_ts -= 3600
    with pytest.raises(Refused):
        sc.target(CAM)


def test_scan_result_is_shown(app, web, monkeypatch):
    sc, tried = app.state.scanner, []
    monkeypatch.setattr(scan_mod, "AT_ONCE_GENTLE", 1)
    monkeypatch.setattr(scan_mod, "AT_ONCE", 1)
    monkeypatch.setattr(scan_mod, "port_detail", lambda ip, p: ["says hello"])
    monkeypatch.setattr(scan_mod, "_try_port", lambda ip, p: tried.append((ip, p)) or p == 554)
    monkeypatch.setattr(scan_mod, "ping_ttl", lambda ip: None)
    monkeypatch.setattr(scan_mod, "identify", lambda ip, ports: {"model": "M2", "details": [["Firmware", "1.2"]]})
    sc._run(CAM, "192.168.0.20")
    p = web.get(f"/api/clients/{CAM}").json()["profile"]
    assert [x["port"] for x in p["scan"]["ports"]] == [554] and p["model"] == {"value": "M2", "source": "scan"}
    assert p["scan"]["ports"][0]["detail"] == ["says hello"] and p["scan"]["details"] == [["Firmware", "1.2"]]
    assert 9100 not in scan_mod.PORTS  # printers print what arrives there
    assert len(tried) == len(scan_mod.PORTS) and {ip for ip, _ in tried} == {"192.168.0.20"}
    sc._last[CAM] = time.monotonic()
    assert "minute ago" in web.post(f"/api/clients/{CAM}/scan", json={}).json()["detail"]


def test_scan_all_goes_one_by_one_and_can_be_stopped(app, web, monkeypatch):
    col, sc, seen = app.state.collector, app.state.scanner, []
    col.last["clients"] += [client(PHONE, "192.168.0.21"), client("00:00:5E:00:53:30", "192.168.0.2"), client("00:00:5E:00:53:31", None)]
    monkeypatch.setattr(scan_mod, "AT_ONCE_GENTLE", 1)
    monkeypatch.setattr(scan_mod, "AT_ONCE", 1)
    monkeypatch.setattr(scan_mod, "port_detail", lambda ip, p: ["says hello"])
    monkeypatch.setattr(scan_mod, "ping_ttl", lambda ip: 64)
    monkeypatch.setattr(scan_mod, "identify", lambda ip, ports: {})
    monkeypatch.setattr(scan_mod, "_try_port", lambda ip, p: seen.append(ip) or False)
    monkeypatch.setattr(scan_mod, "_spawn", lambda work, what: work(what))
    assert web.post("/api/scan", json={}).status_code == 200
    n = len(scan_mod.PORTS)
    assert seen == ["192.168.0.20"] * n + ["192.168.0.21"] * n  # the mesh unit's address is left out
    b = web.get("/api/status").json()["scan"]
    assert (b["active"], b["total"], b["done"], b["stopped"], sc.running) == (False, 2, 2, False, None)
    seen.clear()
    before = col.store.facts()[CAM]["scan"]["ts"]
    monkeypatch.setattr(scan_mod, "_try_port", lambda ip, p: seen.append(ip) or sc.cancel() or False)
    web.post("/api/scan", json={})
    assert len(seen) == 1 and sc.batch["stopped"] and sc.batch["done"] == 0
    assert col.store.facts()[CAM]["scan"]["ts"] == before
    sc.batch["active"] = True
    assert web.post("/api/scan", json={}).status_code == 409
    assert "Another scan" in web.post(f"/api/clients/{CAM}/scan", json={}).json()["detail"]


def test_answers_of_devices_are_read_and_damage_never_raises():
    pair = lambda k, v: struct.pack("<HH", k, len(v) * 2) + v.encode("utf-16-le")  # noqa: E731
    info = pair(1, "LAPTOP-1") + pair(2, "LAPTOP-1") + bytes(4)
    ntlm = b"NTLMSSP\0" + struct.pack("<I", 2) + bytes(28) + struct.pack("<HHI", len(info), len(info), 56) + struct.pack("<BBH4s", 10, 0, 22631, b"") + info
    assert probes.parse_ntlm(b"xx" + ntlm) == {"os": "Windows 11 or Server (build 22631)", "name": "LAPTOP-1", "details": [["Computer name", "LAPTOP-1"]]}
    nb = bytes(56) + b"\x02" + b"LAPTOP-1".ljust(15) + b"\0\x04\0" + b"GROUP-1".ljust(15) + b"\0\x84\0"
    assert probes.parse_netbios(nb)["details"] == [["Computer name", "LAPTOP-1"], ["Workgroup", "GROUP-1"]]
    cam = b"<d:Scopes>onvif://www.onvif.org/name/Cam%201 onvif://www.onvif.org/hardware/M9</d:Scopes>"
    assert (probes.parse_onvif(cam)["model"], probes.parse_onvif(cam)["name"]) == ("M9", "Cam 1")
    tp = bytes(16) + b'{"result": {"device_model": "M8", "device_type": "CAMERA", "firmware_version": "1.0"}}'
    assert probes.parse_tplink(tp)["model"] == "M8" and probes.parse_tplink(b"junk") == {}
    ipp = b"\1\1\0\0\0\0\0\1\4" + b"\x41" + struct.pack("!H", 22) + b"printer-make-and-model" + struct.pack("!H", 4) + b"P-10" + b"\3"
    assert probes.parse_ipp(ipp)["model"] == "P-10"
    assert probes.parse_upnp("<manufacturer>A &amp; B</manufacturer><modelName>TV 1</modelName>") == {"maker": "A & B", "model": "TV 1"}
    for f, d in ((probes.parse_ntlm, ntlm), (probes.parse_netbios, nb), (probes.parse_tplink, tp), (probes.parse_ipp, ipp)):
        for i in range(len(d)):
            f(d[:i])
    assert probes.system_from_banner(["SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3"]) == "Debian 12"
    assert probes.describe_page({"body": "<title>Room A</title>", "server": "box", "status": 200}) == ['"Room A"', "server box", "answer 200"]


def test_both_connections_of_a_device_count(app, web):
    store, NEW = app.state.collector.store, "00:00:5E:00:53:12"
    store.set_links({NEW: NEW, PHONE: NEW})
    store.add_snapshot(time.time(), {"nodes": [], "clients": [client(NEW, "192.168.0.20", type="unknown"), client(PHONE, "192.168.0.21", type="laptop")]})
    store.add_facts(NEW, "scan", {"ports": [{"port": 445, "what": "x", "detail": []}], "answered": True, "tried": 9}, replace=True)
    store.add_facts(PHONE, "scan", {"ports": [], "answered": False, "tried": 9}, replace=True)
    d = web.get(f"/api/clients/{NEW}").json()
    assert [p["port"] for p in d["profile"]["scan"]["ports"]] == [445] and d["profile"]["scan"]["answered"]
    assert d["type"] == d["profile"]["type"] == "laptop"
