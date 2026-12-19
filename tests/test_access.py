import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient

from meshmgr import web
from meshmgr.config import Settings


@pytest.fixture
def app(tmp_path):
    return web.create_app(Settings(db_path=tmp_path / "t.db"))  # no lifespan: nothing polls the router


def client(app, host, base="http://192.168.0.7:8710"):
    return TestClient(app, client=(host, 5000), base_url=base)


def test_other_devices_need_pairing_and_it_works_once(app):
    here = client(app, "127.0.0.1", "http://127.0.0.1:8710")
    phone = client(app, "192.168.0.20")
    assert here.get("/api/events").status_code == 200
    for path in ("/", "/static/app.js", "/api/status", "/api/raw", "/api/alerts?after=0"):
        assert phone.get(path).status_code == 401
    assert phone.post("/api/pair/code").status_code == 401
    code = here.post("/api/pair/code").json()["code"]
    assert phone.post("/api/pair", json={"code": "x"}).status_code == 403
    paired = phone.post("/api/pair", json={"code": code, "name": "Pixel"}).json()
    token = paired["token"]
    key = hashlib.sha256(token.encode()).hexdigest()
    proof = phone.get(f"/api/hello?id={paired['id']}&nonce=abc").json()["proof"]
    assert proof == hmac.new(key.encode(), b"abc", hashlib.sha256).hexdigest()
    assert phone.get("/api/hello?id=nobody&nonce=abc").status_code == 404
    assert phone.post("/api/pair", json={"code": code}).status_code == 403
    auth = {"Authorization": f"Bearer {token}"}
    assert phone.get("/api/events", headers=auth).status_code == 200
    assert phone.get("/", headers={"Cookie": f"mesh_token={token}"}).status_code == 200
    assert phone.post("/api/pair/code", headers=auth).status_code == 403  # a phone cannot add phones
    device = here.get("/api/paired").json()["devices"][0]
    assert "hash" not in device
    here.delete(f"/api/paired/{device['id']}")
    assert phone.get("/api/events", headers=auth).status_code == 401


def test_guessing_burns_the_code(app):
    here = client(app, "127.0.0.1", "http://localhost:8710")
    phone = client(app, "192.168.0.20")
    code = here.post("/api/pair/code").json()["code"]
    for _ in range(5):
        phone.post("/api/pair", json={"code": "nope"})
    assert phone.post("/api/pair", json={"code": code}).status_code == 403


def test_website_pointing_its_name_at_this_computer_is_refused(app):
    assert client(app, "127.0.0.1", "http://evil.example:8710").get("/api/events").status_code == 401


def test_alerts_feed(app):
    here = client(app, "127.0.0.1", "http://127.0.0.1:8710")
    store = app.state.collector.store
    store.add_event("warning", "parent_changed", "Unit 2", "chatty")
    store.add_event("critical", "wired_lost", "Unit 2", "lost")
    r = here.get("/api/alerts?after=0").json()
    assert [a["message"] for a in r["alerts"]] == ["lost"]
    assert here.get(f"/api/alerts?after={r['last_id']}").json()["alerts"] == []
    assert here.get("/api/alerts?after=999").json()["last_id"] == r["last_id"]
