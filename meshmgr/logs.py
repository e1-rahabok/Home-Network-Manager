"""The Logs page: the router's System Log and this server's own events in one list, with suspicious patterns flagged."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

LEVELS = ("error", "warning", "info")
EVENT_LEVEL = {"critical": "error", "warning": "warning"}  # everything else is info
_LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[(\d)\] (\w+): (.*)")
_MAC = re.compile(r"\b(?:[0-9A-F]{2}:){5}[0-9A-F]{2}\b", re.I)
CLOCK_JUMP_S = 30 * 86400


def utc_offset(raw: dict) -> timezone | None:
    """The router's time zone, from a timestamp it writes with one. Its log lines have none."""
    for r in raw.get("DEV2_WIFI_APDEV_ASSOCDEV") or []:
        m = re.search(r"T[\d:]+([+-])(\d\d):(\d\d)$", str(r.get("associationTime", ""))) if isinstance(r, dict) else None
        if m:
            return timezone((1 if m[1] == "+" else -1) * timedelta(hours=int(m[2]), minutes=int(m[3])))
    return None


def _hex_ip(m: re.Match) -> str:
    """The router prints some addresses as a little-endian hex number: 200a8c0 is 192.168.0.2."""
    return "ip " + ".".join(str(b) for b in int(m[1], 16).to_bytes(4, "little"))


def parse_log(text: str, now: float, tz: timezone | None = None) -> list[dict]:
    """Router log text to rows. `n` numbers identical lines of one second, so a line read twice is stored once.

    Until it has fetched the time after a start, the router stamps lines with its build date. Those lines get
    the time of the first line with a real clock, and are left for a later read if there is none yet.
    """
    rows = []
    for line in text.splitlines():
        m = _LINE.match(line.strip())
        if m:
            try:
                ts = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz).timestamp()
            except (ValueError, OSError):
                continue
            rows.append({"ts": ts, "clock": 1, "severity": int(m[2]), "module": m[3], "raw": line.strip(),
                         "message": re.sub(r"ip ([0-9a-f]{7,8})(?= )", _hex_ip, m[4])})
    real = now
    for i in range(len(rows) - 1, -1, -1):
        later = rows[i + 1]["ts"] if i + 1 < len(rows) else real
        if later - rows[i]["ts"] > CLOCK_JUMP_S:
            rows[i].update(clock=0, ts=later if i + 1 < len(rows) else None)
    rows = [r for r in rows if r["ts"] is not None]

    asked, offered, seen = None, {}, defaultdict(int)  # asked: (time, MAC) of the last request
    for r in rows:
        msg, found = r["message"], _MAC.findall(r["message"])
        r["mac"] = None
        if r["module"].upper() == "DHCPD":
            ip = re.search(r"OFFER with ip ([\d.]+)", msg)
            if msg.startswith("Recv") and found:
                r["mac"] = found[0].upper()
                asked = (r["ts"], r["mac"])
            elif asked and r["ts"] - asked[0] <= 1 and not (ip and offered.get(ip[1], asked[1]) != asked[1]):
                r["mac"] = asked[1]  # the answer names no device, so it is the one that has just asked
            elif ip:
                r["mac"] = offered.get(ip[1])
            if ip and r["mac"]:
                offered[ip[1]] = r["mac"]
        key = (r["ts"], r["raw"])
        seen[key] += 1
        r["n"] = seen[key]
    return rows


PLAIN = [(r"Recv DISCOVER", "asked for an address"), (r"Recv REQUEST", "asked to use an address"),
         (r"Recv INFORM", "asked for network details"), (r"Recv RELEASE", "gave its address back"),
         (r"^Send OFFER", "was offered an address"), (r"^Send NAK", "was refused the address it asked for"),
         (r"already reserved by", "wanted an address that another device has"),
         (r"not in the address pool|invalid ip|not found", "asked for an address this router does not give out")]


def plain(module: str, message: str) -> str | None:
    if module.upper() != "DHCPD":
        return None
    return next((t for p, t in PLAIN if re.search(p, message)), None)


