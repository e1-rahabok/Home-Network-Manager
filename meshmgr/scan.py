"""A light check of one device, or of all connected devices in turn, only when the person presses the button.

It tries a short list of common ports one at a time with a pause between them, and asks the device once (mDNS)
what it offers. Nothing here is called from a timer. Mesh units and the router are always refused.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
import threading
import time
from urllib.parse import urlparse

from .announce import mdns_question, parse_mdns
from .ping import ping

log = logging.getLogger(__name__)
PORTS = {21: "File transfer (FTP)", 22: "Remote login (SSH)", 23: "Remote login (Telnet, not encrypted)", 53: "DNS",
         80: "Web page", 139: "Windows file sharing", 443: "Secure web page", 445: "Windows file sharing",
         554: "Camera stream (RTSP)", 631: "Printing (IPP)", 1883: "MQTT", 2020: "Camera control (ONVIF)",
         3389: "Remote desktop", 5000: "Web or AirPlay service", 5900: "Screen sharing (VNC)", 7000: "AirPlay",
         8008: "Google Cast", 8009: "Google Cast", 8080: "Web page", 8123: "Home Assistant", 8443: "Secure web page",
         32400: "Plex", 62078: "iPhone or iPad sync"}
PAUSE_S = 0.25
TIMEOUT_S = 1.2
COOLDOWN_S = 60
FRESH_S = 5 * 60


class Refused(Exception):
    pass


def _try_port(ip: str, port: int) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=TIMEOUT_S):
            return True
    except OSError:
        return False


def _ask(ip: str) -> dict:
    facts: dict = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(1.0)
        end = time.monotonic() + 2
        try:
            s.sendto(mdns_question(), (ip, 5353))
            while time.monotonic() < end:
                data, (src, _) = s.recvfrom(9000)
                if src == ip:
                    got = parse_mdns(data)
                    got["services"] = sorted({*facts.get("services", []), *got.get("services", [])})
                    facts.update({k: v for k, v in got.items() if v})
        except OSError:
            pass
    return facts


class Scanner:
    def __init__(self, collector):
        self.col = collector
        self._lock = threading.Lock()
        self.running: str | None = None
        self._last: dict[str, float] = {}
        self.batch: dict | None = None  # progress of the last "scan all"
        self._cancel = threading.Event()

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

    def start(self, mac: str) -> None:
        ip = self.target(mac)
        with self._lock:
            if self.running or (self.batch and self.batch["active"]):
                raise Refused("Another scan is running. Only one device is scanned at a time.")
            if time.monotonic() - self._last.get(mac, -COOLDOWN_S) < COOLDOWN_S:
                raise Refused("This device was scanned less than a minute ago.")
            self.running, self._last[mac] = mac, time.monotonic()
        threading.Thread(target=self._run, args=(mac, ip), name="scan", daemon=True).start()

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
        threading.Thread(target=self._run_all, args=(macs,), name="scan-all", daemon=True).start()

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

    def _run(self, mac: str, ip: str) -> bool:
        try:
            found = []
            awake = ping(ip) is not None  # Windows can't tell a closed port from a silent one in this time
            for port, what in PORTS.items():
                if self._cancel.is_set() and self.batch and self.batch["active"]:
                    return False  # a half-finished result would mislead, so the old one stays
                if _try_port(ip, port):
                    found.append({"port": port, "what": what})
                time.sleep(PAUSE_S)
            facts = _ask(ip)
            self.col.store.add_facts(mac, "scan", {**facts, "ports": found, "answered": awake or bool(found) or bool(facts),
                                                   "tried": len(PORTS)}, replace=True)
            self.col.store.add_event("client", "device_scanned", mac,
                                     f"Scanned on request: {len(found)} of {len(PORTS)} common ports open")
            return True
        except Exception:  # noqa: BLE001
            log.exception("scan failed")
            return False
        finally:
            self.running = None
