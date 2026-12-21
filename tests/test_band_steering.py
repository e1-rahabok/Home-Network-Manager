import pytest
from fastapi.testclient import TestClient

from meshmgr import collector
from meshmgr.config import Settings
from meshmgr.router import RouterBusy
from meshmgr.store import Store
from meshmgr.web import create_app


class FakeRouter:
    password = "x"

    def __init__(self, on=True, busy=False, lose_answer=False, ignore=False):
        self.on, self.busy, self.lose_answer, self.ignore, self.sets = on, busy, lose_answer, ignore, 0
        self.names = {"2.4GHz": "Home", "5GHz": "Home_5G", "6GHz": "Home_6G"}

    def login(self):
        if self.busy:
            raise RouterBusy("in use")

    def logout(self): pass
    def band_steering(self): return self.on

    def wifi_names(self): return dict(self.names)

    def set_5ghz_name(self, name):
        self.sets += 1
        self.names["5GHz"] = name

    def set_band_steering(self, on):
        self.sets += 1
        if not self.ignore:
            self.on = on
        if self.lose_answer:
            raise ConnectionError("Wi-Fi restarted")


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "password", lambda self: "x")
    monkeypatch.setattr(collector, "CONFIRM_WAIT_S", 0)

    def build(router):
        col = collector.Collector(Settings(db_path=tmp_path / "t.db"), Store(tmp_path / "t.db"))
        col.router = router
        return col
    return build


@pytest.mark.parametrize("lose_answer", [False, True])
def test_change_is_sent_once_and_confirmed(make, lose_answer):
    col = make(FakeRouter(lose_answer=lose_answer))
    col.set_band_steering(False)
    assert col.router.on is False and col.router.sets == 1
    assert [e["message"] for e in col.store.events(kind="setting_changed")] == ["Band Steering turned off from this site"]
    col.set_band_steering(False)  # already off: nothing is sent or logged
    assert col.router.sets == 1 and len(col.store.events(kind="setting_changed")) == 1


@pytest.mark.parametrize("router,sets", [(FakeRouter(busy=True), 0), (FakeRouter(on=None), 0), (FakeRouter(ignore=True), 1)])
def test_failure_is_never_reported_as_done(make, router, sets):
    col = make(router)
    with pytest.raises(collector.NotChanged):
        col.set_band_steering(False)
    assert router.sets == sets and not col.store.events(kind="setting_changed")


def test_5ghz_gets_the_2ghz_name_only_while_band_steering_is_off(make):
    col = make(FakeRouter(on=True))
    with pytest.raises(collector.NotChanged):
        col.use_one_name()
    assert col.router.sets == 0
    col.router.on = False
    col.use_one_name()
    col.use_one_name()  # already the same: nothing is sent
    assert col.router.names == {"2.4GHz": "Home", "5GHz": "Home", "6GHz": "Home_6G"} and col.router.sets == 1


def test_only_this_computer_may_change_it(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db"))
    calls = []
    app.state.collector.set_band_steering = calls.append
    url = "/api/router/band-steering"
    here = TestClient(app, client=("127.0.0.1", 1), base_url="http://localhost")
    code = here.post("/api/pair/code").json()["code"]
    phone = TestClient(app, client=("192.168.0.9", 1), base_url="http://192.168.0.2")
    token = phone.post("/api/pair", json={"code": code, "name": "Phone"}).json()["token"]
    assert phone.post(url, json={"on": False}, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert phone.post("/api/router/one-name", json={}, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert here.post(url, json={"on": "no"}).status_code == 400 and calls == []
    assert here.post(url, json={"on": False}).status_code == 200 and calls == [False]
