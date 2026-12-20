"""Questions the active scan asks one device, and how the answers are read.

Every probe is the normal opening of a protocol: no password is ever tried, nothing is changed, and only the
scanned address is contacted. Each probe returns {'maker', 'model', 'os', 'name', 'details': [[label, value]]},
with only the keys it learned. Answers come from any device, so reads are limited and text is cleaned.
"""
from __future__ import annotations

import http.client
import json
import platform
import re
import socket
import ssl
import struct
import subprocess
import time
import uuid
from html import unescape
from urllib.parse import unquote, urlparse

from .announce import clean, parse_mdns

MAX_BODY = 65536
WAIT_S = 3.0


def _udp(ip: str, port: int, data: bytes, wait: float = 1.5, many: bool = False) -> list[bytes]:
    out: list[bytes] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        end = time.monotonic() + wait
        try:
            s.sendto(data, (ip, port))
            while (left := end - time.monotonic()) > 0 and len(out) < 30:
                s.settimeout(left)
                got, (src, _) = s.recvfrom(9000)
                if src == ip:
                    out.append(got)
                    if not many:
                        break
        except OSError:
            pass
    return out


def _facts(details: list[tuple[str, object]] = (), **known) -> dict:
    out = {k: v for k, v in ((k, clean(v)) for k, v in known.items()) if v}
    rows = [[k, clean(str(v), 160)] for k, v in details if v]
    if rows:
        out["details"] = rows
    return out


# ---- ping: the starting TTL differs between system families ------------------
def ping_ttl(ip: str) -> int | None:
    win = platform.system() == "Windows"
    cmd = ["ping", "-n", "2", "-w", "1500", ip] if win else ["ping", "-c", "2", "-W", "2", ip]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW if win else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"ttl[=:](\d+)", r.stdout, re.I)
    return int(m[1]) if m else None


def family(ttl: int | None) -> str | None:
    if ttl is None:
        return None
    return "Linux, Android or Apple family" if ttl <= 64 else "Windows family" if ttl <= 128 else "network equipment or embedded"


# ---- Windows file sharing: computer name and exact Windows build --------------
def _smb(command: int, message: int, body: bytes) -> bytes:
    head = b"\xfeSMB" + struct.pack("<HHIHHIIQIIQ16s", 64, 0, 0, command, 31, 0, 0, message, 0, 0, 0, b"")
    return struct.pack("!I", len(head) + len(body)) + head + body


