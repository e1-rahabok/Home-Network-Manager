from datetime import timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from meshmgr import logs as lg
from meshmgr.config import Settings
from meshmgr.router import HB710
from meshmgr.store import Store
from meshmgr.web import create_app

TZ = timezone(timedelta(hours=8))
A, B, UNIT, GUEST = "00:00:5E:00:53:01", "00:00:5E:00:53:02", "00:00:5E:11:22:10", "02:00:5E:00:53:99"
T0 = 1797724000.0  # 2026-12-20 07:46:40 in TZ
LOG = f"""0
2024-08-27 00:01:29 [5] System: Enable IPv4 SPI Firewall
2026-12-20 07:00:00 [5] DHCPD: Recv REQUEST from {A}
2026-12-20 07:00:00 [5] DHCPD: REQUEST ip 200a8c0 already reserved by {B}
2026-12-20 07:00:00 [5] DHCPD: Send NAK
2026-12-20 07:00:00 [5] DHCPD: Recv DISCOVER from {A}
2026-12-20 07:00:00 [5] DHCPD: Send OFFER with ip 192.168.0.9
2026-12-20 07:00:00 [5] DHCPD: Send OFFER with ip 192.168.0.9
2026-12-20 07:30:00 [5] DHCPD: Send OFFER with ip 192.168.0.9
2026-12-20 07:30:05 [3] System: made-up error
"""
CLIENTS = [{"mac": A, "device": A, "name": "Laptop-1", "custom_name": None}, {"mac": B, "device": B, "name": "Phone-1", "custom_name": "My phone"}]
NODES = [{"mac": UNIT, "name": "Main", "role": "main"}]


def test_parse_clock_owner_and_hex_address():
    rows = lg.parse_log(LOG, T0, TZ)
    assert len(rows) == 9
    assert (rows[0]["clock"], rows[0]["ts"]) == (0, rows[1]["ts"])  # a line from before the clock was set
    assert "ip 192.168.0.2 already reserved" in rows[2]["message"]
    assert [r["mac"] for r in rows[1:8]] == [A] * 7  # also the late OFFER, by its address
    assert [r["n"] for r in rows[5:7]] == [1, 2]
    assert lg.parse_log("0\n2024-08-27 00:01:29 [5] System: x\n", T0, TZ) == []  # no real time yet
    assert lg.utc_offset({"DEV2_WIFI_APDEV_ASSOCDEV": [{"associationTime": "2026-12-20T08:55:45+08:00"}]}) == TZ


def test_reading_the_log_again_adds_only_new_lines(tmp_path):
    s = Store(tmp_path / "t.db")
    s.add_router_log(lg.parse_log(LOG, T0, TZ))
    later = "\n".join(LOG.splitlines()[3:]) + f"\n2026-12-20 07:40:00 [5] DHCPD: Recv DISCOVER from {B}\n"
    s.add_router_log(lg.parse_log(later, T0, TZ))  # the oldest lines have left the router's log
    assert len(s.router_log(0)) == 10


def entries(text="", events=(), new=()):
    names = lg.Names(CLIENTS, NODES, set(new))
    router = [{**r, "id": i} for i, r in enumerate(lg.parse_log(text, T0, TZ), 1)]
    es = lg.merge([{"id": i, "ts": ts, "severity": sev, "kind": kind, "subject": sub, "message": kind}
                   for i, (ts, sev, kind, sub) in enumerate(events, 1)], router, names)
    return es, lg.flag(es, names)


def line(i, text):
    return f"2026-12-20 06:{i:02d}:00 [5] {text}\n"


