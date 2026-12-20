"""SQLite history: one file, no server, easy to copy to a mini PC later."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .links import device_ids

SCHEMA = """
CREATE TABLE IF NOT EXISTS polls (
  ts REAL PRIMARY KEY, ok INTEGER, status TEXT, error TEXT, duration_s REAL
);
CREATE TABLE IF NOT EXISTS node_samples (
  ts REAL, mac TEXT, name TEXT, ip TEXT, role TEXT, online INTEGER, firmware TEXT,
  backhaul TEXT, rate_mbps INTEGER, signal_dbm REAL, uptime_s INTEGER,
  clients INTEGER, clients_wifi INTEGER, clients_wired INTEGER
);
CREATE INDEX IF NOT EXISTS node_samples_mac_ts ON node_samples(mac, ts);
CREATE TABLE IF NOT EXISTS ping_samples (
  ts REAL, ip TEXT, label TEXT, rtt_ms REAL, ok INTEGER
);
CREATE INDEX IF NOT EXISTS ping_samples_ip_ts ON ping_samples(ip, ts);
CREATE INDEX IF NOT EXISTS ping_samples_ts ON ping_samples(ts);
CREATE TABLE IF NOT EXISTS client_samples (
  ts REAL, mac TEXT, node TEXT, band TEXT, signal_dbm REAL, rate_mbps INTEGER,
  rx_bytes INTEGER, tx_bytes INTEGER, retrans INTEGER, down_kbps INTEGER, up_kbps INTEGER
);
CREATE INDEX IF NOT EXISTS client_samples_mac_ts ON client_samples(mac, ts);
CREATE INDEX IF NOT EXISTS client_samples_ts ON client_samples(ts);
CREATE TABLE IF NOT EXISTS radio_samples (
  ts REAL, node TEXT, band TEXT, channel INTEGER, width TEXT, util_pct INTEGER, noise INTEGER, clients INTEGER
);
CREATE INDEX IF NOT EXISTS radio_samples_ts ON radio_samples(ts);
CREATE TABLE IF NOT EXISTS clients (
  mac TEXT PRIMARY KEY, name TEXT, ip TEXT, type TEXT, node TEXT, band TEXT, wired INTEGER,
  first_seen REAL, last_seen REAL, online INTEGER
);
CREATE TABLE IF NOT EXISTS client_overrides (mac TEXT PRIMARY KEY, name TEXT, type TEXT);
CREATE TABLE IF NOT EXISTS client_links (mac TEXT PRIMARY KEY, device TEXT);
CREATE TABLE IF NOT EXISTS device_facts (mac TEXT, source TEXT, body TEXT, ts REAL, PRIMARY KEY (mac, source));
CREATE TABLE IF NOT EXISTS new_devices (mac TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, severity TEXT, kind TEXT, subject TEXT, message TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS router_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, clock INTEGER, severity INTEGER, module TEXT, message TEXT, mac TEXT,
  raw TEXT, n INTEGER, UNIQUE (ts, raw, n)
);
CREATE TABLE IF NOT EXISTS raw_snapshots (ts REAL PRIMARY KEY, body TEXT);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""

NODE_EXTRA_COLS = (("band", "TEXT"), ("utilization", "INTEGER"), ("cpu_pct", "INTEGER"), ("parent", "TEXT"),
                   ("mem_pct", "INTEGER"), ("up_kbps", "INTEGER"), ("down_kbps", "INTEGER"))

# Fields the series API may aggregate, per table (whitelist: they go into SQL).
SERIES_FIELDS = {
    "node_samples": {"rate_mbps", "signal_dbm", "clients", "clients_wifi", "clients_wired", "utilization",
                     "cpu_pct", "mem_pct", "up_kbps", "down_kbps", "online", "uptime_s"},
    "client_samples": {"signal_dbm", "rate_mbps", "down_kbps", "up_kbps", "retrans"},
    "radio_samples": {"util_pct", "noise", "clients", "channel"},
    "ping_samples": {"rtt_ms", "loss_pct"},
}
GROUP_COL = {"node_samples": "name", "client_samples": "mac", "radio_samples": "node || ' ' || band",
             "ping_samples": "label"}


