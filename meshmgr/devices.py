"""Guess what kind of device a client is, from its name, vendor class and MAC.

The router only gives a hostname (often blank), a DHCP vendor class and the MAC,
so this is a best guess. Unknown stays "unknown" rather than a wrong icon.
"""
from __future__ import annotations

import re

# Checked in order; the first match wins. Patterns match the lower-cased hostname.
RULES: list[tuple[str, str]] = [
    ("camera", r"\bc2\d\d\b|\bc[1-5]\d\dws?\b|tapo|ipc|cam|hikvision|dahua|ezviz|imou|eufy|reolink|wyze|doorbell|ring-"),
    ("printer", r"epson|canon|brother|printer|^hp[a-z0-9]{6}|officejet|laserjet|deskjet"),
    ("tv", r"\btv\b|-tv|tv-|bravia|chromecast|firetv|fire-tv|roku|appletv|apple-tv|shield|webos|tizen|androidtv|mibox"),
    ("speaker", r"echo|alexa|nest|google-?home|homepod|sonos|speaker"),
    ("console", r"playstation|ps[45]|xbox|nintendo|switch"),
    ("watch", r"watch"),
    ("tablet", r"ipad|galaxy-?tab|\btab\b|-tab|matepad|kindle|fire-?hd"),
    ("phone", r"iphone|android|vivo|oppo|xiaomi|redmi|poco|galaxy|\bsm-|pixel|huawei|honor|oneplus|realme|nokia|motorola|moto-|phone"),
    ("laptop", r"^mac$|laptop|macbook|book|gram|thinkpad|ideapad|zenbook|vivobook|surface|notebook|yoga|xps|latitude|elitebook"),
    ("computer", r"gigabyte|asus|\bmsi\b|dell|lenovo|acer|desktop|\bpc\b|-pc|pc-|imac|mac-?mini|workstation|nas|synology|qnap|server|raspberrypi|ubuntu|debian"),
    ("iot", r"esp[-_]?|tuya|shelly|sonoff|plug|bulb|light|hue|meross|switchbot|xiaomi-?(?:air|vacuum)|roborock|vacuum|aircon|daikin|midea|smartthings|hub"),
]


def is_random_mac(m: str | None) -> bool:
    """Phones and tablets use private (locally administered) MACs: 2nd hex digit is 2, 6, A or E."""
    return bool(m) and len(m) > 1 and m[1].upper() in "26AE"


def classify(hostname: str | None, mac: str | None = None, vendor_class: str | None = None) -> str:
    name = (hostname or "").strip().lower()
    if name and name != "unknown":
        for kind, pattern in RULES:
            if re.search(pattern, name):
                return kind
    vc = (vendor_class or "").lower()
    if "android" in vc:
        return "phone"
    if is_random_mac(mac):
        return "phone"  # private MACs are almost always phones / tablets / watches
    if vc.startswith("msft"):
        return "computer"
    return "unknown"
