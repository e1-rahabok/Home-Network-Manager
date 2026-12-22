"""Two loops: router polling (every minute, every 10 s in live mode) and ping (15 s, 1 s in live mode)."""
from __future__ import annotations

import logging
import socket
import threading
import time
from urllib.parse import urlparse

from . import events as ev
from .config import Settings
from .logs import parse_log, utc_offset
from .links import lan_address, own_cable_speeds
from .own import own_details
from .parse import OBJECTS, dhcp_summary, normalise
from .ping import ping_all
from .profiles import newcomers
from .router import HB710, RouterBusy, WrongPassword
from .store import Store

log = logging.getLogger(__name__)
UNREACHABLE_AFTER_S = 30
WRONG_PASSWORD_BACKOFF_S = 30 * 60
LIVE_ROUTER_S = 10
LIVE_PING_S = 1
NORMAL_PING_S = 15
DHCP_EVERY_S = 1800  # the address range rarely changes
LOG_EVERY_S = 300  # the router keeps its log for hours, so there is no need to fetch it every minute
CONFIRM_TRIES, CONFIRM_WAIT_S = 6, 5  # the router restarts its Wi-Fi after a change, so reading it back can take a while
MONITOR_GAP_S = 90  # no pings for this long means this computer slept, not that the mesh was down


class NotChanged(RuntimeError):
    """A setting could not be changed, or it is not certain that it was."""


