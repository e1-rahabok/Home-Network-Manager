"""Listen quietly for what devices announce on the LAN (mDNS, SSDP, DHCP). Nothing is ever sent to a device.

Joining the two multicast groups is the only thing other equipment can notice. A port that can't be opened
(DHCP needs administrator rights on Linux) is left out and shown as such in Settings.
"""
from __future__ import annotations

import logging
import os
import select
import socket
import threading
import time
from urllib.parse import urlparse

from .announce import parse_dhcp, parse_mdns, parse_ssdp

log = logging.getLogger(__name__)
RECHECK_S = 60        # this computer's address changes when it moves between cable and Wi-Fi
FRESH_S = 5 * 60      # an IP-to-device match older than this may be wrong, so it is not used
MAX_WAITING = 200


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


def _open(kind: str, me: str) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if kind == "DHCP":
            # On Windows bind to the LAN address, so address sharing for virtual machines keeps its own port 67.
            s.bind((me if os.name == "nt" else "", 67))
        else:
            group, port = {"mDNS": ("224.0.0.251", 5353), "SSDP": ("239.255.255.250", 1900)}[kind]
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            s.bind(("", port))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton(me))
        return s
    except OSError:
        s.close()
        raise


class Listener:
    def __init__(self, router_url: str, collector):
        self.router_url, self.col = router_url, collector
        self.active: list[str] = []
        self._waiting: dict[str, dict] = {}  # DHCP facts of devices the router has not listed yet
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, name="listen", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        socks: dict[socket.socket, str] = {}
        me, checked = None, 0.0
        while not self._stop.is_set():
            if time.monotonic() - checked > RECHECK_S or not checked:
                checked = time.monotonic()
                now = lan_address(self.router_url)
                if now != me:
                    for s in socks:
                        s.close()
                    me, socks = now, {}
                    for kind in ("mDNS", "SSDP", "DHCP") if me else ():
                        try:
                            socks[_open(kind, me)] = kind
                        except OSError as exc:
                            log.info("not listening for %s: %s", kind, exc)
                    self.active = list(socks.values())
                self.flush()
            if not socks:
                self._stop.wait(5)
                continue
            try:
                for s in select.select(list(socks), [], [], 1)[0]:
                    data, (ip, _) = s.recvfrom(9000)
                    self.handle(socks[s], data, ip)
            except OSError:  # the network changed under us: open everything again
                for s in socks:
                    s.close()
                socks, me, self.active = {}, None, []
                self._stop.wait(5)
                checked = 0.0
            except Exception:  # noqa: BLE001  one odd packet must not end the listening
                log.exception("announcement ignored")

    def handle(self, kind: str, data: bytes, ip: str) -> None:
        if kind == "DHCP":
            got = parse_dhcp(data)
            if got and got[1] and (got[0] in self._waiting or len(self._waiting) < MAX_WAITING):
                self._waiting[got[0]] = got[1]
                self.flush()
            return
        facts = parse_mdns(data) if kind == "mDNS" else parse_ssdp(data)
        mac = self.col.mac_at(ip, FRESH_S) if facts else None
        if mac:
            self.col.store.add_facts(mac, kind, facts)

    def flush(self) -> None:
        known = self.col.store.known_macs() if self._waiting else set()
        for mac in [m for m in self._waiting if m in known]:
            self.col.store.add_facts(mac, "DHCP", self._waiting.pop(mac))
