"""One device can have several network adapters (cable and Wi-Fi), each with its own MAC address.

`device_ids` says which MACs belong together. The router never says so, and two identical cameras share a name,
so only a computer with one wired and one Wi-Fi entry of the same name is joined automatically. The person can
join or separate entries themselves, and that always wins.
"""
from __future__ import annotations

import ctypes
import os
import socket
from pathlib import Path
from urllib.parse import urlparse

AUTO_TYPES = {"laptop", "computer"}


def device_ids(rows: list[dict], manual: dict[str, str]) -> dict[str, str]:
    """MAC -> id of the device it belongs to (the MAC of one of its adapters)."""
    ids = {r["mac"]: manual.get(r["mac"], r["mac"]) for r in rows if r.get("mac")}
    by_name: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("mac") and r["mac"] not in manual and r.get("name") and r.get("type") in AUTO_TYPES | {"unknown", None}:
            by_name.setdefault(r["name"].lower(), []).append(r)
    for same in by_name.values():
        if not any(r.get("type") in AUTO_TYPES for r in same):  # the router can lose the type of one entry, not of both
            continue
        for group in ([r for r in same if r.get("online")], same):
            wired, wifi = [r for r in group if r["wired"]], [r for r in group if not r["wired"]]
            if len(wired) == 1 and len(wifi) == 1:
                ids[wired[0]["mac"]] = ids[wifi[0]["mac"]] = min(wired[0]["mac"], wifi[0]["mac"])
                break
    return ids


def lan_address(router_url: str) -> str | None:
    """This computer's address on the router's network. Opening a UDP socket sends nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((urlparse(router_url).hostname or "192.168.0.1", 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


class _IfRow(ctypes.Structure):  # MIB_IFROW
    _fields_ = [("name", ctypes.c_wchar * 256), ("index", ctypes.c_uint32), ("type", ctypes.c_uint32),
                ("mtu", ctypes.c_uint32), ("speed", ctypes.c_uint32), ("addr_len", ctypes.c_uint32),
                ("addr", ctypes.c_ubyte * 8), ("admin", ctypes.c_uint32), ("oper", ctypes.c_uint32),
                ("rest", ctypes.c_uint32 * 13), ("descr", ctypes.c_ubyte * 256)]


def own_cable_speeds() -> dict[str, int]:
    """MAC -> Mbps for this computer's own Ethernet adapters that are up. The router often gives no speed for them."""
    out: dict[str, int] = {}
    try:
        if os.name == "nt":
            size = ctypes.c_ulong(0)
            api = ctypes.windll.iphlpapi
            api.GetIfTable(None, ctypes.byref(size), 0)
            buf = ctypes.create_string_buffer(size.value + 4096)
            size = ctypes.c_ulong(len(buf))
            if api.GetIfTable(buf, ctypes.byref(size), 0):
                return out
            for i in range(ctypes.c_uint32.from_buffer(buf).value):
                r = _IfRow.from_buffer(buf, 4 + i * ctypes.sizeof(_IfRow))
                if r.type == 6 and r.oper == 5 and r.addr_len == 6 and 0 < r.speed < 0xFFFFFFFF:
                    out[":".join(f"{b:02X}" for b in r.addr[:6])] = round(r.speed / 1e6)
        else:
            for d in Path("/sys/class/net").iterdir():
                if (d / "device").exists() and not (d / "wireless").exists() and \
                        (d / "operstate").read_text().strip() == "up":
                    speed = int((d / "speed").read_text())
                    if speed > 0:
                        out[(d / "address").read_text().strip().upper()] = speed
    except (OSError, ValueError, AttributeError):
        pass
    return out