class Store:
    def __init__(self, path: Path, raw_keep: int = 200):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(node_samples)")}
        for col, typ in NODE_EXTRA_COLS:
            if col not in cols:
                self.db.execute(f"ALTER TABLE node_samples ADD COLUMN {col} {typ}")
        # Version 1: traffic speeds were stored 8 times too high (the router's figure was already kbit/s).
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 1:
            for t in ("node_samples", "client_samples"):
                self.db.execute(f"UPDATE {t} SET up_kbps = up_kbps / 8, down_kbps = down_kbps / 8")
            self.db.execute("PRAGMA user_version = 1")
        self.db.commit()
        self.lock = threading.Lock()
        self.raw_keep = raw_keep

    def _exec(self, sql: str, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _many(self, sql: str, rows):
        with self.lock:
            self.db.executemany(sql, rows)
            self.db.commit()

    def _query(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # ---- writes -------------------------------------------------------------
    def add_poll(self, ts, ok, status, error, duration):
        self._exec("INSERT OR REPLACE INTO polls VALUES (?,?,?,?,?)", (ts, int(ok), status, error, duration))

    def add_snapshot(self, ts, snap):
        nodes = snap["nodes"]
        self._many(
            "INSERT INTO node_samples (ts, mac, name, ip, role, online, firmware, backhaul, rate_mbps, signal_dbm, "
            "uptime_s, clients, clients_wifi, clients_wired, band, utilization, cpu_pct, parent, mem_pct, "
            "up_kbps, down_kbps) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(ts, n["mac"] or n["key"], n["name"], n["ip"], n["role"],
              None if n["online"] is None else int(n["online"]), n["firmware"], n["backhaul"],
              n["backhaul_rate_mbps"], n["backhaul_signal_dbm"], n["uptime_s"],
              n["clients"], n["clients_wifi"], n["clients_wired"], n.get("backhaul_band"),
              n.get("backhaul_utilization"), n.get("cpu_pct"), n.get("parent_name"), n.get("mem_pct"),
              n.get("up_kbps"), n.get("down_kbps")) for n in nodes])
        self._many(
            "INSERT INTO radio_samples VALUES (?,?,?,?,?,?,?,?)",
            [(ts, n["name"], r["band"], r["channel"], r["width"], r["util_pct"], r["noise"], r["clients"])
             for n in nodes for r in n.get("radios", [])])
        clients = snap.get("clients", [])
        self._many(
            "INSERT INTO client_samples VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(ts, c["mac"], c.get("node"), c.get("band") or ("wired" if c["wired"] else None), c.get("signal_dbm"),
              c.get("rate_mbps"), c.get("rx_bytes"), c.get("tx_bytes"), c.get("retrans"),
              c.get("down_kbps"), c.get("up_kbps")) for c in clients if c.get("mac")])
        # client registry: everything ever seen
        with self.lock:
            self.db.execute("UPDATE clients SET online=0")
            for c in clients:
                if not c.get("mac"):
                    continue
                self.db.execute(
                    "INSERT INTO clients (mac, name, ip, type, node, band, wired, first_seen, last_seen, online) "
                    "VALUES (?,?,?,?,?,?,?,?,?,1) ON CONFLICT(mac) DO UPDATE SET "
                    "name=COALESCE(excluded.name, clients.name), ip=COALESCE(excluded.ip, clients.ip), "
                    "type=CASE WHEN excluded.type='unknown' THEN clients.type ELSE excluded.type END, node=excluded.node, band=excluded.band, wired=excluded.wired, "
                    "last_seen=excluded.last_seen, online=1",
                    (c["mac"], c.get("name"), c.get("ip"), c.get("type"), c.get("node"), c.get("band"),
                     int(bool(c.get("wired"))), ts, ts))
            self.db.commit()

    def add_pings(self, ts, results: dict[str, tuple[str, float | None]]):
        self._many("INSERT INTO ping_samples VALUES (?,?,?,?,?)",
                   [(ts, ip, label, rtt, int(rtt is not None)) for ip, (label, rtt) in results.items()])

    def add_event(self, severity, kind, subject, message, ts=None):
        self._exec("INSERT INTO events (ts,severity,kind,subject,message) VALUES (?,?,?,?,?)",
                   (ts or time.time(), severity, kind, subject, message))

    def add_router_log(self, rows: list[dict]):
        """Lines already stored are left alone, so the whole log can be handed over each time."""
        self._many("INSERT OR IGNORE INTO router_log (ts, clock, severity, module, message, mac, raw, n) VALUES "
                   "(:ts, :clock, :severity, :module, :message, :mac, :raw, :n)", rows)

    def add_raw(self, ts, raw):
        self._exec("INSERT OR REPLACE INTO raw_snapshots VALUES (?,?)", (ts, json.dumps(raw)))
        self._exec("DELETE FROM raw_snapshots WHERE ts NOT IN "
                   "(SELECT ts FROM raw_snapshots ORDER BY ts DESC LIMIT ?)", (self.raw_keep,))

    def set_kv(self, k, v):
        self._exec("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))

    def get_kv(self, k, default=None):
        r = self._query("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r[0]["v"]) if r else default

    def set_override(self, mac, name, type_):
        if not name and not type_:
            self._exec("DELETE FROM client_overrides WHERE mac=?", (mac,))
        else:
            self._exec("INSERT OR REPLACE INTO client_overrides VALUES (?,?,?)", (mac, name or None, type_ or None))

    def set_links(self, links: dict[str, str]):
        self._many("INSERT OR REPLACE INTO client_links VALUES (?,?)", list(links.items()))

    def add_facts(self, mac: str, source: str, facts: dict, replace: bool = False):
        """Remember what a device said about itself. Repeats are written once an hour at most."""
        now = time.time()
        old = self._query("SELECT body, ts FROM device_facts WHERE mac=? AND source=?", (mac, source))
        before = json.loads(old[0]["body"]) if old else {}
        new = facts if replace else {**before, **facts}
        if not replace and before.get("services") and facts.get("services"):  # announced a few at a time
            new["services"] = sorted({*before["services"], *facts["services"]})[:30]
        if replace or new != before or now - old[0]["ts"] > 3600:
            self._exec("INSERT OR REPLACE INTO device_facts VALUES (?,?,?,?)", (mac, source, json.dumps(new), now))

    def add_new_device(self, mac: str, ts: float):
        self._exec("INSERT OR IGNORE INTO new_devices VALUES (?,?)", (mac, ts))

    def accept_devices(self, macs: list[str]):
        self._many("DELETE FROM new_devices WHERE mac=?", [(m,) for m in macs])

    def load_labels(self, d: dict):
        """Put back what `dump_labels` saved: all of it or, if something in it is wrong, nothing."""
        names = [(m, v.get("name"), v.get("type")) for m, v in d["names"].items()]
        known = [(m, v.get("name"), v.get("type"), int(bool(v.get("wired")))) for m, v in d["known"].items()]
        joined = list(d["joined"].items())
        with self.lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO client_overrides VALUES (?,?,?)", names)
            self.db.executemany("INSERT OR REPLACE INTO client_links VALUES (?,?)", joined)
            self.db.executemany("INSERT OR IGNORE INTO clients (mac, name, type, wired, online) VALUES (?,?,?,?,0)", known)

    # ---- reads --------------------------------------------------------------
    def overrides(self) -> dict[str, dict]:
        return {r["mac"]: r for r in self._query("SELECT * FROM client_overrides")}

    def facts(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in self._query("SELECT * FROM device_facts"):
            out.setdefault(r["mac"], {})[r["source"]] = {**json.loads(r["body"]), "ts": r["ts"]}
        return out

    def dump_labels(self) -> dict:
        """What a person entered, plus the devices that are known, so that a new database can tell a stranger."""
        new = self.new_devices()
        return {"names": {m: {"name": o["name"], "type": o["type"]} for m, o in self.overrides().items()},
                "joined": {r["mac"]: r["device"] for r in self._query("SELECT * FROM client_links")},
                "known": {r["mac"]: {"name": r["name"], "type": r["type"], "wired": bool(r["wired"])}
                          for r in self._query("SELECT * FROM clients") if r["mac"] not in new}}

    def new_devices(self) -> dict[str, float]:
        return {r["mac"]: r["ts"] for r in self._query("SELECT * FROM new_devices")}

    def known_macs(self) -> set[str]:
        return {r["mac"] for r in self._query("SELECT mac FROM clients")}

    def latest_raw(self):
        r = self._query("SELECT ts, body FROM raw_snapshots ORDER BY ts DESC LIMIT 1")
        return (r[0]["ts"], json.loads(r[0]["body"])) if r else (None, None)

    def clients(self):
        rows = self._query("SELECT * FROM clients ORDER BY online DESC, last_seen DESC")
        ov = self.overrides()
        for r in rows:
            o = ov.get(r["mac"])
            r["custom_name"] = o["name"] if o else None
            r["custom_type"] = o["type"] if o else None
        ids = device_ids(rows, {r["mac"]: r["device"] for r in self._query("SELECT * FROM client_links")})
        for r in rows:
            r["device"] = ids[r["mac"]]
        return rows

    def series(self, table: str, field: str, since: float, until: float | None = None,
               where: dict | None = None, points: int = 300) -> dict[str, list]:
        """Average of `field` per time bucket, one series per group (node, client, radio or ping target)."""
        if table not in SERIES_FIELDS or field not in SERIES_FIELDS[table]:
            raise ValueError("unknown series")
        until = until or time.time()
        bucket = max(1.0, (until - since) / points)
        expr = "100.0 * (1 - AVG(ok))" if field == "loss_pct" else f"AVG({field})"
        sql = (f"SELECT {GROUP_COL[table]} AS g, CAST(ts / ? AS INTEGER) * ? + ? / 2 AS t, {expr} AS v "
               f"FROM {table} WHERE ts >= ? AND ts <= ?")
        args: list = [bucket, bucket, bucket, since, until]
        allowed = {"mac", "name", "node", "band", "ip", "label"}
        for k, v in (where or {}).items():
            if k in allowed and v is not None:
                sql += f" AND {k} = ?"
                args.append(v)
        sql += " GROUP BY g, t ORDER BY g, t"
        out: dict[str, list] = {}
        for r in self._query(sql, args):
            out.setdefault(r["g"] or "?", []).append([r["t"], None if r["v"] is None else round(r["v"], 2)])
        return out

    def client_traffic(self, since: float):
        """Bytes moved per client in the window (difference of the router's counters)."""
        rows = self._query(
            "SELECT mac, MIN(rx_bytes) a, MAX(rx_bytes) b, MIN(tx_bytes) c, MAX(tx_bytes) d "
            "FROM client_samples WHERE ts >= ? AND rx_bytes IS NOT NULL GROUP BY mac", (since,))
        return {r["mac"]: {"up_bytes": (r["b"] or 0) - (r["a"] or 0), "down_bytes": (r["d"] or 0) - (r["c"] or 0)}
                for r in rows}

    def client_history(self, mac, since):
        return self._query("SELECT * FROM client_samples WHERE mac=? AND ts>=? ORDER BY ts", (mac, since))

    def node_history(self, key, since):
        return self._query("SELECT * FROM node_samples WHERE mac=? AND ts>=? ORDER BY ts", (key, since))

    def firmware_history(self):
        return self._query(
            "SELECT name, firmware, MIN(ts) first_seen, MAX(ts) last_seen FROM node_samples "
            "WHERE firmware IS NOT NULL GROUP BY name, firmware ORDER BY name, first_seen")

    def events(self, limit=200, since=None, severity=None, kind=None, subject=None):
        sql, args = "SELECT * FROM events WHERE 1=1", []
        if since:
            sql += " AND ts >= ?"; args.append(since)
        if severity:
            sql += " AND severity IN (%s)" % ",".join("?" * len(severity)); args += list(severity)
        if kind:
            sql += " AND kind = ?"; args.append(kind)
        if subject:
            sql += " AND subject = ?"; args.append(subject)
        sql += " ORDER BY ts DESC LIMIT ?"; args.append(limit)
        return self._query(sql, args)

    def router_log(self, since: float):
        return self._query("SELECT * FROM router_log WHERE ts >= ? ORDER BY ts, id", (since,))

    def events_since(self, since: float):
        return self._query("SELECT * FROM events WHERE ts >= ? ORDER BY ts, id", (since,))

    def max_event_id(self) -> int:
        return self._query("SELECT COALESCE(MAX(id), 0) m FROM events")[0]["m"]

    def events_after(self, event_id: int):
        return self._query("SELECT * FROM events WHERE id > ? ORDER BY id", (event_id,))

    def polls(self, limit=50):
        return self._query("SELECT * FROM polls ORDER BY ts DESC LIMIT ?", (limit,))

    def ping_summary(self, since):
        return self._query(
            "SELECT label, ip, COUNT(*) n, 100.0*(1-AVG(ok)) loss_pct, AVG(rtt_ms) avg_ms, MAX(rtt_ms) max_ms, "
            "MIN(rtt_ms) min_ms FROM ping_samples WHERE ts >= ? GROUP BY ip ORDER BY label", (since,))

    def prune(self, keep_days=90, keep_live_days=2):
        cutoff = time.time() - keep_days * 86400
        for t in ("node_samples", "ping_samples", "polls", "client_samples", "radio_samples", "events", "router_log"):
            self._exec(f"DELETE FROM {t} WHERE ts < ?", (cutoff,))