def _smb_read(s: socket.socket) -> bytes:
    def exactly(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            part = s.recv(n - len(buf))
            if not part:
                raise OSError("closed")
            buf += part
        return buf

    return exactly(min(struct.unpack("!I", exactly(4))[0] & 0xFFFFFF, MAX_BODY))


def parse_ntlm(data: bytes) -> dict:
    """Read the server's NTLM challenge, which it sends before any sign-in."""
    i = data.find(b"NTLMSSP\0\x02\0\0\0")
    if i < 0:
        return {}
    d, names = data[i:], {}
    try:
        size, _, at = struct.unpack_from("<HHI", d, 40)
        major, minor, build = struct.unpack_from("<BBH", d, 48)
        end = min(at + size, len(d))
        while at + 4 <= end:
            kind, n = struct.unpack_from("<HH", d, at)
            if kind == 0:
                break
            names[kind] = d[at + 4:at + 4 + n].decode("utf-16-le", "replace")
            at += 4 + n
    except struct.error:
        return {}
    system = None
    if major >= 10 and build:
        system = f"Windows {'11' if build >= 22000 else '10'} or Server (build {build})"
    elif major == 6 and build:
        system = f"Windows (version {major}.{minor}, build {build})"
    same = (names.get(2) or "").lower() == (names.get(1) or "").lower()
    return _facts([("Computer name", names.get(1)), ("Full name", names.get(3) if names.get(3) != names.get(1) else None),
                   ("Domain", None if same else names.get(2))], os=system, name=names.get(1))


def smb(ip: str) -> dict:
    flags = 0x1 | 0x4 | 0x200 | 0x8000 | 0x80000 | 0x800000 | 0x2000000
    hello = b"NTLMSSP\0" + struct.pack("<II", 1, flags) + bytes(16) + b"\x0a\0\0\0\0\0\0\x0f"
    dialects = (0x0202, 0x0210, 0x0300, 0x0302)
    with socket.create_connection((ip, 445), timeout=WAIT_S) as s:
        s.sendall(_smb(0, 0, struct.pack("<HHHHI16sQ", 36, len(dialects), 1, 0, 0, uuid.uuid4().bytes, 0)
                       + struct.pack("<4H", *dialects)))
        first = _smb_read(s)
        s.sendall(_smb(1, 1, struct.pack("<HBBIIHHQ", 25, 0, 1, 0, 0, 88, len(hello), 0) + hello))
        out = parse_ntlm(_smb_read(s))
    if first[:4] == b"\xfeSMB" and len(first) >= 70:
        dialect = struct.unpack_from("<H", first, 68)[0]
        out.setdefault("details", []).append(["File sharing", f"SMB {dialect >> 8}.{dialect >> 4 & 15}.{dialect & 15}"])
    return out


def parse_netbios(d: bytes) -> dict:
    if len(d) < 57:
        return {}
    computer = group = None
    for i in range(d[56]):
        row = d[57 + 18 * i:75 + 18 * i]
        if len(row) < 18 or row[15] != 0:
            continue
        name = row[:15].decode("ascii", "replace").strip()
        if row[16] & 0x80:
            group = group or name
        else:
            computer = computer or name
    return _facts([("Computer name", computer), ("Workgroup", group)], name=computer)


def netbios(ip: str) -> dict:
    q = struct.pack("!6H", 0x4D48, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack("!HH", 0x21, 1)
    got = _udp(ip, 137, q)
    return parse_netbios(got[0]) if got else {}


# ---- cameras and smart home --------------------------------------------------
def parse_onvif(d: bytes) -> dict:
    scopes: dict[str, str] = {}
    for m in re.finditer(r"onvif://www\.onvif\.org/(name|hardware|location)/([^\s<]+)", d.decode("utf-8", "replace"), re.I):
        scopes.setdefault(m[1].lower(), unquote(m[2]))
    return _facts([("Camera name", scopes.get("name")), ("Camera hardware", scopes.get("hardware")),
                   ("Camera location", scopes.get("location"))], model=scopes.get("hardware"), name=scopes.get("name"))


def onvif(ip: str) -> dict:
    ask = ('<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
           'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
           f'<e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID><w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
           '<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
           '<e:Body><d:Probe/></e:Body></e:Envelope>')
    got = _udp(ip, 3702, ask.encode())
    return parse_onvif(got[0]) if got else {}


def parse_tplink(d: bytes) -> dict:
    """TP-Link's own discovery answer (Tapo and newer Kasa): a 16-byte header, then JSON."""
    try:
        r = json.loads(d[16:])["result"]
        kind = str(r.get("device_type") or "")
        return _facts([("Device family", kind), ("Firmware", r.get("firmware_version") or r.get("fw_ver")),
                       ("Hardware version", r.get("hardware_version") or r.get("hw_ver"))],
                      maker="TP-Link", model=r.get("device_model"), name=r.get("device_name"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def tplink(ip: str) -> dict:
    got = _udp(ip, 20002, bytes.fromhex("020000010000000000000000463cb5d3"))
    return parse_tplink(got[0]) if got else {}


# ---- UPnP ---------------------------------------------------------------------
def parse_upnp(text: str) -> dict:
    def tag(name: str) -> str | None:
        m = re.search(rf"<{name}>([^<]*)</{name}>", text)
        return unescape(m[1]) if m else None

    return _facts([("UPnP name", tag("friendlyName")), ("Model description", tag("modelDescription")),
                   ("Model number", tag("modelNumber"))], maker=tag("manufacturer"), model=tag("modelName"), name=tag("friendlyName"))


def upnp(ip: str) -> dict:
    ask = f'M-SEARCH * HTTP/1.1\r\nHOST: {ip}:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: upnp:rootdevice\r\n\r\n'
    for d in _udp(ip, 1900, ask.encode(), 2):
        text = d.decode("utf-8", "replace")
        server = re.search(r"^server:\s*(.+)$", text, re.I | re.M)
        out = _facts([("UPnP software", server[1])] if server else [])
        where = re.search(r"^location:\s*(\S+)", text, re.I | re.M)
        u = urlparse(where[1]) if where else None
        if u and u.scheme == "http" and u.hostname == ip:  # never follow a device to another address
            try:
                page = http_get(ip, u.port or 80, False, u.path or "/")
            except (OSError, http.client.HTTPException):
                return out
            got = parse_upnp(page["body"])
            return {**out, **got, "details": out.get("details", []) + got.get("details", [])}
        return out
    return {}


# ---- mDNS ----------------------------------------------------------------------
def _question(names: list[tuple[list[str], int]]) -> bytes:
    q = b"".join(b"".join(bytes([len(p.encode()[:63])]) + p.encode()[:63] for p in labels) + b"\0"
                 + struct.pack("!HH", kind, 0x8001) for labels, kind in names)
    return struct.pack("!6H", 0, 0, len(names), 0, 0, 0) + q


SERVICE_TYPES = ("_services._dns-sd._udp", "_ipp._tcp", "_googlecast._tcp", "_airplay._tcp", "_raop._tcp", "_hap._tcp",
                 "_companion-link._tcp", "_smb._tcp", "_ssh._tcp", "_http._tcp", "_workstation._tcp", "_androidtvremote2._tcp",
                 "_spotify-connect._tcp", "_matter._tcp")


def mdns(ip: str) -> dict:
    facts: dict = {}

    def take(names: list[tuple[list[str], int]]) -> None:
        for d in _udp(ip, 5353, _question(names), 1.5, many=True):
            got = parse_mdns(d)
            both = sorted({*facts.get("services", []), *got.pop("services", [])})
            facts.update({**got, **facts})
            if both:
                facts["services"] = both

    take([(x.split(".") + ["local"], 12) for x in SERVICE_TYPES] + [(ip.split(".")[::-1] + ["in-addr", "arpa"], 12)])
    for name in {facts.get("host"), facts.get("announced_name")} - {None}:
        take([([name, "_device-info", "_tcp", "local"], 16)])  # Apple devices and Linux give their model here
    out = _facts([("Local name", facts["host"] + ".local" if facts.get("host") else None)], model=facts.get("model"),
                 name=facts.get("announced_name") or facts.get("host"))
    if facts.get("services"):
        out["services"] = facts["services"]
    return out


# ---- what an open port says ------------------------------------------------------
def _tls() -> ssl.SSLContext:
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # home devices use self-signed and old certificates; nothing secret is sent
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    try:
        c.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    return c


def cert_names(der: bytes) -> dict:
    """Issuer and subject names in a certificate, found by their fixed identifiers."""
    def values(oid: bytes) -> list[str]:
        out = []
        for m in re.finditer(re.escape(b"\x06\x03" + oid) + rb"[\x0c\x13\x14\x16](.)", der, re.S):
            n = m[1][0]
            if n < 128:
                out.append(clean(der[m.end():m.end() + n]) or "")
        return [x for x in out if x]

    cn, org = values(b"\x55\x04\x03"), values(b"\x55\x04\x0a")
    return {k: v for k, v in {"cert_name": cn[-1] if cn else None, "cert_org": org[-1] if org else None}.items() if v}


def http_get(ip: str, port: int, tls: bool, path: str = "/") -> dict:
    """One page, at most 64 KB, without following redirects."""
    if tls:
        conn = http.client.HTTPSConnection(ip, port, timeout=WAIT_S, context=_tls())
    else:
        conn = http.client.HTTPConnection(ip, port, timeout=WAIT_S)
    try:
        conn.connect()
        der = conn.sock.getpeercert(True) if tls else None
        version = conn.sock.version() if tls else None
        out = {"tls": version, **(cert_names(der) if der else {}), "body": ""}
        try:
            conn.request("GET", path, headers={"User-Agent": "HomeNetworkManager", "Connection": "close"})
            r = conn.getresponse()
            out.update(status=r.status, server=r.getheader("Server"), auth=r.getheader("WWW-Authenticate"),
                       to=r.getheader("Location"), body=r.read(MAX_BODY).decode("utf-8", "replace"))
        except (OSError, http.client.HTTPException):
            if not tls:
                raise
        return out
    finally:
        conn.close()


def describe_page(p: dict) -> list[str]:
    title = re.search(r"<title[^>]*>(.*?)</title>", p.get("body", ""), re.I | re.S)
    realm = re.search(r'realm="([^"]*)"', p.get("auth") or "")
    rows = [f'"{clean(unescape(title[1]))}"' if title and clean(title[1]) else None,
            f"server {p['server']}" if p.get("server") else None, f"sign-in: {realm[1]}" if realm and realm[1] else None,
            f"certificate for {p['cert_name']}" if p.get("cert_name") else None,
            f"by {p['cert_org']}" if p.get("cert_org") else None, p.get("tls"),
            f"answer {p['status']}" if p.get("status") else None]
    return [c for c in (clean(r, 100) for r in rows if r) if c]


BINARY = {53, 135, 139, 445, 3389, 62078}  # these don't speak text, so a web request would only confuse them
TLS_FIRST = {443, 465, 636, 853, 990, 993, 995, 5061, 6443, 8009, 8443, 8883, 9443}


def port_detail(ip: str, port: int) -> list[str]:
    if port in BINARY:
        return []
    if port == 554 or port == 8554:
        try:
            with socket.create_connection((ip, port), timeout=WAIT_S) as s:
                s.sendall(f"OPTIONS rtsp://{ip}:{port}/ RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode())
                text = s.recv(2048).decode("utf-8", "replace")
            m = re.search(r"^server:\s*(.+)$", text, re.I | re.M)
            return [x for x in ("video stream" if text.startswith("RTSP/") else None, clean(m[1]) if m else None) if x]
        except OSError:
            return []
    if port not in TLS_FIRST and port not in (80, 8080):
        try:
            with socket.create_connection((ip, port), timeout=WAIT_S) as s:
                s.settimeout(1.2)
                hello = clean(re.sub(rb"\xff[\xfb-\xfe].", b"", s.recv(512), flags=re.S), 120)
            if hello:
                return [hello]  # SSH, FTP and mail servers introduce themselves
        except OSError:
            pass
    for tls in ((True, False) if port in TLS_FIRST else (False, True)):
        try:
            return describe_page(http_get(ip, port, tls))
        except (OSError, http.client.HTTPException, ValueError):
            continue
    return []


def system_from_banner(lines: list[str]) -> str | None:
    """An SSH greeting often names the Linux distribution."""
    for t in lines:
        m = re.search(r"SSH-2\.0-\S+\s+(Debian|Ubuntu|Raspbian|FreeBSD)(?:\S*\+deb(\d+))?", t)
        if m:
            return f"{m[1]} {m[2] or ''}".strip()
        if "OpenSSH_for_Windows" in t:
            return "Windows"
    return None


# ---- printers --------------------------------------------------------------------
def parse_ipp(d: bytes) -> dict:
    found, i = {}, 8
    try:
        while i < len(d) and d[i] != 3:
            if d[i] < 0x10:
                i += 1
                continue
            n = struct.unpack_from("!H", d, i + 1)[0]
            key = d[i + 3:i + 3 + n].decode("ascii", "replace")
            size = struct.unpack_from("!H", d, i + 3 + n)[0]
            if key:
                found[key] = d[i + 5 + n:i + 5 + n + size]
            i += 5 + n + size
    except struct.error:
        pass
    g = lambda k: clean(found.get(k))  # noqa: E731
    return _facts([("Printer name", g("printer-info")), ("Printer location", g("printer-location")),
                   ("Printer firmware", g("printer-firmware-string-version"))], model=g("printer-make-and-model"), name=g("printer-info"))


def ipp(ip: str) -> dict:
    def attr(tag: int, key: str, value: str) -> bytes:
        return bytes([tag]) + struct.pack("!H", len(key)) + key.encode() + struct.pack("!H", len(value)) + value.encode()

    ask = b"\x01\x01\x00\x0b\0\0\0\x01\x01" + attr(0x47, "attributes-charset", "utf-8") + \
        attr(0x48, "attributes-natural-language", "en") + attr(0x45, "printer-uri", f"ipp://{ip}/ipp/print") + b"\x03"
    conn = http.client.HTTPConnection(ip, 631, timeout=WAIT_S)
    try:
        conn.request("POST", "/ipp/print", ask, {"Content-Type": "application/ipp"})
        return parse_ipp(conn.getresponse().read(MAX_BODY))
    finally:
        conn.close()


def identify(ip: str, ports: list[int]) -> dict:
    """Ask every question that fits this device and put the answers together. The first answer for a field wins."""
    asks = [tplink, onvif, ipp if 631 in ports else None, upnp, mdns, smb if 445 in ports else None, netbios]
    out: dict = {"details": []}
    for ask in filter(None, asks):
        try:
            got = ask(ip)
        except (OSError, http.client.HTTPException, ValueError, struct.error):
            continue
        for k, v in got.items():
            if k == "details":
                out["details"] += [r for r in v if r not in out["details"]]
            else:
                out.setdefault(k, v)
    return out
