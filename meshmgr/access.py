"""Access control: this computer is always allowed; any other device must be paired once with a short code."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import threading
import time

from .store import Store

CODE_TTL_S = 10 * 60
MAX_TRIES = 5
COOKIE = "mesh_token"


def is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def local_name(host_header: str) -> bool:
    """True when the browser really asked for this computer, not a website name pointed at 127.0.0.1."""
    h = host_header.strip().lower()
    h = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    return h == "localhost" or is_loopback(h)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Pairing:
    """Codes live in memory and work once. Only token hashes are stored."""

    def __init__(self, store: Store):
        self.store = store
        self._lock = threading.Lock()
        self._code: str | None = None
        self._expires = 0.0
        self._tries = 0

    def new_code(self) -> dict:
        with self._lock:
            self._code, self._tries = f"{secrets.randbelow(10**8):08d}", 0
            self._expires = time.time() + CODE_TTL_S
            return {"code": self._code, "expires": self._expires}

    def pair(self, code: str, name: str) -> dict | None:
        with self._lock:
            if self._code is None or time.time() > self._expires:
                return None
            self._tries += 1
            ok = hmac.compare_digest(self._code.encode(), code.strip().encode())
            if ok or self._tries >= MAX_TRIES:
                self._code = None
            if not ok:
                return None
            token = secrets.token_urlsafe(32)
            devices = self.store.get_kv("paired_devices", [])
            device_id = secrets.token_hex(4)
            devices.append({"id": device_id, "name": name.strip()[:40] or "Phone",
                            "hash": _digest(token), "paired": time.time()})
            self.store.set_kv("paired_devices", devices)
            return {"id": device_id, "token": token}

    def proof(self, device_id: str, nonce: str) -> str | None:
        """Lets a phone check this is its own server before it sends its token (another Wi-Fi may reuse the IP)."""
        for d in self.store.get_kv("paired_devices", []):
            if d["id"] == device_id:
                return hmac.new(d["hash"].encode(), nonce.encode(), hashlib.sha256).hexdigest()
        return None

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        d = _digest(token)
        return any(hmac.compare_digest(d, x["hash"]) for x in self.store.get_kv("paired_devices", []))

    def devices(self) -> list[dict]:
        return [{k: d[k] for k in ("id", "name", "paired")} for d in self.store.get_kv("paired_devices", [])]

    def remove(self, device_id: str) -> None:
        with self._lock:
            self.store.set_kv("paired_devices",
                              [d for d in self.store.get_kv("paired_devices", []) if d["id"] != device_id])
