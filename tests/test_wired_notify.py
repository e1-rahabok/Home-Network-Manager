from meshmgr.events import track_wired


def snap(backhaul, rate=None, uptime=100, online=True):
    return {"nodes": [{"mac": "AA", "key": "1", "name": "Unit 2", "role": "satellite", "online": online,
                       "uptime_s": uptime, "backhaul": backhaul, "backhaul_rate_mbps": rate}]}


def kinds(st, s, ts):
    return [e[1] for e in track_wired(st, s, ts)]


def test_wired_fallback_through_a_blank_reading_and_back():
    st = {}
    assert kinds(st, snap("wifi", 432), 0) == []  # never had a cable: no alert
    assert kinds(st, snap("ethernet", 2500), 60) == ["wired_up"]
    assert kinds(st, snap(None), 120) == []
    s = snap("wifi", 432)
    assert kinds(st, s, 180) == ["wired_lost"]
    assert s["nodes"][0]["wired_lost_since"] == 180
    assert kinds(st, snap("wifi", 576), 240) == []  # once, not every poll
    assert kinds(st, snap("ethernet", 1000), 300) == ["wired_restored", "wired_speed_drop"]


def test_wired_speed_drop_and_ignored_readings():
    st = {}
    kinds(st, snap("ethernet", 1000), 0)
    assert kinds(st, snap("wifi", 432, uptime=None), 60) == []  # placeholder after a main unit restart
    assert kinds(st, snap("wifi", 432, online=False), 120) == []
    assert kinds(st, snap("ethernet", 100), 180) == ["wired_speed_drop"]
    assert kinds(st, snap("ethernet", 100), 240) == []
    assert kinds(st, snap("ethernet", 1000), 300) == ["wired_speed_up"]


def test_notifier_off_by_default_filters_and_retries(tmp_path, monkeypatch):
    import requests
    from meshmgr import notify
    from meshmgr.config import Settings
    from meshmgr.store import Store
    store = Store(tmp_path / "t.db")
    assert not notify.Notifier(Settings(), store).enabled
    n = notify.Notifier(Settings(ntfy_url="http://127.0.0.1:1", ntfy_topic="mesh"), store)
    store.add_event("critical", "wired_lost", "Unit 2", "old")
    n.run_once()  # first run skips history
    store.add_event("warning", "parent_changed", "Unit 2", "chatty")
    store.add_event("critical", "wired_lost", "Unit 2", "lost")
    sent, fail = [], [True]

    class Ok:
        def raise_for_status(self): pass

    def post(url, **kw):
        if fail[0]:
            raise requests.ConnectionError()
        sent.append(kw["json"]["message"])
        return Ok()
    monkeypatch.setattr(notify.requests, "post", post)
    n.run_once()
    fail[0] = False
    n.run_once()
    n.run_once()
    assert sent == ["lost"]


def test_old_wifi_speed_shown_on_a_new_cable_is_ignored():
    st = {}
    polls = [snap("ethernet", 100), snap("wifi", 576), snap("ethernet", 864), snap("ethernet", 100)]
    got, prev = [], None
    for i, s in enumerate(polls):
        got += [e[1] for e in track_wired(st, s, i * 60, prev)]
        prev = s
    assert got == ["wired_up", "slow_ethernet", "wired_lost", "wired_restored"]
    assert polls[2]["nodes"][0]["backhaul_rate_mbps"] is None
    assert polls[3]["nodes"][0]["wired_best_mbps"] == 100


def test_wifi_speed_that_lingers_on_a_cable_is_unknown():
    st = {"AA": {"rate": 432, "best": 432, "lost_since": None}}  # as saved by an older version
    for i in range(3):
        s = snap("ethernet", 432)
        assert kinds(st, s, i * 10) == [] and s["nodes"][0]["backhaul_rate_mbps"] is None
    assert kinds(st, snap("ethernet", 5000), 40) == ["wired_up"]
