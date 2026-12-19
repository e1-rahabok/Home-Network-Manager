"""ICMP reachability of each node, measured from this server.

This works even when the router API is unavailable (web admin in use, wrong password),
so node drops are still caught.
"""
from __future__ import annotations

import platform
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

_WIN = platform.system() == "Windows"
_RTT = re.compile(r"(?:time|zeit|temps)[=<]\s*([\d.,]+)\s*ms", re.I)


def ping(ip: str, timeout_ms: int = 1000) -> float | None:
    """Round-trip time in ms, or None if there was no reply."""
    cmd = ["ping", "-n", "1", "-w", str(timeout_ms), ip] if _WIN else \
        ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), ip]
    try:
        flags = subprocess.CREATE_NO_WINDOW if _WIN else 0
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_ms / 1000 + 3,
                           creationflags=flags)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode != 0:
        return None
    m = _RTT.search(r.stdout)
    if not m:
        # Windows can return 0 for "Destination host unreachable"; require a TTL line.
        return 0.5 if "TTL=" in r.stdout.upper() else None
    return float(m.group(1).replace(",", "."))


def ping_all(targets: dict[str, str]) -> dict[str, float | None]:
    if not targets:
        return {}
    with ThreadPoolExecutor(max_workers=min(16, len(targets))) as pool:
        results = pool.map(ping, targets.keys())
    return dict(zip(targets.keys(), results))
