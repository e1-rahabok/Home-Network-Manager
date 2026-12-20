"""Read what devices say about themselves: mDNS, SSDP and DHCP messages.

Only parsing, no network. The data comes from any device on the LAN, so everything is bounds-checked, limited
in length and stripped of control characters.
"""
from __future__ import annotations

import re
import struct

MAX_TEXT = 80
MAX_LIST = 20
PTR, TXT, SRV, A = 12, 16, 33, 1

SERVICES = {
    "_ipp": "Printing", "_ipps": "Printing", "_printer": "Printing", "_pdl-datastream": "Printing", "_scanner": "Scanning",
    "_uscan": "Scanning", "_googlecast": "Google Cast", "_airplay": "AirPlay", "_raop": "AirPlay audio",
    "_companion-link": "Apple device link", "_hap": "HomeKit", "_homekit": "HomeKit", "_matter": "Matter",
    "_matterc": "Matter setup", "_spotify-connect": "Spotify Connect", "_sonos": "Sonos", "_androidtvremote2": "Android TV remote",
    "_smb": "File sharing", "_afpovertcp": "File sharing", "_nfs": "File sharing", "_ssh": "SSH", "_sftp-ssh": "SSH",
    "_rfb": "Screen sharing", "_http": "Web page", "_https": "Web page", "_workstation": "Linux computer",
    "_home-assistant": "Home Assistant", "_esphomelib": "ESPHome", "_hue": "Philips Hue", "_adb": "Android debugging",
    "_adb-tls-connect": "Android debugging", "_rtsp": "Camera stream", "_mqtt": "MQTT", "_amzn-wplay": "Amazon Fire TV",
}


def clean(v: str | bytes | None, limit: int = MAX_TEXT) -> str | None:
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    v = "".join(ch if ch.isprintable() else " " for ch in v or "")
    return re.sub(r"\s+", " ", v).strip()[:limit] or None


# ---- mDNS -------------------------------------------------------------------
def _name(d: bytes, pos: int) -> tuple[list[str], int]:
    labels, end, hops = [], None, 0
    while True:
        n = d[pos]
        if n == 0:
            return labels, end if end is not None else pos + 1
        if n & 0xC0 == 0xC0:
            hops += 1
            if hops > 20:
                raise ValueError("compression loop")
            if end is None:
                end = pos + 2
            pos = ((n & 0x3F) << 8) | d[pos + 1]
            continue
        if n & 0xC0 or pos + 1 + n > len(d) or len(labels) > 30:
            raise ValueError("bad name")
        labels.append(d[pos + 1:pos + 1 + n].decode("utf-8", "replace"))
        pos += 1 + n


def _txt(d: bytes) -> dict[str, str]:
    out, i = {}, 0
    while i < len(d):
        k, eq, v = d[i + 1:i + 1 + d[i]].partition(b"=")
        if eq:
            out[k.decode("ascii", "replace").lower()] = v.decode("utf-8", "replace")
        i += 1 + d[i]
    return out


def parse_mdns(d: bytes) -> dict:
    """Facts from one mDNS answer: {'host', 'announced_name', 'model', 'services'}. Questions give {}."""
    facts: dict = {}
    services: set[str] = set()
    try:
        _, flags, qd, an, ns, ar = struct.unpack_from("!6H", d)
        if not flags & 0x8000:
            return {}
        pos = 12
        for _ in range(qd):
            pos = _name(d, pos)[1] + 4
        for _ in range(min(an + ns + ar, 200)):
            labels, pos = _name(d, pos)
            kind, _, ttl, size = struct.unpack_from("!HHIH", d, pos)
            pos += 10
            start, pos = pos, pos + size
            if pos > len(d):
                break
            if ttl == 0:  # "goodbye": the service is going away
                continue
            low = [x.lower() for x in labels]
            svc = next((x for i, x in enumerate(low) if x.startswith("_") and x not in ("_tcp", "_udp", "_sub", "_dns-sd", "_services")
                        and i + 1 < len(low) and low[i + 1] in ("_tcp", "_udp")), None)
            if kind == PTR:
                target = _name(d, start)[0]
                if low[:2] == ["_services", "_dns-sd"] and target and target[0].startswith("_"):
                    services.add(target[0].lower())
                elif svc:
                    services.add(svc)
            elif kind == TXT and svc:
                t = _txt(d[start:pos])
                if svc == "_device-info":
                    facts["model"] = t.get("model")
                else:
                    services.add(svc)
                    model = t.get("ty") or t.get("rpmd") or (t.get("md") if svc in ("_googlecast", "_hap") else None) \
                        or (t.get("model") if svc == "_airplay" else None) or (t.get("am") if svc == "_raop" else None)
                    if model:
                        facts.setdefault("model", model)
                    name = t.get("fn") or (labels[0] if svc in ("_airplay", "_ipp", "_ipps", "_hap", "_printer") and len(labels) > 3 else None)
                    if name:
                        facts.setdefault("announced_name", name)
            elif kind == SRV and svc:
                services.add(svc)
                facts.setdefault("host", (_name(d, start + 6)[0] or [None])[0])
            elif kind == A and len(labels) == 2 and low[1] == "local":
                facts.setdefault("host", labels[0])
    except (IndexError, ValueError, struct.error):
        pass  # keep what was read before the damaged part
    out = {k: clean(v) for k, v in facts.items()}
    out = {k: v for k, v in out.items() if v}
    if services:
        out["services"] = sorted({SERVICES.get(s) or clean(s.strip("_"), 30) or "?" for s in services})[:MAX_LIST]
    return out


