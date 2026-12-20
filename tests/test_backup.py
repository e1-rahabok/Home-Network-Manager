import zipfile

import pytest

from meshmgr import backup as bk
from meshmgr.config import Settings
from meshmgr.profiles import newcomers
from meshmgr.store import Store

A, B, C = "00:00:5E:00:53:01", "00:00:5E:00:53:02", "00:00:5E:00:53:03"


def client(mac, name, wired=False):
    return {"mac": mac, "name": name, "wired": wired, "type": "laptop"}


@pytest.fixture
def make(tmp_path):
    def build(db="one.db", zips="zips"):
        (tmp_path / "data").mkdir(exist_ok=True)
        s = Settings(db_path=tmp_path / "data" / db, backup_dir=str(tmp_path / zips) if zips else "")
        store = Store(s.db_path)
        return bk.Backup(s, store, env=tmp_path / ".env"), store
    return build


def fill(store):
    store.add_snapshot(1.0, {"nodes": [], "clients": [client(A, "Laptop-1"), client(B, "Laptop-1", True), client(C, "Guest")]})
    store.set_override(A, "Work laptop", "laptop")
    store.set_links({A: A, B: B})
    store.add_new_device(C, 1.0)


def test_names_come_back_in_a_new_database_and_a_stranger_stays_new(make):
    b, store = make()
    fill(store)
    b.export()
    b2, fresh = make("two.db")
    assert b2.restore()
    assert fresh.overrides()[A]["name"] == "Work laptop"
    assert {r["mac"]: r["device"] for r in fresh.clients()} == {A: A, B: B}  # still shown separately
    assert [e[1] for e in newcomers([client(A, "Laptop-1"), client(C, "Guest")], fresh.clients())] == ["new_device"]
    assert fresh.dump_labels() == store.dump_labels()
    assert not b2.restore()  # not twice


def test_a_database_in_use_or_an_empty_one_changes_nothing(make):
    b, store = make()
    fill(store)
    b.export()
    saved = b.labels.read_text(encoding="utf-8")
    store.set_override(A, "Newer", None)
    assert not b.restore() and store.overrides()[A]["name"] == "Newer"
    b2, _ = make("two.db")
    b2.export()
    assert b.labels.read_text(encoding="utf-8") == saved


@pytest.mark.parametrize("text", ["{broken", "[]", '{"names": {}}', '{"names": {"x": 1}, "joined": {}, "known": {}}'])
def test_a_damaged_file_is_set_aside(make, text):
    b, store = make()
    b.labels.write_text(text, encoding="utf-8")
    assert not b.restore()
    assert not b.labels.exists() and [p.read_text(encoding="utf-8") for p in b.data.glob("labels-unreadable-*")] == [text]
    assert store.dump_labels() == {"names": {}, "joined": {}, "known": {}}


def test_one_zip_per_settled_change(make, tmp_path, monkeypatch):
    clock = ["2026-01-01_0900"]
    monkeypatch.setattr(bk.time, "strftime", lambda f: clock[0])
    (tmp_path / "zips").mkdir()
    (tmp_path / ".env").write_text("HB710_URL=https://192.168.0.1\nNTFY_TOKEN=\n# HB710_PASSWORD=\n")
    b, store = make()
    fill(store)
    zips = lambda: sorted(p.name for p in (tmp_path / "zips").iterdir())
    b.run_once()
    assert zips() == []  # may still be changing
    b.run_once()
    b.run_once()
    assert zips() == ["Home-Network-Manager_2026-01-01_0900.zip"]
    with zipfile.ZipFile(tmp_path / "zips" / zips()[0]) as z:
        assert sorted(z.namelist()) == [".env", "data/labels.json"]
    store.set_override(B, "Dock", None)
    b.run_once()
    b.run_once()
    assert len(zips()) == 1  # same minute: the first zip is never overwritten
    clock[0] = "2026-01-01_0901"
    b.run_once()
    assert len(zips()) == 2 and b.error is None


@pytest.mark.parametrize("line", ["HB710_PASSWORD=x", "NTFY_TOKEN='x'", "  export NTFY_TOPIC=mesh"])
def test_env_with_a_secret_is_left_out(make, tmp_path, line):
    (tmp_path / ".env").write_text(f"HB710_URL=https://192.168.0.1\n{line}\n")
    b, _ = make()
    assert b.files() == {} and b.status()["left_out"] == [".env"]


def test_a_missing_folder_is_reported_and_tried_again(make, tmp_path):
    b, store = make()
    fill(store)
    b.run_once()
    b.run_once()
    assert "missing" in b.status()["error"] and not (tmp_path / "zips").exists()
    (tmp_path / "zips").mkdir()
    b.run_once()
    assert b.error is None and b.status()["last"]
    off, _ = make(zips="")
    off.run_once()
    assert off.error is None and off.status()["dir"] is None
