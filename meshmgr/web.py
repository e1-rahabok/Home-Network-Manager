"""Dashboard and JSON API. The controls affect this server only, except Band Steering and the 5 GHz name, which change the router."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .access import COOKIE, Pairing, is_loopback, local_name
from .backup import Backup
from .collector import Collector, NotChanged
from .config import Settings
from .devices import RULES
from .parse import dhcp_in_use
from .listen import Listener
from . import logs as lg
from .makers import Makers
from .notify import Notifier, wanted
from .profiles import Labels, profile
from .scan import Refused, Scanner
from .store import Store

STATIC = Path(__file__).parent / "static"
DEVICE_TYPES = [k for k, _ in RULES] + ["unknown"]


def load_switch(path: Path) -> dict | None:
    """An unmanaged switch can't be asked anything, so its ports are described by hand in data/switch.json."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        ports = [{"port": int(p["port"]), "run": str(p.get("run", "")), "to": p.get("to"), "note": p.get("note")}
                 for p in d["ports"]]
        up, panel = d["uplink"], None
        if d.get("panel"):  # a passive box between the switch and the rooms
            panel = {"name": str(d["panel"]["name"]),
                     "ports": [{"port": int(p["port"]), "run": str(p.get("run", "")), "to": p.get("to"), "note": p.get("note"),
                                "switch": int(p["switch"]) if p.get("switch") else None}
                               for p in d["panel"]["ports"]]}
        return {"name": str(d["name"]), "ports": ports, "panel": panel,
                "uplink": {"to": str(up["to"]), "port": int(up["port"]), "label": str(up.get("label", ""))}}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logging.getLogger(__name__).warning("ignoring %s: %r", path, exc)
        return None


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings.from_env()
    store = Store(s.db_path, s.raw_keep)
    backup = Backup(s, store)
    backup.restore()
    col = Collector(s, store)
    notifier = Notifier(s, store)
    pairing = Pairing(store)
    makers = Makers(s.db_path.parent / "makers.txt")
    labels = Labels(s.db_path.parent / "devices.json")
    listener = Listener(s.router_url, col)
    scanner = Scanner(col)

    @asynccontextmanager
    async def lifespan(app):
        col.start()
        notifier.start()
        listener.start()
        makers.start()
        backup.start()
        yield
        backup.stop()
        makers.stop()
        listener.stop()
        notifier.stop()
        col.stop()

    app = FastAPI(title="Home Network Manager", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.collector = col
    app.state.scanner = scanner
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def on_this_computer(request: Request) -> bool:
        return is_loopback(request.client.host if request.client else None) and \
            local_name(request.headers.get("host", ""))

    @app.middleware("http")
    async def access(request: Request, call_next):
        if not on_this_computer(request) and request.url.path not in ("/api/pair", "/api/hello"):
            auth = request.headers.get("authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else request.cookies.get(COOKIE)
            if not pairing.valid(token):
                return JSONResponse({"detail": "This device is not paired with Home Network Manager."}, 401)
        return await call_next(request)

    def only_here(request: Request) -> None:
        if not on_this_computer(request):
            raise HTTPException(403, "Only available on the computer that runs the server.")

    @app.post("/api/pair")
    def pair(body: dict = Body(...)):
        paired = pairing.pair(str(body.get("code", "")), str(body.get("name", "")))
        if paired is None:
            raise HTTPException(403, "Wrong or expired code. Create a new one in Settings.")
        return {**paired, "last_alert_id": store.max_event_id()}

    @app.get("/api/hello")
    def hello(id: str, nonce: str):
        proof = pairing.proof(id, nonce[:128])
        if proof is None:
            raise HTTPException(404, "This phone is not paired here.")
        return {"proof": proof}

    @app.post("/api/pair/code")
    def pair_code(request: Request):
        only_here(request)
        return pairing.new_code()

    @app.get("/api/paired")
    def paired(request: Request):
        return {"here": on_this_computer(request), "lan": s.bind not in ("127.0.0.1", "localhost", "::1"),
                "devices": pairing.devices()}

    @app.delete("/api/paired/{device_id}")
    def unpair(device_id: str, request: Request):
        only_here(request)
        pairing.remove(device_id)
        return {"ok": True}

    @app.get("/api/alerts")
    async def alerts(request: Request, after: int, wait: int = 0):
        """Alerts newer than `after`. With `wait`, hold the request open until one arrives (the app uses this)."""
        end = time.time() + max(0, min(wait, 60))
        while True:
            last = store.max_event_id()
            # A restored or new database can be behind the phone; start again from its end.
            rows = [e for e in store.events_after(after) if wanted(e)] if after <= last else []
            if rows or after > last or time.time() >= end or await request.is_disconnected():
                return {"alerts": rows[-50:], "last_id": last, "now": time.time()}
            await asyncio.sleep(2)

    def since(minutes: float) -> float:
        return time.time() - max(1.0, minutes) * 60

    @app.get("/")
    def index():
        # Version the script and style links, so a browser never runs an old page after an update.
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for f in ("app.js", "app.css"):
            html = html.replace(f"/static/{f}", f"/static/{f}?v={(STATIC / f).stat().st_mtime_ns}")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    def new_devices() -> list[dict]:
        new = store.new_devices()
        return [{"mac": r["mac"], "name": r["custom_name"] or r["name"], "online": bool(r["online"]), "ts": new[r["mac"]]}
                for r in (store.clients() if new else []) if r["mac"] in new]

    @app.get("/api/status")
    def status():
        return {
            "status": col.status,
            "router": s.router_url,
            "poll_seconds": s.poll_seconds,
            "live": col.live,
            "paused_until": col.paused_until or None,
            "snapshot_ts": col.last_ts,
            "snapshot": col.last,
            "ping": col.ping_status(),
            "ping_ts": col.ping_last_ts,
            "dns_ms": col.dns_ms,
            "device_types": DEVICE_TYPES,
            "new_devices": new_devices(),
            "makers": makers.status(),
            "backup": backup.status(),
            "listening": listener.active,
            "scan": {**scanner.batch, "step": scanner.step} if scanner.batch else None,
            "switch": load_switch(s.db_path.parent / "switch.json"),
            "dhcp": dhcp_status(),
        }

    def dhcp_status() -> dict | None:
        if not col.dhcp:
            return None
        snap = col.last or {}
        ips = [c.get("ip") for c in snap.get("clients", []) if c.get("online", True)] + [n.get("ip") for n in snap.get("nodes", [])]
        return {**col.dhcp, "in_use": dhcp_in_use(col.dhcp, ips)}

    @app.get("/api/series")
    def series(table: str, field: str, minutes: float = 1440, mac: str | None = None, name: str | None = None,
               node: str | None = None, band: str | None = None, label: str | None = None, points: int = 300):
        try:
            return store.series(table, field, since(minutes), where={"mac": mac, "name": name, "node": node,
                                                                    "band": band, "label": label},
                                points=max(10, min(points, 2000)))
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/clients")
    def clients(minutes: float = 1440):
        rows = store.clients()
        traffic = store.client_traffic(since(minutes))
        live = {c["mac"]: c for c in (col.last or {}).get("clients", [])}
        facts, own, new = store.facts(), labels.all(), store.new_devices()
        devices: dict[str, list[dict]] = {}
        for r in rows:
            devices.setdefault(r["device"], []).append(r)
        profiles = {d: profile(links, facts, makers, own) for d, links in devices.items()}
        for r in rows:
            r["profile"], r["new"] = profiles[r["device"]], r["mac"] in new
            r.update(traffic.get(r["mac"], {"up_bytes": None, "down_bytes": None}))
            r["live"] = live.get(r["mac"])
            if r.get("custom_name"):
                r["name"] = r["custom_name"]
            if r.get("custom_type"):
                r["type"] = r["custom_type"]
        return rows

    @app.get("/api/clients/{mac}")
    def client(mac: str, minutes: float = 1440):
        mac = mac.upper()
        known = store.clients()
        row = next((r for r in known if r["mac"] == mac), None)
        if row is None:
            raise HTTPException(404, "unknown device")
        live = {c.get("mac"): c for c in (col.last or {}).get("clients", [])}
        links = [r for r in known if r["device"] == row["device"]]
        for r in links:
            r["live"] = live.get(r["mac"])
            r["history"] = store.client_history(r["mac"], since(minutes))
        links.sort(key=lambda r: (not r["online"], not r["wired"]))
        new = store.new_devices()
        named = next((r for r in links if r["custom_name"]), row)
        typed = next((r for r in links if r["custom_type"]), row)
        events = sorted((e for r in links for e in store.events(limit=200, subject=r["mac"])),
                        key=lambda e: -e["ts"])[:200]
        return {"profile": profile(links, store.facts(), makers, labels.all()), "new": any(r["mac"] in new for r in links),
                "scanning": scanner.running in {r["mac"] for r in links}, "scan_step": scanner.step,
                "device": row["device"], "name": links[0]["name"] or row["name"],
                "type": next((r["type"] for r in links if r["type"] not in (None, "unknown")), "unknown"),
                "custom_name": named["custom_name"], "custom_type": typed["custom_type"],
                "online": any(r["online"] for r in links), "snapshot_ts": col.last_ts, "links": links, "events": events}

    def entries(mac: str) -> list[str]:
        """Every MAC of the device that `mac` belongs to."""
        ids = {r["mac"]: r["device"] for r in store.clients()}
        if mac.upper() not in ids:
            raise HTTPException(404, "unknown device")
        return [m for m, d in ids.items() if d == ids[mac.upper()]]

    @app.post("/api/clients/{mac}/join")
    def join(mac: str, body: dict = Body(...)):
        macs = entries(mac) + entries(str(body.get("with", "")))
        store.set_links({m: min(macs) for m in macs})
        if col.last:
            col.mark_devices(col.last)
        return {"ok": True}

    @app.post("/api/clients/{mac}/separate")
    def separate(mac: str):
        store.set_links({m: m for m in entries(mac)})
        if col.last:
            col.mark_devices(col.last)
        return {"ok": True}

    @app.post("/api/clients/{mac}/accept")
    def accept(mac: str):
        store.accept_devices(entries(mac))
        return {"ok": True}

    @app.post("/api/clients/{mac}/labels")
    def set_labels(mac: str, body: dict = Body(...)):
        try:
            labels.set(entries(mac), body)
        except (OSError, ValueError) as exc:
            raise HTTPException(500, f"{labels.path.name} could not be saved: {exc}")
        return {"ok": True}

    @app.post("/api/clients/{mac}/scan")
    def scan(mac: str, body: dict = Body(...)):  # the JSON body stops other websites from starting a scan
        macs = entries(mac)
        online = [r["mac"] for r in store.clients() if r["mac"] in macs and r["online"]]
        try:
            scanner.start(online or [mac.upper()])
        except Refused as exc:
            raise HTTPException(409, str(exc))
        return {"ok": True}

    @app.post("/api/scan")
    def scan_all(body: dict = Body(...)):
        try:
            scanner.start_all()
        except Refused as exc:
            raise HTTPException(409, str(exc))
        return {"ok": True}

    @app.post("/api/scan/stop")
    def scan_stop():
        scanner.cancel()
        return {"ok": True}

    @app.post("/api/makers/update")
    def update_makers(request: Request, body: dict = Body(...)):
        only_here(request)
        try:
            return makers.update()
        except (OSError, ValueError) as exc:  # requests' errors are OSErrors
            raise HTTPException(502, f"The maker list could not be downloaded: {exc.__class__.__name__}")

    @app.post("/api/clients/{mac}")
    def set_client(mac: str, body: dict = Body(...)):
        type_ = body.get("type") or None
        if type_ and type_ not in DEVICE_TYPES:
            raise HTTPException(400, "unknown type")
        name = (body.get("name") or "").strip()[:64] or None
        for m in entries(mac):
            store.set_override(m, name, type_)
        if name:  # naming a device means it is recognised
            store.accept_devices(entries(mac))
        if col.last:
            col.apply_overrides(col.last)
        return {"ok": True}

    @app.get("/api/events")
    def events(minutes: float | None = None, severity: str | None = None, kind: str | None = None,
               subject: str | None = None, limit: int = 300):
        sev = [x for x in (severity or "").split(",") if x] or None
        return store.events(limit=min(limit, 5000), since=since(minutes) if minutes else None,
                            severity=sev, kind=kind, subject=subject)

    @app.get("/api/logs")
    def logs(minutes: float = 1440, device: str | None = None, source: str | None = None, level: str | None = None,
             q: str = "", limit: int = 300):
        start, now = since(minutes), time.time()
        names = lg.Names(store.clients(), (col.last or {}).get("nodes", []), set(store.new_devices()))
        entries = lg.merge(store.events_since(start), store.router_log(start), names)
        findings = lg.flag(entries, names)
        out = lg.view(entries, findings, start, now, device, source, level, q, max(1, min(limit, 5000)))
        return {**out, "router_read": col.log_read, "router_error": col.log_error}

    @app.get("/api/firmware")
    def firmware():
        snap = col.last or {}
        return {"current": [{k: n.get(k) for k in ("name", "model", "serial", "firmware", "upgrade_pending", "role",
                                                  "build_spec", "label_variant")}
                            for n in snap.get("nodes", [])],
                "summary": snap.get("firmware"),
                "history": store.firmware_history(),
                "events": store.events(limit=100, kind=None, severity=None)}

    @app.get("/api/ping/summary")
    def ping_summary(minutes: float = 1440):
        return store.ping_summary(since(minutes))

    @app.get("/api/polls")
    def polls(limit: int = 50):
        return store.polls(min(limit, 500))

    @app.get("/api/raw")
    def raw():
        ts, body = store.latest_raw()
        if body is None:
            raise HTTPException(404, "no router snapshot yet")
        return {"ts": ts, "objects": body}

    @app.post("/api/pause")
    def pause(minutes: int = 30):
        col.pause(max(1, min(minutes, 24 * 60)))
        return {"paused_until": col.paused_until}

    @app.post("/api/resume")
    def resume():
        col.resume()
        return {"ok": True}

    @app.post("/api/router/band-steering")
    def band_steering(request: Request, body: dict = Body(...)):
        only_here(request)
        if not isinstance(body.get("on"), bool):
            raise HTTPException(400, "send on: true or false")
        try:
            col.set_band_steering(body["on"])
        except NotChanged as exc:
            raise HTTPException(409, str(exc))
        return {"band_steering": body["on"]}

    @app.post("/api/router/one-name")
    def one_name(request: Request, body: dict = Body(...)):
        only_here(request)
        try:
            col.use_one_name()
        except NotChanged as exc:
            raise HTTPException(409, str(exc))
        return {"ok": True}

    @app.post("/api/poll")
    def poll_now():
        col.poll_now()
        return {"ok": True}

    @app.get("/api/stream")
    def stream(request: Request):
        """Server-sent events while a page is in live mode: pings every second, router data every 10 s."""
        async def gen():
            last_snap = None
            end = time.time() + 3600  # a page reconnects after an hour
            while time.time() < end and not await request.is_disconnected():
                col.touch_live(15)
                msg = {"ts": time.time(), "ping_ts": col.ping_last_ts, "ping": col.ping_status(),
                       "status": col.status, "snapshot_ts": col.last_ts, "dns_ms": col.dns_ms}
                if col.last_ts != last_snap:
                    last_snap = col.last_ts
                    msg["snapshot"] = col.last
                yield f"data: {json.dumps(msg)}\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
