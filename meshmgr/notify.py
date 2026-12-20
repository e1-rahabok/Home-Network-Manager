"""Optional phone notifications through an ntfy server. Off unless NTFY_URL and NTFY_TOPIC are set.

Nothing is sent anywhere by default. Point NTFY_URL at a server in the home to keep alert text on-premises.
"""
from __future__ import annotations

import logging
import threading
import time

import requests

from .config import Settings
from .store import Store

log = logging.getLogger(__name__)
CHECK_S = 5
MAX_AGE_S = 6 * 3600  # after a long outage, do not flood the phone with old alerts
# Besides everything critical, these are worth a buzz. Roams and parent changes are too chatty.
EXTRA_KINDS = {"wired_speed_drop", "wired_restored", "stable", "reachable", "node_online", "node_restarted",
               "firmware_changed", "firmware_mismatch", "new_device"}


def wanted(e: dict) -> bool:
    return e["severity"] == "critical" or e["kind"] in EXTRA_KINDS


class Notifier:
    def __init__(self, settings: Settings, store: Store):
        self.s, self.store = settings, store
        self._stop = threading.Event()

    @property
    def enabled(self) -> bool:
        return bool(self.s.ntfy_url and self.s.ntfy_topic)

    def start(self) -> None:
        if self.enabled:
            threading.Thread(target=self._loop, name="notify", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:  # noqa: BLE001
                log.exception("notification failed")
            self._stop.wait(CHECK_S)

    def run_once(self) -> None:
        """Send new events in order. A failed send is retried next time, so a short outage loses nothing."""
        last = self.store.get_kv("notified_event_id")
        if last is None:  # first run: start from now, not from old history
            self.store.set_kv("notified_event_id", self.store.max_event_id())
            return
        for e in self.store.events_after(last):
            if wanted(e) and time.time() - e["ts"] < MAX_AGE_S:
                try:
                    self._send(e)
                except requests.RequestException as exc:
                    log.warning("notification not sent, will retry: %s", exc.__class__.__name__)
                    return
            self.store.set_kv("notified_event_id", e["id"])

    def _send(self, e: dict) -> None:
        headers = {"Authorization": f"Bearer {self.s.ntfy_token}"} if self.s.ntfy_token else {}
        r = requests.post(self.s.ntfy_url, timeout=10, headers=headers, json={
            "topic": self.s.ntfy_topic, "title": "Home mesh", "message": e["message"],
            "priority": 4 if e["severity"] == "critical" else 3})
        r.raise_for_status()
