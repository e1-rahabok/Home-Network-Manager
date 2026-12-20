from meshmgr import collector
from meshmgr.config import Settings
from meshmgr.store import Store


class FakeRouter:
    password = "x"
    answer: dict = {}

    def login(self): pass
    def logout(self): pass
    def read_log(self): return ""
    def read_many(self, wanted): return self.answer


FULL = {"DEV2_WIFI_APDEV": [{"MACAddress": f"00:00:5E:00:53:0{i}", "stack": f"{i},0,0,0,0,0", "X_TP_HostName": f"Unit {i}",
                             "backhaulLinkType": "Ethernet" if i > 1 else ""} for i in (1, 2)]}


def test_one_empty_answer_is_skipped_but_a_second_is_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "password", lambda self: "x")
    monkeypatch.setattr(collector, "lan_address", lambda url: None)
    store = Store(tmp_path / "t.db")
    col = collector.Collector(Settings(db_path=tmp_path / "t.db", dns_check_host=""), store)
    col.router = FakeRouter()
    missing = lambda: len(store.events(kind="node_missing"))

    def poll(answer):
        col.router.answer = answer
        col.poll_once()
        return store.polls(1)[0]["status"]

    assert poll(FULL) == "ok" and len(col.last["nodes"]) == 2
    assert poll({}) == "empty" and missing() == 0
    assert len(col.last["nodes"]) == 2  # the pages keep the last reading
    assert poll(FULL) == "ok" and missing() == 0 and not store.events(kind="node_joined")
    assert poll({}) == "empty"  # the count starts again after a good answer
    assert poll({}) == "ok" and missing() == 2
