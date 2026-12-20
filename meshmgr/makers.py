"""Who made a device, from the first half of its MAC address.

The list is Wireshark's public copy of the IEEE register. It is downloaded only when the person presses the
button in Settings, as a whole, so no address from the home is ever sent anywhere. Lookups are local.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import requests

from .devices import is_random_mac

URL = "https://www.wireshark.org/download/automated/data/manuf"
MAX_BYTES = 20_000_000
MIN_ENTRIES = 10_000  # fewer than this is an error page or a cut-off file
_LINE = re.compile(r"^([0-9A-Fa-f:]+)(?:/(\d+))?\t+([^\t]+)(?:\t+(.*))?$")


def parse(text: str) -> dict[str, str]:
    """Hex prefix (6, 7 or 9 digits) -> maker."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _LINE.match(line.rstrip())
        if not m:
            continue
        digits, bits = m[1].replace(":", "").upper(), int(m[2] or 24)
        if bits in (24, 28, 36) and len(digits) >= bits // 4:
            out[digits[:bits // 4]] = (m[4] or m[3]).strip()[:80]
    return out


class Makers:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._map: dict[str, str] | None = None

    def _load(self) -> dict[str, str]:
        with self._lock:
            if self._map is None:
                try:
                    self._map = parse(self.path.read_text(encoding="utf-8"))
                except OSError:
                    self._map = {}
            return self._map

    def status(self) -> dict:
        n = len(self._load())
        return {"entries": n, "updated": self.path.stat().st_mtime if n and self.path.exists() else None}

    def lookup(self, mac: str | None) -> str | None:
        if not mac or is_random_mac(mac):  # a private address is made up by the device: it has no maker
            return None
        digits, known = mac.replace(":", "").upper(), self._load()
        return next((known[digits[:n]] for n in (9, 7, 6) if digits[:n] in known), None)

    def update(self) -> dict:
        body = bytearray()
        with requests.get(URL, timeout=30, stream=True, headers={"User-Agent": "HomeNetworkManager"}) as r:
            r.raise_for_status()
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ValueError("the maker list is larger than expected")
        text = body.decode("utf-8", "replace")
        new = parse(text)
        if len(new) < MIN_ENTRIES:
            raise ValueError("the download is not a maker list")
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.path)
        with self._lock:
            self._map = new
        return self.status()
