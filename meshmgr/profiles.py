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

# Device names that start with a brand are the model, as in "PIXEL-Model-1".
_BRAND = re.compile(r"^(honor|oppo|vivo|xiaomi|redmi|poco|huawei|oneplus|realme|nokia|motorola|samsung|galaxy|pixel)[-_ ]+(?=.*\d)", re.I)
_CHIPS = re.compile(r"\b(intel|realtek|mediatek|qualcomm|broadcom|azurewave|lite-?on|murata|espressif|hon hai|cloud network)\b", re.I)
_DELL_TAG = re.compile(r"^(?=.*\d)[A-Z0-9]{7}$")  # Dell names new computers after their service tag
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


def merge_scans(scans: list[dict]) -> dict | None:
    """One result for a device that was scanned on each of its connections: a firewall can block one and not the other."""
    if not scans:
        return None
    newest = sorted(scans, key=lambda s: -s["ts"])
    out: dict = {}
    for s in newest:
        out = {**s, **out}
    ports: dict[int, dict] = {}
    for s in newest:
        for p in s.get("ports", []):
            if p["port"] not in ports or (p.get("detail") and not ports[p["port"]].get("detail")):
                ports[p["port"]] = p
    details = []
    for s in newest:
        details += [d for d in s.get("details", []) if d not in details]
    return {**out, "ports": [ports[k] for k in sorted(ports)], "details": details, "answered": any(s.get("answered") for s in scans)}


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
    looked_up = [m for m in (makers.lookup(r["mac"]) for r in links) if m]
    maker = next((m for m in looked_up if not _CHIPS.search(m)), looked_up[0] if looked_up else None)
    kind = next((r["custom_type"] for r in links if r.get("custom_type")), None) or \
        next((r["type"] for r in links if r.get("type") not in (None, "unknown")), "unknown")
    scans = [facts[r["mac"]]["scan"] for r in links if "scan" in facts.get(r["mac"], {})]
    scan = merge_scans(scans)
    if scan:
        merged["scan"] = scan
    own, named = merged.get("self", {}), model_from_name(names, kind)
    services = sorted({s for f in merged.values() for s in f.get("services", [])})
    said = scan or {}  # a device's own words beat the register of addresses, which may only know its network chip
    maker_name = own.get("maker") or (maker if maker and not _CHIPS.search(maker) else None) or said.get("maker") or maker
    tag = next((n for n in names if n and "dell" in (maker_name or "").lower() and _DELL_TAG.match(n)), None)
    return {
        "type": kind,
        "maker": maker_name,
        "service_tag": tag,
        # These make network chips for others, so the name says nothing about who built the device.
        "chip_maker": next((m for m in looked_up if _CHIPS.search(m)), None),
        "hardware": ", ".join(x for x in (own.get("cpu"), f"{own['ram_gb']} GB memory" if own.get("ram_gb") else "") if x) or None,
        "private_mac": all(is_random_mac(r["mac"]) for r in links),
        "model": first(("self", "model"), ("mDNS", "model"), ("scan", "model")) or ({"value": named, "source": "name"} if named else None),
        "announced_name": first(("mDNS", "announced_name"), ("scan", "name"), ("scan", "announced_name"), ("mDNS", "host")),
        "dhcp_name": merged.get("DHCP", {}).get("hostname"),
        "os_exact": "self" if own.get("os") else "scan" if said.get("os") else None,
        "os": own.get("os") or said.get("os") or guess_os((vendor or {}).get("value"), merged.get("DHCP", {}).get("options"), names, kind),
        "vendor_class": vendor,
        "software": first(("SSDP", "software")),
        "services": services,
        "scan": scan,
        "labels": next((labels[r["mac"]] for r in links if r["mac"] in labels), {}),
    }