class Names:
    """Which device or unit a log entry is about, as (key, name). One device can have several MACs."""

    def __init__(self, clients: list[dict], nodes: list[dict], new: set[str] | None = None):
        self.new = new or set()  # devices nobody has recognised yet
        self.macs, names = {}, {}
        for c in clients:
            names.setdefault(c["device"], c.get("custom_name") or c.get("name"))
            if c.get("custom_name"):
                names[c["device"]] = c["custom_name"]
        for c in clients:
            self.macs[c["mac"]] = (c["device"], names[c["device"]] or c["device"])
        self.units = {n["name"]: (n["mac"], n["name"]) for n in nodes if n.get("mac") and n.get("name")}
        # A unit uses several addresses that differ only in the first two bytes and the last one.
        self.unit_macs = {n["mac"][6:14]: (n["mac"], n["name"]) for n in nodes if n.get("mac") and n.get("name")}
        self.main = next((self.units[n["name"]] for n in nodes if n.get("role") == "main" and n.get("name") in self.units),
                         ("router", "Main router"))
        self.device_macs = set(self.macs)

    def mac(self, mac: str) -> tuple[str, str]:
        return self.unit_macs.get(mac[6:14]) or self.macs.get(mac) or (mac, mac)

    def known(self, mac: str) -> bool:
        return mac in self.device_macs or mac[6:14] in self.unit_macs

    def subject(self, s: str | None) -> tuple[str, str]:
        s = s or "?"
        if _MAC.fullmatch(s):
            return self.mac(s.upper())
        if s in ("router", "Main router"):
            return self.main
        return self.units.get(s) or ((s, "This server") if s == "server" else (s, "Whole mesh") if s == "mesh" else (s, s))


def merge(events: list[dict], router: list[dict], names: Names) -> list[dict]:
    """One list, newest first."""
    out = []
    for e in events:
        key, name = names.subject(e["subject"])
        out.append({"id": f"e{e['id']}", "ts": e["ts"], "level": EVENT_LEVEL.get(e["severity"], "info"), "source": "monitor",
                    "kind": e["kind"], "message": e["message"], "device": key, "name": name,
                    "mac": e["subject"] if _MAC.fullmatch(e["subject"] or "") else None, "flags": []})
    for r in router:
        key, name = names.mac(r["mac"]) if r["mac"] else names.main if r["module"].upper() != "DHCPD" else (None, None)
        sev = r["severity"]
        out.append({"id": f"r{r['id']}", "ts": r["ts"], "level": "error" if sev <= 3 else "warning" if sev == 4 else "info",
                    "source": "router", "kind": r["module"], "message": r["message"], "device": key, "name": name,
                    "mac": r["mac"], "plain": plain(r["module"], r["message"]), "clock": bool(r["clock"]), "flags": []})
    out.sort(key=lambda e: (-e["ts"], e["source"], -int(e["id"][1:])))
    return out


# Patterns in the text of any router line. The HB710 was only seen to log DHCP, firewall and Internet address lines,
# so the sign-in, deauth and attack patterns are there in case a firmware does log them.
LOGIN = re.compile(r"(log-?in|auth\w*|password|sign-?in).{0,40}(fail|wrong|incorrect|denied|reject|invalid|error)|"
                   r"(fail|wrong|incorrect|denied|invalid).{0,40}(log-?in|auth|password|sign-?in)", re.I)
ATTACK = re.compile(r"\b(attack|intrusion|syn.?flood|udp.?flood|icmp.?flood|port.?scan|spoof\w*|brute.?force)\b", re.I)
DEAUTH = re.compile(r"\b(deauth\w*|disassoc\w*)", re.I)
RESTART_S = 600  # every device asks again after a restart, so repeated requests mean nothing then

# rule: (title, why it is worth a look, entries needed, within seconds)
RULES = {
    "login": ("Failed admin sign-in", "Somebody, or this monitor, used a wrong password for the router.", 1, 600),
    "attack": ("Possible attack", "The router's own words. Check which device or address it names.", 1, 600),
    "new": ("New device", "It was never seen before. Check that you know it.", 1, 600),
    "stranger": ("Not in the device list", "It asked for an address, but the router never listed it as connected. "
                 "Often a phone with a private address, or a short visit.", 1, 600),
    "clash": ("Address conflict", "It asked for an address that another device has. The router refused, so it had to ask again.", 1, 600),
    "refused": ("Keeps being refused an address", "The device may be offline while this goes on.", 5, 600),
    "asking": ("Keeps asking for an address", "It may not receive the answers, often because of a weak link.", 6, 600),
    "moving": ("Keeps moving between units or bands", "The units may be steering it back and forth, or it stands between two.", 8, 1800),
    "dropping": ("Keeps dropping off", "Often a weak signal, or a device that sleeps a lot.", 5, 3600),
    "deauth": ("Many Wi-Fi disconnect messages", "Steering, a weak signal, or somebody forcing devices off.", 10, 600),
    "unstable": ("Unit keeps changing its link", "Check its cable and socket.", 1, 600),
}