def test_findings():
    es, f = entries(LOG)
    assert [(x["rule"], x["name"], x["count"]) for x in f] == [("clash", "Laptop-1", 1)]
    assert next(e for e in es if "made-up" in e["message"])["level"] == "error"
    assert entries("".join(line(i, f"DHCPD: Recv DISCOVER from {A}") for i in range(5)))[1] == []
    assert entries("".join(line(i, f"DHCPD: Recv DISCOVER from {A}") for i in range(6)))[1][0]["rule"] == "asking"
    # The same requests right after a restart are normal.
    boot = "2024-08-27 00:01:29 [5] System: Enable IPv4 SPI Firewall\n"
    assert entries(boot + "".join(line(i, f"DHCPD: Recv DISCOVER from {A}") for i in range(6)))[1] == []
    assert entries(line(1, f"DHCPD: Recv DISCOVER from {GUEST}"))[1][0]["rule"] == "stranger"
    assert entries(line(1, "DHCPD: Recv DISCOVER from 02:01:5E:11:22:13"))[1] == []  # another address of the main unit
    assert entries(line(1, "HTTPD: admin login failed from 192.168.0.9"))[1][0]["rule"] == "login"
    assert entries(line(1, "System: Enable IPv4 SPI Firewall"))[1] == []


def test_moves_count_only_when_close_together():
    move = lambda gap, n: [(T0 - i * gap, "client", "client_roamed", B) for i in range(n)]
    assert entries(events=move(60, 8))[1][0]["title"] == "Keeps moving between units or bands"
    assert entries(events=move(60, 8))[1][0]["name"] == "My phone"
    assert entries(events=move(600, 8))[1] == []


def test_a_new_device_is_flagged_until_it_is_recognised():
    events = [(T0, "warning", "new_device", B)]
    assert entries(events=events, new=[B])[1][0]["rule"] == "new"
    assert entries(events=events)[1] == []


def test_api_counts_and_filters(tmp_path):
    import time
    app = create_app(Settings(db_path=tmp_path / "t.db"))
    col, now = app.state.collector, time.time()
    col.last = {"nodes": NODES, "clients": []}
    col.store.add_snapshot(now, {"nodes": [], "clients": [{"mac": A, "name": "Laptop-1", "wired": False, "type": "laptop"}]})
    col.store.add_event("critical", "unreachable", "Main router", "no answer", now)
    col.store.add_event("client", "client_roamed", A, "moved", now)
    col.store.add_event("critical", "login_failed", "router", "rejected", now)
    col.store.add_event("warning", "weak_backhaul", "Main", "old", now - 7200)
    c = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    r = c.get("/api/logs?minutes=60").json()
    assert r["counts"] == {"total": 3, "error": 2, "warning": 0, "info": 1, "suspicious": 1}
    assert sum(b["error"] for b in r["chart"]) == 2
    assert {d["name"]: d["total"] for d in r["devices"]} == {"Main": 2, "Laptop-1": 1}
    assert [e["kind"] for e in c.get(f"/api/logs?minutes=60&device={A}").json()["entries"]] == ["client_roamed"]
    assert [e["kind"] for e in c.get("/api/logs?minutes=60&level=suspicious").json()["entries"]] == ["login_failed"]
    assert c.get("/api/logs?minutes=60&source=router").json()["counts"]["total"] == 0
    assert c.get("/api/logs?minutes=180&q=OLD").json()["matching"] == 1


class FakeClient:
    def __init__(self):
        self.calls = []

    def _request(self, url, method="POST"):
        self.calls.append((method, url))
        return 200, LOG


def test_log_is_fetched_with_two_fixed_reads():
    r = HB710("https://192.168.0.1", "user", "x")
    with pytest.raises(RuntimeError):
        r.read_log()
    r.client = FakeClient()
    assert r.read_log() == LOG
    assert r.client.calls == [("GET", "https://192.168.0.1/main/log.htm"), ("GET", "https://192.168.0.1/cgi/log")]


def test_a_failed_log_read_does_not_break_the_poll(tmp_path):
    col = create_app(Settings(db_path=tmp_path / "t.db")).state.collector
    col.router = HB710("https://192.168.0.1", "user", "x")  # not logged in, so read_log raises
    col._read_log({}, 1000.0)
    assert col.log_error == "RuntimeError" and col.log_read is None
    col.router.client = FakeClient()
    col._read_log({}, 1100.0)  # too soon
    assert not col.router.client.calls
    col._read_log({}, 1400.0)
    assert col.log_error is None and col.log_read == 1400.0