class Collector:
    def __init__(self, settings: Settings, store: Store):
        self.s = settings
        self.store = store
        self.router: HB710 | None = None
        self.last: dict | None = store.get_kv("last_snapshot")
        self.last_ts: float | None = store.get_kv("last_snapshot_ts")
        self.node_ips: dict[str, str] = store.get_kv("node_ips", {})  # MAC -> last address the router gave
        if self._remember_ips(self.last):
            store.set_kv("node_ips", self.node_ips)
        self.flaps: dict = store.get_kv("flaps", {})
        self.unstable = {n.get("name") for n in (self.last or {}).get("nodes", []) if n.get("unstable_changes")}
        if self.last:
            self.mark_devices(self.last)
        self.own = own_details()
        self.log_tried = 0.0
        self.dhcp_tried = 0.0
        self.dhcp: dict | None = store.get_kv("dhcp")
        self.empty_answers = 0
        self.log_read: float | None = store.get_kv("router_log_read")
        self.log_error: str | None = None
        self.status = "starting"
        self.paused_until = 0.0
        self.blocked_until = 0.0
        self.live_until = 0.0
        self.ping_down_since: dict[str, float] = {}
        self.ping_alerted: set[str] = set()
        self.ping_last: dict[str, float | None] = {}
        self.ping_last_ts: float | None = None
        self.dns_ms: float | None = None
        self.poll_seconds_last: float | None = None
        self._session = threading.Lock()  # the router has one admin session: a poll and a change never overlap
        self._stop = threading.Event()
        self._wake = threading.Event()

    # -- control ------------------------------------------------------------
    @property
    def live(self) -> bool:
        return time.time() < self.live_until

    def touch_live(self, seconds: float = 15) -> None:
        was = self.live
        self.live_until = max(self.live_until, time.time() + seconds)
        if not was:
            self._wake.set()

    def pause(self, minutes: int) -> None:
        self.paused_until = time.time() + minutes * 60
        self.status = f"paused for {minutes} min so you can use the web admin"

    def resume(self) -> None:
        self.paused_until = 0
        self.blocked_until = 0
        self._wake.set()

    def poll_now(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def start(self) -> None:
        threading.Thread(target=self._router_loop, name="router", daemon=True).start()
        threading.Thread(target=self._ping_loop, name="ping", daemon=True).start()

    def _router_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as exc:  # noqa: BLE001
                log.exception("poll failed")
                self.status = f"error: {exc}"
            self._wake.wait(LIVE_ROUTER_S if self.live else self.s.poll_seconds)
            self._wake.clear()

    def _ping_loop(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                self.ping_once()
            except Exception:  # noqa: BLE001
                log.exception("ping failed")
            step = LIVE_PING_S if self.live else NORMAL_PING_S
            self._stop.wait(max(0.2, step - (time.monotonic() - t0)))

    # -- ping ---------------------------------------------------------------
    def _remember_ips(self, snap: dict | None) -> bool:
        new = {n["mac"]: n["ip"] for n in (snap or {}).get("nodes", []) if n.get("mac") and n.get("ip")}
        changed = any(self.node_ips.get(m) != ip for m, ip in new.items())
        self.node_ips.update(new)
        return changed

    def _event(self, severity: str, kind: str, subject: str, message: str, ts: float) -> None:
        """Events of a unit already reported as unstable stay in the log but don't alert again."""
        if subject in self.unstable and kind in ev.FLAP_KINDS:
            severity, kind = "info" if severity == "info" else "warning", "repeat_" + kind
        self.store.add_event(severity, kind, subject, message, ts)

    def _silent_nodes(self, snap: dict) -> set[str]:
        down = {n["name"] for n in snap["nodes"]
                if (n.get("ip") or self.node_ips.get(n.get("mac"))) in self.ping_alerted}
        main = {n["name"] for n in snap["nodes"] if n.get("role") == "main"}
        return set() if down & main else down  # everything is silent: this server lost its own connection

    def _mark_answering(self, snap: dict, ts: float) -> None:
        """The router's mesh list can say "offline" for a unit that is up, so check it against ping."""
        fresh = self.ping_last_ts is not None and ts - self.ping_last_ts < 2 * NORMAL_PING_S
        for n in snap["nodes"]:
            if n.get("online") is False:
                ip = n.get("ip") or self.node_ips.get(n.get("mac"))
                n["answers_ping"] = bool(fresh and ip and self.ping_last.get(ip) is not None)

    def ping_targets(self) -> dict[str, str]:
        t = {urlparse(self.s.router_url).hostname or "192.168.0.1": "Main router"}
        nodes = (self.last or {}).get("nodes", [])
        for n in nodes:
            if n.get("ip"):
                t[n["ip"]] = n.get("name") or n["ip"]
        # While a node is offline the router gives no address: keep using the last one seen for its MAC.
        for n in nodes:
            ip = None if n.get("ip") else self.node_ips.get(n.get("mac"))
            if ip:
                t.setdefault(ip, n.get("name") or ip)
        # A configured address never stands in for a mesh node, because it may be out of date.
        names = {n.get("name") for n in nodes}
        t.update({ip: label for ip, label in self.s.extra_ping.items() if label not in names and ip not in t})
        t.update(self.s.internet_targets)
        return t

    def ping_once(self) -> None:
        ts = time.time()
        targets = self.ping_targets()
        if self.ping_last_ts is not None and ts - self.ping_last_ts > MONITOR_GAP_S:
            self.ping_down_since.clear()
            self.ping_alerted.clear()
            self.store.add_event("info", "monitor_gap", "server",
                                 f"This server was asleep or stalled for {int((ts - self.ping_last_ts) / 60)} min; "
                                 "nothing was recorded in that time", ts)
        for ip in set(self.ping_down_since) - set(targets):
            self.ping_down_since.pop(ip)
            self.ping_alerted.discard(ip)
        results = ping_all(targets)
        self.store.add_pings(ts, {ip: (targets[ip], rtt) for ip, rtt in results.items()})
        self.ping_last, self.ping_last_ts = results, ts
        for ip, rtt in results.items():
            label = targets[ip]
            if rtt is None:
                since = self.ping_down_since.setdefault(ip, ts)
                if ts - since >= UNREACHABLE_AFTER_S and ip not in self.ping_alerted:
                    self.ping_alerted.add(ip)
                    self._event("critical", "unreachable", label,
                                         f"{label} ({ip}) has not answered ping for {int(ts - since)} s", ts)
            else:
                since = self.ping_down_since.pop(ip, None)
                if ip in self.ping_alerted:
                    self.ping_alerted.discard(ip)
                    self._event("info", "reachable", label,
                                         f"{label} ({ip}) answers ping again after {int(ts - since)} s", ts)

    def ping_status(self) -> dict:
        targets = self.ping_targets()
        now = time.time()
        return {ip: {"label": label, "rtt_ms": self.ping_last.get(ip),
                     "down_s": round(now - self.ping_down_since[ip]) if ip in self.ping_down_since else 0,
                     "internet": ip in self.s.internet_targets}
                for ip, label in targets.items()}

    # -- router -------------------------------------------------------------
    def _dns_check(self) -> None:
        if not self.s.dns_check_host:
            return
        t0 = time.monotonic()
        try:
            socket.getaddrinfo(self.s.dns_check_host, 443)
            self.dns_ms = round((time.monotonic() - t0) * 1000, 1)
        except OSError:
            self.dns_ms = None

    def apply_overrides(self, snap: dict) -> None:
        ov = self.store.overrides()
        for c in snap.get("clients", []):
            o = ov.get(c.get("mac"))
            if o:
                c["name"] = o.get("name") or c.get("name")
                c["type"] = o.get("type") or c.get("type")

    @staticmethod
    def _add_own_speeds(snap: dict) -> None:
        """Fill in the cable speed of the computer this runs on, when the router doesn't know it."""
        missing = [c for c in snap.get("clients", []) if c.get("wired") and not c.get("rate_mbps")]
        own = own_cable_speeds() if missing else {}
        for c in missing:
            if c.get("mac") in own:
                c["rate_mbps"], c["rate_source"] = own[c["mac"]], "this computer"

    def mark_devices(self, snap: dict) -> None:
        """Tell the pages which entries are the same device."""
        known = {r["mac"]: r for r in self.store.clients()}
        for c in snap.get("clients", []) + [c for n in snap.get("nodes", []) for c in n.get("client_list", [])]:
            k = known.get(c.get("mac"), {})
            c["device"] = k.get("device", c.get("mac"))
            if c.get("type") in (None, "unknown"):
                c["type"] = k.get("type") or "unknown"

    def mac_at(self, ip: str, max_age_s: float) -> str | None:
        """The device that has this address now, or None when the router's list is too old to trust."""
        if not self.last or not self.last_ts or time.time() - self.last_ts > max_age_s:
            return None
        return next((c["mac"] for c in self.last.get("clients", []) if c.get("ip") == ip and c.get("mac")), None)

    def _read_log(self, raw: dict, ts: float) -> None:
        """Copy new System Log lines. A failure here never spoils the poll it is part of."""
        if ts - self.log_tried < LOG_EVERY_S:
            return
        self.log_tried = ts
        try:
            self.store.add_router_log(parse_log(self.router.read_log(), ts, utc_offset(raw)))
        except Exception as exc:  # noqa: BLE001
            log.warning("router log not read: %s", exc)
            self.log_error = exc.__class__.__name__
            return
        self.log_read, self.log_error = ts, None
        self.store.set_kv("router_log_read", ts)

    def _read_dhcp(self, ts: float) -> None:
        """Read the DHCP range now and then. A failure here never spoils the poll it is part of."""
        if ts - self.dhcp_tried < DHCP_EVERY_S:
            return
        self.dhcp_tried = ts
        try:
            summary = dhcp_summary(*self.router.read_dhcp())
        except Exception as exc:  # noqa: BLE001
            log.warning("DHCP settings not read: %s", exc)
            return
        if summary:
            self.dhcp = {**summary, "read": ts}
            self.store.set_kv("dhcp", self.dhcp)

    def set_band_steering(self, on: bool) -> None:
        self._change(f"Band Steering turned {'on' if on else 'off'}", lambda r: r.band_steering(),
                     lambda now: now is on, lambda r, now: r.set_band_steering(on))
        if self.last:
            self.last["band_steering"] = on
        self._wake.set()

    def use_one_name(self) -> None:
        """Give 5 GHz the same name as 2.4 GHz. The router splits the names when Band Steering is turned off."""
        def read(r):
            names = r.wifi_names()
            return names if r.band_steering() is False and {"2.4GHz", "5GHz"} <= names.keys() else None

        self._change("5 GHz given the same name as 2.4 GHz", read, lambda n: n is not None and n["2.4GHz"] == n["5GHz"],
                     lambda r, n: r.set_5ghz_name(n["2.4GHz"]))
        self._wake.set()

    def _change(self, what: str, read, done, send) -> None:
        """Change one router setting and read it back. Raises NotChanged unless the router confirms it."""
        with self._session:
            password = self.s.password()
            if not password or time.time() < self.blocked_until:
                raise NotChanged("The saved router password is missing or was rejected.")
            if self.router is None or self.router.password != password:
                self.router = HB710(self.s.router_url, self.s.username, password, self.s.verify_tls)
            sent = False
            for attempt in range(CONFIRM_TRIES):
                if attempt:
                    time.sleep(CONFIRM_WAIT_S)
                try:
                    self.router.login()
                    try:
                        now = read(self.router)
                        if done(now):
                            break
                        if now is None and not sent:
                            raise NotChanged("The router's current setting does not allow this, or could not be read. Nothing was changed.")
                        if not sent:
                            sent = True  # sent once only, even when the answer is lost
                            send(self.router, now)
                    finally:
                        self.router.logout()
                except NotChanged:
                    raise
                except WrongPassword as exc:
                    self.blocked_until = time.time() + WRONG_PASSWORD_BACKOFF_S
                    raise NotChanged("The router rejected the saved password.") from exc
                except RouterBusy as exc:
                    if not sent:
                        raise NotChanged("Someone is signed in to the router's own page. Sign out there and try again.") from exc
                except Exception as exc:  # noqa: BLE001
                    log.warning("changing a setting, attempt %d: %s", attempt + 1, exc)
                    if not sent:
                        raise NotChanged(f"The router could not be reached: {exc.__class__.__name__}") from exc
            else:
                self.store.add_event("warning", "setting_unconfirmed", "router",
                                     f"{what} from this site, but the router has not confirmed it", time.time())
                raise NotChanged("The change was sent, but the router has not confirmed it.")
            if sent:
                self.store.add_event("info", "setting_changed", "router", f"{what} from this site", time.time())

    def poll_once(self) -> None:
        with self._session:
            self._poll()

    def _poll(self) -> None:
        ts = time.time()
        t0 = time.monotonic()
        if ts < self.paused_until:
            self.store.add_poll(ts, False, "paused", None, 0)
            return
        if ts < self.blocked_until:
            self.store.add_poll(ts, False, "blocked", self.status, 0)
            return
        self._dns_check()

        password = self.s.password()
        if not password:
            self.status = "no router password saved yet: run `python -m meshmgr set-password` (ping only until then)"
            self.store.add_poll(ts, False, "no_password", None, time.monotonic() - t0)
            return
        if self.router is None or self.router.password != password:
            self.router = HB710(self.s.router_url, self.s.username, password, self.s.verify_tls)

        try:
            self.router.login()
        except RouterBusy as exc:
            self.status = "web admin is in use; router data skipped this round (ping still runs)"
            self.store.add_poll(ts, False, "busy", str(exc), time.monotonic() - t0)
            return
        except WrongPassword as exc:
            self.blocked_until = ts + WRONG_PASSWORD_BACKOFF_S
            self.status = ("the router rejected the saved password; waiting 30 min before trying again "
                           "(to avoid a lockout). Save the right one with `python -m meshmgr set-password`.")
            self.store.add_event("critical", "login_failed", "router", str(exc), ts)
            self.store.add_poll(ts, False, "wrong_password", str(exc), time.monotonic() - t0)
            return
        except Exception as exc:  # noqa: BLE001
            self.status = f"cannot reach the router web admin: {exc.__class__.__name__}"
            self.store.add_poll(ts, False, "unreachable", str(exc)[:300], time.monotonic() - t0)
            return

        try:
            raw = self.router.read_many(OBJECTS)
            self._read_log(raw, ts)
            self._read_dhcp(ts)
        finally:
            self.router.logout()

        snap = normalise(raw)
        # Now and then the router answers once with no units at all while the mesh is fine. Wait for a second such answer.
        self.empty_answers = 0 if snap["nodes"] else self.empty_answers + 1
        if self.empty_answers == 1 and (self.last or {}).get("nodes"):
            self.status = "the router returned an empty list once; keeping the last reading until the next one"
            self.store.add_poll(ts, False, "empty", None, time.monotonic() - t0)
            return
        ev.settle(self.last, snap)
        self._mark_answering(snap, ts)
        for n in snap["nodes"]:
            n["label_variant"] = self.s.unit_labels.get(n["name"])
        self.apply_overrides(snap)
        self._add_own_speeds(snap)
        snap["dns_ms"] = self.dns_ms
        if not self.live or int(ts) % 60 < LIVE_ROUTER_S:
            self.store.add_raw(ts, raw)
        wired = self.store.get_kv("wired_state", {})
        changes = ev.diff(self.last, snap) + ev.track_wired(wired, snap, ts, self.last)
        flaps = ev.track_flaps(self.flaps, snap, ts, self._silent_nodes(snap))
        self.store.set_kv("flaps", self.flaps)
        fresh = newcomers(snap["clients"], self.store.clients())
        self.store.add_snapshot(ts, snap)
        for severity, kind, subject, message in fresh:
            self.store.add_event(severity, kind, subject, message, ts)
            if kind == "new_device":
                self.store.add_new_device(subject, ts)
        me = lan_address(self.s.router_url) if self.own else None
        for c in snap["clients"]:
            if me and c.get("ip") == me and c.get("mac"):
                self.store.add_facts(c["mac"], "self", self.own)
            if c.get("mac") and c.get("vendor_class"):
                self.store.add_facts(c["mac"], "router", {"vendor_class": str(c["vendor_class"])[:80]})
        self.mark_devices(snap)
        self.store.set_kv("wired_state", wired)
        self.unstable = {n["name"] for n in snap["nodes"] if n.get("unstable_changes")}
        for severity, kind, subject, message in changes:
            self._event(severity, kind, subject, message, ts)
        for severity, kind, subject, message in flaps:
            self.store.add_event(severity, kind, subject, message, ts)
        if self._remember_ips(snap):
            self.store.set_kv("node_ips", self.node_ips)
        self.last, self.last_ts = snap, ts
        self.store.set_kv("last_snapshot", snap)
        self.store.set_kv("last_snapshot_ts", ts)
        n_ok = sum(1 for v in raw.values() if isinstance(v, list))
        self.poll_seconds_last = round(time.monotonic() - t0, 2)
        devices = len({c["device"] for c in snap.get("clients", [])})
        self.status = (f"ok: {len(snap['nodes'])} nodes, {devices} devices "
                       f"({n_ok}/{len(raw)} objects answered)")
        self.store.add_poll(ts, True, "ok", None, time.monotonic() - t0)
        if int(ts) % 86400 < self.s.poll_seconds:
            self.store.prune()
