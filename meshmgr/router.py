"""Client for the HB710 web API: reads, and two settings it may change (Band Steering, the 5 GHz name).

The HB710 ISP firmware speaks TP-Link's "cgi_gdpr" protocol (RSA-signed, AES-CBC
encrypted JSON acts), the same one the `tplinkrouterc6u` library implements as
TPLinkEXClient. We reuse its crypto and transport, and put a guard in front of it
so this program can only *read*: every act must be a get (go), get-list (gl) or
get-subtree (gs). The exceptions are turning Band Steering on or off, and naming the
5 GHz Wi-Fi. Every other set, add, delete and operation act (reboot,
upgrade, ...) raises ReadOnlyViolation before anything is sent.

The router allows one admin web session. Logging in throws out whoever is in the
web admin, so each poll first asks /cgi/getBusy; if someone is logged in we skip
the router part of that poll, and we log out again as soon as a poll is done.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass

import requests
import urllib3
from tplinkrouterc6u.client.ex import TPLinkEXClient, TPLinkEXClientGCM, TPLinkEXClientGCMOAEP

log = logging.getLogger(__name__)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

READ_OPS = {"go", "gl", "gs"}
ALLOWED_CGI = {"/cgi/logout"}
BAND_STEERING = "DEV2_WIFI_BANDSTEERING"
ROOT = "0,0,0,0,0,0"
ALLOWED_SETS = {(BAND_STEERING, ROOT, ROOT, (f'"enable":"{v}"',)) for v in "01"}
WIFI = "DEV2_ADT_WIFI_COMMON"  # also holds the Wi-Fi passwords, so it is never read whole and is not in SAFE_OBJECTS
WIFI_5G = "2,0,0,0,0,0"
NAME_SET = re.compile(r'"primarySSID":"[^"\\]{1,32}"')


class ReadOnlyViolation(RuntimeError):
    pass


class WrongPassword(RuntimeError):
    pass


class UnvettedObject(RuntimeError):
    """An object that has not been checked as safe to read on this router."""


class RouterBusy(RuntimeError):
    """Someone is logged in to the web admin; we stay out of their way."""


def _guard(acts) -> None:
    for act in acts:
        if act.type in READ_OPS:
            continue
        if act.type == "cgi" and act.oid in ALLOWED_CGI:
            continue
        if act.type == "so" and (act.oid, act.stack, act.pstack, tuple(act.attrs)) in ALLOWED_SETS:
            continue
        if (act.type, act.oid, act.stack, act.pstack, len(act.attrs)) == ("so", WIFI, WIFI_5G, ROOT, 1) \
                and NAME_SET.fullmatch(act.attrs[0]):
            continue
        raise ReadOnlyViolation(f"refusing '{act.type}' on {act.oid}: this tool may not change that")


def _read_only(cls):
    class ReadOnly(cls):
        def req_act(self, acts):
            _guard(acts)
            return super().req_act(acts)

    ReadOnly.__name__ = f"ReadOnly{cls.__name__}"
    return ReadOnly


VARIANTS = [_read_only(c) for c in (TPLinkEXClient, TPLinkEXClientGCM, TPLinkEXClientGCMOAEP)]


@dataclass
class BusyState:
    logged_in: bool
    busy: bool


class HB710:
    def __init__(self, url: str, username: str, password: str, verify_tls: bool = False, timeout: int = 15):
        self.url = url
        self.username = username
        self.password = password
        self.verify_tls = verify_tls
        self.timeout = timeout
        self._variant = None  # the client class that worked last time
        self.client = None

    # -- session ---------------------------------------------------------
    def busy_state(self) -> BusyState:
        r = requests.post(
            f"{self.url}/cgi/getBusy",
            headers={"Referer": f"{self.url}/"},
            verify=self.verify_tls,
            timeout=self.timeout,
        )
        text = r.text
        logged = re.search(r"isLogined\s*=\s*(\d+)", text)
        busy = re.search(r"isBusy\s*=\s*(\d+)", text)
        return BusyState(bool(logged and logged.group(1) == "1"), bool(busy and busy.group(1) == "1"))

    def login(self) -> None:
        state = self.busy_state()
        if state.logged_in:
            raise RouterBusy("the web admin is in use; skipping the router poll")
        variants = [self._variant] if self._variant else VARIANTS
        last = None
        for cls in variants:
            client = cls(self.url, self.password, username=self.username,
                         verify_ssl=self.verify_tls, timeout=self.timeout)
            try:
                client.authorize()
                self.client, self._variant = client, cls
                log.info("logged in to %s with %s", self.url, cls.__name__)
                return
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                # Stop at once on a wrong password: the router locks the account
                # after a few failed attempts, so never try another variant.
                if "wrong user or password" in msg or "71233" in msg:
                    raise WrongPassword("the router rejected the username or password") from exc
                last = exc
                log.debug("login with %s failed: %s", cls.__name__, msg)
        raise ConnectionError(f"could not log in to {self.url}: {last}")

    def logout(self) -> None:
        if self.client is None:
            return
        try:
            self.client.logout()
        except Exception as exc:  # noqa: BLE001
            log.debug("logout failed: %s", exc)
        finally:
            self.client = None

    # -- reads -----------------------------------------------------------
    def read(self, oid: str, op: str = "gl", attrs: list[str] | None = None,
             stack: str = "0,0,0,0,0,0") -> list[dict] | None:
        """Return the rows of one data object, or None if the firmware does not answer it."""
        from .parse import SAFE_OBJECTS

        if oid not in SAFE_OBJECTS:
            raise UnvettedObject(f"{oid} is not on the list of objects known to be safe to read")
        if self.client is None:
            raise RuntimeError("not logged in")
        Act = self.client.ActItem
        act = Act(op, oid, stack=stack, attrs=list(attrs or []))
        _, values = self.client.req_act([act])
        data = values[0] if values else None
        if data is None:
            return None
        rows = data if isinstance(data, list) else [data]
        return [r for r in rows if isinstance(r, dict)]

    def band_steering(self) -> bool | None:
        value = ((self.read(BAND_STEERING, "go", ["enable"]) or [{}])[0]).get("enable")
        return {"1": True, "0": False}.get(str(value))

    def set_band_steering(self, on: bool) -> None:
        if self.client is None:
            raise RuntimeError("not logged in")
        self.client.req_act([self.client.ActItem("so", BAND_STEERING, attrs=[f'"enable":"{int(on)}"'])])

    def wifi_names(self) -> dict[str, str]:
        """The main Wi-Fi name of each band. Asks for the names only, never the passwords."""
        if self.client is None:
            raise RuntimeError("not logged in")
        _, values = self.client.req_act([self.client.ActItem("gl", WIFI, attrs=["band", "primarySSID"])])
        rows = values[0] if values and isinstance(values[0], list) else []
        return {r["band"]: r["primarySSID"] for r in rows if r.get("band") and r.get("primarySSID")}

    def set_5ghz_name(self, name: str) -> None:
        if self.client is None:
            raise RuntimeError("not logged in")
        attr = f'"primarySSID":{json.dumps(name, ensure_ascii=False)}'
        self.client.req_act([self.client.ActItem("so", WIFI, stack=WIFI_5G, attrs=[attr])])

    def read_log(self) -> str:
        """The System Log as text, loaded the way the web admin's own log page does. Both paths are fixed, plain GETs."""
        if self.client is None:
            raise RuntimeError("not logged in")
        base = self.url.rstrip("/")
        self.client._request(f"{base}/main/log.htm", method="GET")
        code, body = self.client._request(f"{base}/cgi/log", method="GET")
        if code != 200:
            raise ConnectionError(f"the router answered {code} for its log")
        return body if re.search(r"^\d{4}-\d\d-\d\d ", body, re.M) else self.client._encryption.aes_decrypt(body)

    def read_dhcp(self) -> tuple[list[dict] | None, list[dict] | None]:
        """The DHCP pool and address reservations, read the way the web admin's DHCP page does:
        first a plain GET of that page (the router only answers these objects after it), then two reads."""
        if self.client is None:
            raise RuntimeError("not logged in")
        self.client._request(f"{self.url.rstrip('/')}/main/dhcp.htm", method="GET")
        pools = self.read("DEV2_DHCPV4_SERVER_POOL", "gl", ["enable", "X_TP_MainPool", "minAddress", "maxAddress", "leaseTime"])
        reserved = self.read("DEV2_DHCPV4_POOL_STATICADDR", "gl", ["enable", "chaddr", "yiaddr"])
        return pools, reserved

    def read_many(self, wanted: dict[str, str]) -> dict[str, list[dict] | None | dict]:
        """Read several objects; a failure on one object is recorded, not raised."""
        out: dict = {}
        for oid, op in wanted.items():
            t0 = time.monotonic()
            try:
                out[oid] = self.read(oid, op)
            except (ReadOnlyViolation, UnvettedObject):
                raise
            except Exception as exc:  # noqa: BLE001
                out[oid] = {"error": str(exc)[:300]}
            log.debug("%s %s in %.2fs", op, oid, time.monotonic() - t0)
        return out