def mdns_question() -> bytes:
    """One question packet: which services do you offer, and what are you? Used only by the manual scan."""
    names = ("_services._dns-sd._udp.local", "_device-info._tcp.local", "_ipp._tcp.local", "_googlecast._tcp.local",
             "_airplay._tcp.local", "_hap._tcp.local")
    q = b"".join(b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0" + struct.pack("!HH", PTR, 0x8001)
                 for n in names)
    return struct.pack("!6H", 0, 0, len(names), 0, 0, 0) + q


# ---- SSDP -------------------------------------------------------------------
def parse_ssdp(d: bytes) -> dict:
    """Facts from one SSDP announcement: {'software', 'services'}. Searches by other devices give {}."""
    lines = d[:4096].decode("utf-8", "replace").split("\r\n")
    if not lines[0].upper().startswith("NOTIFY "):
        return {}
    h = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
    if h.get("nts", "").lower() != "ssdp:alive":
        return {}
    out: dict = {}
    if clean(h.get("server")):
        out["software"] = clean(h["server"])
    m = re.match(r"urn:[^:]+:device:([\w.-]+):", h.get("nt", ""))
    if m:
        out["services"] = [clean(f"UPnP {m[1]}", 40)]
    return out


# ---- DHCP -------------------------------------------------------------------
def parse_dhcp(d: bytes) -> tuple[str, dict] | None:
    """(MAC, facts) from a device's own DHCP request: {'hostname', 'vendor_class', 'options'}."""
    if len(d) < 244 or d[0] != 1 or d[1] != 1 or d[2] != 6 or d[236:240] != b"\x63\x82\x53\x63":
        return None
    facts, i = {}, 240
    while i + 1 < len(d) and d[i] != 255:
        if d[i] == 0:
            i += 1
            continue
        code, v = d[i], d[i + 2:i + 2 + d[i + 1]]
        i += 2 + d[i + 1]
        if code == 12:
            facts["hostname"] = clean(v)
        elif code == 60:
            facts["vendor_class"] = clean(v)
        elif code == 55:
            facts["options"] = ",".join(map(str, v[:40]))
    return ":".join(f"{b:02X}" for b in d[28:34]), {k: v for k, v in facts.items() if v}


def guess_os(vendor_class: str | None, options: str | None, names: list[str | None], kind: str | None) -> str | None:
    """Operating system, only where the evidence is clear. None is better than a wrong claim."""
    vc = (vendor_class or "").lower()
    asked = [int(x) for x in (options or "").split(",") if x.isdigit()]
    name = " ".join(n.lower() for n in names if n)
    m = re.match(r"android-dhcp-(\d+)", vc)
    if m:
        return f"Android {m[1]}"
    if "iphone" in name:
        return "iOS"
    if "ipad" in name:
        return "iPadOS"
    if re.search(r"macbook|\bimac\b|mac-?mini", name):
        return "macOS"
    if {1, 3, 6, 15, 119, 252} <= set(asked) and 249 not in asked and 121 in asked[:2]:
        return "Apple (iOS, iPadOS or macOS)"
    # Small devices such as cameras also send "MSFT 5.0", so that text alone proves nothing.
    if {31, 33, 43, 44, 46, 47, 249} <= set(asked) or (vc.startswith("msft") and kind in ("laptop", "computer")):
        return "Windows"
    if "raspberrypi" in name or "ubuntu" in name or "debian" in name:
        return "Linux"
    return None
