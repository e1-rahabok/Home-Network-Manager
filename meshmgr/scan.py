"""An active scan of one device, or of all connected devices in turn, only when the person presses the button.

It tries about 1,100 TCP ports, then asks each open service and a few discovery protocols what the device is
(see probes.py). No password is ever tried. Nothing here is called from a timer. Mesh units and the router are
always refused, because heavy reads have frozen the router's web admin before.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from .probes import family, identify, ping_ttl, port_detail, system_from_banner

log = logging.getLogger(__name__)
KNOWN = {21: "File transfer (FTP)", 22: "Remote login (SSH)", 23: "Remote login (Telnet, not encrypted)", 25: "Mail",
         53: "DNS", 80: "Web page", 88: "Apple or Windows sign-in (Kerberos)", 111: "Unix services", 135: "Windows services (RPC)",
         139: "Windows file sharing (old)", 443: "Secure web page", 445: "Windows file sharing", 515: "Printing (LPD)",
         548: "Apple file sharing", 554: "Camera stream (RTSP)", 631: "Printing (IPP)", 1883: "MQTT", 2020: "Camera control (ONVIF)",
         2049: "File sharing (NFS)", 3306: "MySQL database", 3389: "Remote desktop", 5000: "Web or AirPlay service",
         5040: "Windows device platform", 5353: "Local names", 5357: "Windows device discovery", 5432: "PostgreSQL database",
         5555: "Android debugging", 5900: "Screen sharing (VNC)", 6379: "Redis database", 7000: "AirPlay", 7680: "Windows Update sharing",
         8008: "Google Cast", 8009: "Google Cast", 8080: "Web page", 8123: "Home Assistant", 8443: "Secure web page",
         8554: "Camera stream (RTSP)", 8710: "Home Network Manager", 8800: "Tapo camera video", 32400: "Plex", 62078: "iPhone or iPad sync"}
HIGH = (1080, 1400, 1433, 1521, 1723, 1843, 1900, 2000, 2121, 2222, 2323, 2375, 2869, 3000, 3001, 3128, 3478, 3689, 3702, 4000, 4070,
        4443, 4444, 5001, 5060, 5061, 5222, 5228, 5229, 5230, 5556, 5601, 5672, 5800, 5901, 5985, 5986, 6000, 6001, 6443, 6466, 6467,
        6666, 6667, 6668, 7001, 7070, 7100, 7443, 7676, 8000, 8001, 8002, 8081, 8082, 8083, 8086, 8088, 8089, 8090, 8096, 8180,
        8181, 8200, 8291, 8333, 8444, 8500, 8728, 8888, 8889, 8989, 9000, 9001, 9080, 9090, 9091, 9200, 9443, 9999, 10000,
        10001, 11434, 18789, 20002, 27017, 34567, 37777, 49152, 49153, 49154, 49155, 50000, 51827, 55443)
# 9100-9107 are left out on purpose: printers print whatever arrives there.
PORTS = sorted({*range(1, 1025), *KNOWN, *HIGH})
TIMEOUT_S = 1.2
AT_ONCE = 24
AT_ONCE_GENTLE = 8  # cameras and smart-home devices have little memory
COOLDOWN_S = 60
FRESH_S = 5 * 60


class Refused(Exception):
    pass


def _spawn(work, what: list) -> None:
    threading.Thread(target=work, args=(what,), name="scan", daemon=True).start()


def _try_port(ip: str, port: int) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=TIMEOUT_S):
            return True
    except OSError:
        return False


class Scanner:
    def __init__(self, collector):
        self.col = collector
        self._lock = threading.Lock()
        self.running: str | None = None
        self._last: dict[str, float] = {}
        self.batch: dict | None = None  # progress of the last "scan all"
        self._cancel = threading.Event()
        self.step = ""  # what the running scan is doing now

    def target(self, mac: str) -> str:
        """The address to check, or Refused with the reason."""
        snap = self.col.last or {}
        if not self.col.last_ts or time.time() - self.col.last_ts > FRESH_S:
            raise Refused("The router list is more than 5 minutes old, so the address may belong to another device now.")
        ip = next((c.get("ip") for c in snap.get("clients", []) if c.get("mac") == mac), None)
        if not ip:
            raise Refused("This device is not connected now.")
        nodes = snap.get("nodes", [])
        units = {n.get("ip") for n in nodes} | set(self.col.node_ips.values()) | {urlparse(self.col.s.router_url).hostname}
        if ip in units or mac in {n.get("mac") for n in nodes} | set(self.col.node_ips):
            raise Refused("Mesh units are never scanned.")
        try:
            a = ipaddress.IPv4Address(ip)
        except ValueError:
            raise Refused("This device has no usable address.") from None
        if not a.is_private or a.is_loopback or a.is_link_local:
            raise Refused("Only devices on the home network can be scanned.")
        return ip

    def start(self, macs: list[str]) -> None:
        """One device, on each of its connections in turn: cable and Wi-Fi can answer differently."""
        todo = [(m, self.target(m)) for m in macs]
        mac = macs[0]
        with self._lock:
            if self.running or (self.batch and self.batch["active"]):
                raise Refused("Another scan is running. Only one device is scanned at a time.")
            if time.monotonic() - self._last.get(mac, -COOLDOWN_S) < COOLDOWN_S:
                raise Refused("This device was scanned less than a minute ago.")
            self._cancel.clear()
            self.running, self.step = mac, "Starting"
            self._last.update({m: time.monotonic() for m in macs})
        _spawn(self._run_one, todo)

    def _run_one(self, todo: list[tuple[str, str]]) -> None:
        for mac, ip in todo:
            self.running = mac
            if self._cancel.is_set() or not self._run(mac, ip):
                break
        self.running = None

    def start_all(self) -> None:
        """Every connected device, strictly one after the other."""
        macs = []
        for c in (self.col.last or {}).get("clients", []):
            try:
                self.target(c.get("mac"))
                macs.append(c["mac"])
            except Refused:
                continue
        with self._lock:
            if self.running or (self.batch and self.batch["active"]):
                raise Refused("A scan is already running.")
            if not macs:
                raise Refused("No connected device can be scanned right now. The router list may be out of date.")
            self._cancel.clear()
            self.batch = {"active": True, "total": len(macs), "done": 0, "skipped": 0, "stopped": False, "current": None,
                          "started": time.time(), "finished": None}
        _spawn(self._run_all, macs)

    def cancel(self) -> None:
        self._cancel.set()

    def _run_all(self, macs: list[str]) -> None:
        b = self.batch
        try:
            for mac in macs:
                if self._cancel.is_set():
                    break
                try:
                    ip = self.target(mac)  # looked up again: it may have left or changed address meanwhile
                except Refused:
                    b["skipped"] += 1
                    continue
                self.running = b["current"] = mac
                self._last[mac] = time.monotonic()
                b["done" if self._run(mac, ip) else "skipped"] += 1
        finally:
            b.update(active=False, current=None, finished=time.time(), stopped=self._cancel.is_set())

    def _open_ports(self, ip: str, at_once: int) -> list[int]:
        done = 0

        def one(port: int) -> int | None:
            nonlocal done
            if self._cancel.is_set():
                return None
            hit = _try_port(ip, port)
            done += 1
            self.step = f"Trying ports: {done} of {len(PORTS)}"
            return port if hit else None

        with ThreadPoolExecutor(max_workers=at_once) as pool:
            return [p for p in pool.map(one, PORTS) if p]

    def _run(self, mac: str, ip: str) -> bool:
        try:
            t0 = time.monotonic()
            kind = next((c.get("type") for c in (self.col.last or {}).get("clients", []) if c.get("mac") == mac), None)
            ttl = ping_ttl(ip)
            ports = self._open_ports(ip, AT_ONCE_GENTLE if kind in (None, "unknown", "camera", "iot", "printer") else AT_ONCE)
            found = []
            for port in ports:
                if self._cancel.is_set():
                    break
                self.step = f"Asking port {port} what it is"
                found.append({"port": port, "what": KNOWN.get(port, "Unknown service"), "detail": port_detail(ip, port)})
            self.step = "Asking the device what it is"
            facts = identify(ip, ports) if not self._cancel.is_set() else {}
            if self._cancel.is_set():
                return False  # a half-finished result would mislead, so the old one stays
            system = system_from_banner([t for p in found for t in p["detail"]])
            if system:
                facts.setdefault("os", system)
            answered = ttl is not None or bool(found) or any(facts.values())
            self.col.store.add_facts(mac, "scan", {**facts, "ports": found, "answered": answered, "tried": len(PORTS), "ip": ip,
                                                   "ttl": ttl, "family": family(ttl), "seconds": round(time.monotonic() - t0)},
                                     replace=True)
            self.col.store.add_event("client", "device_scanned", mac,
                                     f"Active scan on request: {len(found)} of {len(PORTS)} ports open")
            return True
        except Exception:  # noqa: BLE001
            log.exception("scan failed")
            return False
        finally:
            self.running, self.step = None, ""
