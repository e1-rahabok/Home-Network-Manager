"""One picture per device, put together from everything known about it, each fact with its source."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from .announce import guess_os
from .devices import is_random_mac
from .makers import Makers

LABELS = ("owner", "room", "purpose")
# Names many devices share, so a new device with such a name is not taken for one already known.
GENERIC = {"", "unknown", "iphone", "ipad", "android", "galaxy", "phone", "macbook", "mac", "localhost", "espressif"}

# Device names that start with a brand are the model, as in "HONOR-Magic-V3".
_BRAND = re.compile(r"^(honor|oppo|vivo|xiaomi|redmi|poco|huawei|oneplus|realme|nokia|motorola|samsung|galaxy|pixel)[-_ ]+(?=.*\d)", re.I)
_CHIPS = re.compile(r"\b(intel|realtek|mediatek|qualcomm|broadcom|azurewave|lite-?on|murata|espressif|hon hai|cloud network)\b", re.I)
_CAMERA = re.compile(r"^(C\d{3}\w*)$")


def model_from_name(names: list[str | None], kind: str | None) -> str | None:
    for n in filter(None, names):
        if _BRAND.match(n) or (kind == "camera" and _CAMERA.match(n)):
            return re.sub(r"[-_]+", " ", n)
    return None


class Labels:
    """Owner, room and purpose, typed by the person. Kept in data/devices.json, which git ignores."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def all(self) -> dict[str, dict]:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return {k: v for k, v in d.items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            return {}

    def set(self, macs: list[str], values: dict) -> None:
        keep = {k: str(values.get(k) or "").strip()[:64] for k in LABELS}
        keep = {k: v for k, v in keep.items() if v}
        with self._lock:
            if self.path.exists():
                json.loads(self.path.read_text(encoding="utf-8"))  # a damaged file raises here and is not overwritten
            d = self.all()
            for m in macs:
                d.pop(m, None)
                if keep:
                    d[m] = keep
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)


def newcomers(clients: list[dict], known: list[dict]) -> list[tuple[str, str, str, str]]:
    """Events for devices never seen before. `known` is the register before this poll; empty means a first run."""
    if not known:
        return []
    macs, names = {k["mac"] for k in known}, {(k.get("name") or "").lower() for k in known} - GENERIC
    out = []
    for c in clients:
        m, name = c.get("mac"), c.get("name")
        if not m or m in macs:
            continue
        where = f"on {c.get('node')} ({'cable' if c.get('wired') else c.get('band') or 'Wi-Fi'})"
        if is_random_mac(m) and (name or "").lower() in names:
            out.append(("info", "new_address", m, f"{name} is using a new private address {where}. "
                        "The name matches a device seen before"))
        else:
            out.append(("warning", "new_device", m, f"New device: {name or 'no name'} ({m}) {where}"))
    return out


def profile(links: list[dict], facts: dict[str, dict], makers: Makers, labels: dict[str, dict]) -> dict:
    """`links` are the register rows of one device, `facts` is {mac: {source: {..., 'ts': time}}}."""
    merged: dict[str, dict] = {}
    for r in links:
        for source, f in facts.get(r["mac"], {}).items():
            m = merged.get(source, {})
            merged[source] = {**m, **f} if f["ts"] >= m.get("ts", 0) else {**f, **m}  # the newest wins

    def first(*keys: tuple[str, str]) -> dict | None:
        return next(({"value": merged[s][k], "source": s} for s, k in keys if merged.get(s, {}).get(k)), None)

    vendor = first(("DHCP", "vendor_class"), ("router", "vendor_class"))
    names = [r.get("name") for r in links] + [merged.get("DHCP", {}).get("hostname")]
    maker = next((m for m in (makers.lookup(r["mac"]) for r in links) if m), None)
    kind = next((r.get("custom_type") or r.get("type") for r in links), None)
    own, named = merged.get("self", {}), model_from_name(names, kind)
    services = sorted({s for f in merged.values() for s in f.get("services", [])})
    return {
        "maker": own.get("maker") or maker,
        # These make network chips for others, so the name says nothing about who built the device.
        "chip_maker": maker if maker and _CHIPS.search(maker) else None,
        "hardware": ", ".join(x for x in (own.get("cpu"), f"{own['ram_gb']} GB memory" if own.get("ram_gb") else "") if x) or None,
        "private_mac": all(is_random_mac(r["mac"]) for r in links),
        "model": first(("self", "model"), ("mDNS", "model"), ("scan", "model")) or ({"value": named, "source": "name"} if named else None),
        "announced_name": first(("mDNS", "announced_name"), ("scan", "announced_name"), ("mDNS", "host"), ("scan", "host")),
        "dhcp_name": merged.get("DHCP", {}).get("hostname"),
        "os_exact": bool(own.get("os")),
        "os": own.get("os") or guess_os((vendor or {}).get("value"), merged.get("DHCP", {}).get("options"), names, kind),
        "vendor_class": vendor,
        "software": first(("SSDP", "software")),
        "services": services,
        "scan": merged.get("scan"),
        "labels": next((labels[r["mac"]] for r in links if r["mac"] in labels), {}),
    }
