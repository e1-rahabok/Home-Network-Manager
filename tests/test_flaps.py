from meshmgr.events import track_flaps


def snap(backhaul, online=True):
    return {"nodes": [{"mac": "AA", "key": "1", "name": "Unit 1", "role": "satellite", "online": online, "backhaul": backhaul}]}


def run(st, ts, backhaul, online=True, silent=()):
    return [(e[0], e[1]) for e in track_flaps(st, snap(backhaul, online), ts, set(silent))]


def test_one_alert_for_a_flapping_unit_then_one_when_it_settles():
    st, got = {}, []
    for i, (b, up) in enumerate([("ethernet", True), ("wifi", True), (None, True), ("ethernet", True), ("ethernet", False),
                                 ("wifi", True), ("ethernet", True)]):
        got += run(st, i * 60, b, up)
    assert got == [("critical", "unstable")]
    assert run(st, 900, "ethernet") == []
    assert run(st, 360 + 901, "ethernet") == [("info", "stable")]


def test_unit_that_ends_up_down_still_alerts():
    st = {}
    for i in range(6):
        run(st, i * 60, "ethernet", silent=["Unit 1"] if i % 2 else [])
    assert run(st, 300 + 901, "ethernet", silent=["Unit 1"]) == [("critical", "node_offline")]


def test_a_single_swap_is_not_unstable():
    st = {}
    assert not [e for i, b in enumerate(["ethernet", "wifi", "ethernet"]) for e in run(st, i * 60, b)]


def test_repeats_are_logged_but_do_not_alert(tmp_path):
    from meshmgr.collector import Collector
    from meshmgr.config import Settings
    from meshmgr.notify import wanted
    from meshmgr.store import Store
    col = Collector(Settings(), Store(tmp_path / "t.db"))
    col._event("critical", "wired_lost", "Unit 1", "x", 1)
    col.unstable = {"Unit 1"}
    col._event("critical", "wired_lost", "Unit 1", "x", 2)
    col._event("critical", "wired_lost", "Unit 2", "x", 3)
    assert [wanted(e) for e in sorted(col.store.events(), key=lambda e: e["ts"])] == [True, False, True]
