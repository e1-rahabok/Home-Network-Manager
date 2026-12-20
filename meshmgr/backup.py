"""Keep what a person typed in safe from a lost database.

Names, icons, joined entries and which devices are known live in the database, which is too big and busy to back up.
They are copied to data/labels.json whenever they change, and read back when the server starts with a new database.
With BACKUP_DIR set, every change to a private file also makes one new, dated zip there. Old zips are never touched.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import threading
import time
import zipfile
from pathlib import Path

from .config import Settings
from .store import Store

log = logging.getLogger(__name__)
CHECK_S = 30
PREFIX = "Home-Network-Manager"
# A .env with one of these filled in stays out of the zip.
SECRET = re.compile(r"^\s*(?:export\s+)?\w*(?:PASSWORD|TOKEN|SECRET|KEY|TOPIC)\w*\s*=\s*[\"']?[^\s\"'#]", re.I | re.M)


class Backup:
    def __init__(self, settings: Settings, store: Store, env: Path = Path(".env")):
        self.store, self.env = store, env
        self.data = settings.db_path.parent
        self.labels = self.data / "labels.json"
        self.dir = Path(settings.backup_dir) if settings.backup_dir else None
        self.error: str | None = None
        self.left_out: list[str] = []
        self._seen: str | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, name="backup", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        return {"dir": str(self.dir) if self.dir else None, "last": self.store.get_kv("backup_zip"), "error": self.error,
                "left_out": self.left_out}

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(CHECK_S)

    def run_once(self) -> None:
        try:
            self.export()
            self.zip()
            self.error = None
        except Exception as exc:  # noqa: BLE001
            if str(exc) != self.error:
                log.warning("backup failed: %s", exc)
            self.error = str(exc) or exc.__class__.__name__

    def restore(self) -> bool:
        """Only into a database that has never seen a device, so nothing newer is overwritten."""
        if self.store.known_macs() or not self.labels.exists():
            return False
        try:
            self.store.load_labels(json.loads(self.labels.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            # Set the damaged file aside: the next export would replace it.
            aside = self.labels.with_name(f"labels-unreadable-{int(time.time())}.json")
            log.warning("%s could not be read (%r), kept as %s", self.labels, exc, aside.name)
            self.labels.replace(aside)
            return False
        log.info("device names restored from %s", self.labels)
        return True

    def export(self) -> None:
        d = self.store.dump_labels()
        if not d["known"] and not d["names"]:  # a new, empty database has nothing worth saving
            return
        text = json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True)
        if self.labels.exists() and self.labels.read_text(encoding="utf-8") == text:
            return
        tmp = self.labels.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.labels)

    def files(self) -> dict[str, bytes]:
        out = {f"data/{n}": (self.data / n).read_bytes() for n in ("labels.json", "devices.json", "switch.json")
               if (self.data / n).exists()}
        self.left_out = []
        if self.env.exists():
            body = self.env.read_bytes()
            if SECRET.search(body.decode("utf-8", "replace")):
                self.left_out = [".env"]
            else:
                out[".env"] = body
        return out

    def zip(self) -> None:
        if not self.dir:
            return
        files = self.files()
        digest = hashlib.sha256(b"".join(k.encode() + b"\0" + hashlib.sha256(v).digest() for k, v in sorted(files.items()))).hexdigest()
        # Wait until nothing changed between two checks, so naming several devices makes one zip.
        settled, self._seen = digest == self._seen, digest
        if not files or not settled or (self.store.get_kv("backup_zip") or {}).get("digest") == digest:
            return
        if not self.dir.is_dir():
            raise FileNotFoundError(f"The backup folder {self.dir} is missing")
        target = self.dir / f"{PREFIX}_{time.strftime('%Y-%m-%d_%H%M')}.zip"
        if target.exists():
            return  # one zip a minute; the next check makes it
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, body in files.items():
                z.writestr(name, body)
        with open(target, "xb") as f:
            f.write(buf.getvalue())
        self.store.set_kv("backup_zip", {"digest": digest, "name": target.name, "ts": time.time()})