def _rule(e: dict, names: Names) -> str | None:
    k, msg = e["kind"], e["message"]
    if e["source"] == "monitor":
        if k == "new_device" and e["mac"] not in names.new:
            return None
        return {"login_failed": "login", "new_device": "new", "client_roamed": "moving", "client_band": "moving",
                "client_disconnected": "dropping", "unstable": "unstable"}.get(k)
    if LOGIN.search(msg):
        return "login"
    if ATTACK.search(msg):
        return "attack"
    if DEAUTH.search(msg):
        return "deauth"
    if k.upper() != "DHCPD":
        return None
    if "already reserved by" in msg:
        return "clash"
    if msg.startswith("Send NAK"):
        return "refused"
    return "asking" if msg.startswith("Recv DISCOVER") else None


def flag(entries: list[dict], names: Names) -> list[dict]:
    """Mark suspicious entries, and return one finding per rule and device, most recent first."""
    restarts = [e["ts"] for e in entries if e.get("clock") is False]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for e in reversed(entries):
        rule = _rule(e, names)
        if rule in ("refused", "asking") and any(0 <= e["ts"] - t < RESTART_S for t in restarts):
            rule = None
        if rule:
            groups[rule, e["device"]].append(e)
        if e["kind"].upper() == "DHCPD" and e["mac"] and not names.known(e["mac"]):
            groups["stranger", e["device"]].append(e)
    out = []
    for (rule, device), es in groups.items():
        title, why, need, window = RULES[rule]
        hit = set()
        for i in range(len(es) - need + 1):
            if es[i + need - 1]["ts"] - es[i]["ts"] <= window:
                hit.update(range(i, i + need))
        if hit:
            es = [es[i] for i in sorted(hit)]
            for e in es:
                e["flags"].append(title)
            out.append({"rule": rule, "title": title, "why": why, "device": device, "name": es[-1]["name"],
                        "count": len(es), "first": es[0]["ts"], "last": es[-1]["ts"], "message": es[-1]["message"]})
    return sorted(out, key=lambda f: -f["last"])


def view(entries: list[dict], findings: list[dict], since: float, until: float, device: str | None = None,
         source: str | None = None, level: str | None = None, q: str = "", limit: int = 300, buckets: int = 48) -> dict:
    """What the page shows. Counts and the chart follow every filter except the level, which the counts switch."""
    per: dict[str, dict] = {}
    for e in entries:
        d = per.setdefault(e["device"] or "", {"device": e["device"], "name": e["name"] or "No device named", "total": 0, "error": 0,
                                               "warning": 0, "info": 0, "suspicious": 0, "last": e["ts"]})
        d["total"] += 1
        d[e["level"]] += 1
        d["suspicious"] += bool(e["flags"])
    q = q.strip().lower()
    rows = [e for e in entries if (not device or e["device"] == device) and (not source or e["source"] == source)
            and (not q or any(q in str(e.get(k) or "").lower() for k in ("message", "name", "kind", "mac", "plain")))]
    step = max(1.0, (until - since) / buckets)
    chart = [{"ts": since + i * step, "error": 0, "warning": 0, "info": 0} for i in range(buckets)]
    counts = {"total": len(rows), "error": 0, "warning": 0, "info": 0, "suspicious": 0}
    for e in rows:
        counts[e["level"]] += 1
        counts["suspicious"] += bool(e["flags"])
        chart[max(0, min(buckets - 1, int((e["ts"] - since) / step)))][e["level"]] += 1
    shown = [e for e in rows if not level or (e["flags"] if level == "suspicious" else e["level"] == level)]
    return {"counts": counts, "chart": chart, "step": step, "entries": shown[:limit], "matching": len(shown),
            "findings": [f for f in findings if not device or f["device"] == device],
            "devices": sorted(per.values(), key=lambda d: (-d["suspicious"], -d["error"], -d["warning"], -d["total"]))}
