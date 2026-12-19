"""Compare two polls and describe what changed: drops, rejoins, backhaul and firmware changes."""
from __future__ import annotations

# A backhaul rate below this (Mbps) on a wired link points at a cable or a 100M switch.
SLOW_ETHERNET_MBPS = 1000
WEAK_SIGNAL_DBM = -70.0


def settle(prev: dict | None, cur: dict) -> None:
    """Right after the main unit restarts it lists satellites with uptime 0 and a placeholder or old IP.

    Treat those values as unknown, and carry the last real uptime so a true restart is still noticed.
    """
    before = {n["mac"] or n["key"]: n for n in (prev or {}).get("nodes", [])}
    for n in cur["nodes"]:
        if n.get("role") != "main" and n.get("uptime_s") == 0:
            n["uptime_s"], n["ip"] = None, None
        if n.get("uptime_s") is None:
            p = before.get(n["mac"] or n["key"]) or {}
            n["last_uptime_s"] = p.get("uptime_s") if p.get("uptime_s") is not None else p.get("last_uptime_s")


def diff(prev: dict | None, cur: dict) -> list[tuple[str, str, str, str]]:
    """Return (severity, kind, subject, message) tuples."""
    out: list[tuple[str, str, str, str]] = []
    cur_nodes = {n["mac"] or n["key"]: n for n in cur["nodes"]}
    prev_nodes = {n["mac"] or n["key"]: n for n in (prev or {}).get("nodes", [])}

    for key, n in cur_nodes.items():
        name = n["name"] or key
        p = prev_nodes.get(key)
        q = p or {}
        sig, psig = n.get("backhaul_signal_dbm"), q.get("backhaul_signal_dbm")
        if sig is not None and sig < WEAK_SIGNAL_DBM and not (psig is not None and psig < WEAK_SIGNAL_DBM):
            out.append(("warning", "weak_backhaul", name, f"{name} wireless backhaul is weak ({sig:.0f} dBm)"))
        if p is None:
            if prev is not None:
                out.append(("info", "node_joined", name, f"{name} joined the mesh"))
            continue
        if p.get("online") is not False and n.get("online") is False:
            out.append(("warning", "node_unlisted", name, f"The router lists {name} as offline, but it answers ping")
                           if n.get("answers_ping") else ("critical", "node_offline", name, f"{name} went offline"))
        if p.get("online") is False and n.get("online") is not False:
            out.append(("warning", "node_online", name, f"{name} is back online"))
        pu, nu = p.get("uptime_s"), n.get("uptime_s")
        if pu is None:
            pu = p.get("last_uptime_s")
        if pu is not None and nu is not None and nu + 60 < pu:
            out.append(("warning", "node_restarted", name,
                        f"{name} restarted or rejoined (uptime went from {pu}s to {nu}s)"))
        if p.get("parent_mac") and n.get("parent_mac") and p["parent_mac"] != n["parent_mac"]:
            out.append(("warning", "parent_changed", name,
                        f"{name} now connects through {n.get('parent_name') or n['parent_mac']} "
                        f"(was {p.get('parent_name') or p['parent_mac']})"))
        if p.get("firmware") and n.get("firmware") and p["firmware"] != n["firmware"]:
            out.append(("info", "firmware_changed", name,
                        f"{name} firmware changed from {p['firmware']} to {n['firmware']}"))

    if prev is not None:
        for key, p in prev_nodes.items():
            if key not in cur_nodes:
                name = p["name"] or key
                out.append(("critical", "node_missing", name, f"{name} disappeared from the mesh"))

    fw, pfw = cur["firmware"], (prev or {}).get("firmware", {})
    if fw["mismatch"] and (prev is None or fw["versions"] != pfw.get("versions")):
        per = ", ".join(f"{n['name']}: {n['firmware']}" for n in cur["nodes"] if n["firmware"])
        out.append(("warning", "firmware_mismatch", "mesh", f"Nodes run different firmware ({per})"))
    for n in cur["nodes"]:
        p = prev_nodes.get(n["mac"] or n["key"]) or {}
        if n.get("upgrade_pending") and not p.get("upgrade_pending"):
            out.append(("info", "upgrade_pending", n["name"], f"{n['name']} reports a firmware upgrade waiting to start"))
    if prev is not None and not fw["mismatch"] and pfw.get("mismatch"):
        out.append(("info", "firmware_aligned", "mesh", "All nodes now run the same firmware"))
    if prev is not None and "clients" in prev:
        out += client_diff(prev.get("clients", []), cur.get("clients", []))
    return out


def _span(s: float) -> str:
    return f"{int(s)} s" if s < 120 else f"{int(s / 60)} min" if s < 7200 else f"{s / 3600:.1f} h"


ETHERNET_MBPS = {10, 100, 1000, 2500, 5000, 10000}


def track_wired(state: dict, cur: dict, ts: float, prev: dict | None = None) -> list[tuple[str, str, str, str]]:
    """Alert when a unit that had a cable falls back to Wi-Fi, or its wired speed drops.

    After a change to cable the router can go on showing the old Wi-Fi speed, so a wired speed counts only
    from the second poll on cable, and only if it is a speed Ethernet can have.

    `state` is kept between polls and restarts, one entry per unit, because the router can report no
    link type for a poll or two while a unit changes over. Comparing only two polls would miss that.
    """
    out: list[tuple[str, str, str, str]] = []
    was = {n["mac"] or n["key"]: n.get("backhaul") for n in (prev or {}).get("nodes", [])}
    for n in cur["nodes"]:
        key, name, rate = n["mac"] or n["key"], n["name"], n.get("backhaul_rate_mbps")
        if n.get("backhaul") == "ethernet" and rate not in ETHERNET_MBPS:
            rate = n["backhaul_rate_mbps"] = None
        if key in state and state[key]["best"] not in ETHERNET_MBPS:  # saved before this check existed
            del state[key]
        st = state.get(key)
        # Skip the main unit, units that are down (they have their own alert) and unsettled readings.
        if n.get("role") != "main" and n.get("online") is not False and n.get("uptime_s") is not None:
            if n.get("backhaul") == "ethernet" and was.get(key, "ethernet") != "ethernet":
                n["backhaul_rate_mbps"] = None
            elif n.get("backhaul") == "ethernet" and rate:
                if st is None:
                    st = state[key] = {"rate": rate, "best": rate, "lost_since": None}
                    out.append(("info", "wired_up", name, f"{name} is connected by cable at {rate} Mbps"))
                    if rate < SLOW_ETHERNET_MBPS:
                        out.append(("warning", "slow_ethernet", name, f"{name} wired backhaul negotiated only "
                                    f"{rate} Mbps (check cable, jack or switch)"))
                elif st["lost_since"]:
                    out.append(("info", "wired_restored", name, f"{name} is back on its cable at {rate} Mbps "
                                f"after {_span(ts - st['lost_since'])} on Wi-Fi"))
                if rate < st["rate"]:
                    out.append(("warning", "wired_speed_drop", name, f"{name} wired speed dropped from "
                                f"{st['rate']} to {rate} Mbps (check cable, socket or switch)"))
                elif rate > st["rate"]:
                    out.append(("info", "wired_speed_up", name,
                                f"{name} wired speed rose from {st['rate']} to {rate} Mbps"))
                st.update(rate=rate, best=max(rate, st["best"]), lost_since=None)
            elif n.get("backhaul") == "wifi" and st and not st["lost_since"]:
                st["lost_since"] = ts
                out.append(("critical", "wired_lost", name, f"{name} lost its cable link ({st['rate']} Mbps) and "
                            "fell back to Wi-Fi (check cable, socket or switch)"))
        if st:
            n["wired_lost_since"], n["wired_best_mbps"] = st["lost_since"], st["best"]
    return out


FLAP_WINDOW_S = 15 * 60
FLAP_CHANGES = 4
FLAP_KINDS = {"wired_lost", "wired_restored", "wired_speed_drop", "wired_speed_up", "node_offline", "node_online",
              "node_unlisted", "unreachable", "reachable", "parent_changed", "weak_backhaul"}
_LINK = {"ethernet": "cable", "wifi": "Wi-Fi", "offline": "offline", "silent": "not responding"}


def track_flaps(state: dict, cur: dict, ts: float, silent: set[str]) -> list[tuple[str, str, str, str]]:
    """One alert for a unit that keeps changing between cable, Wi-Fi and down, instead of one per change.

    `state` is kept between polls and restarts. `silent` holds the names of units that fail ping.
    """
    out = []
    for n in cur["nodes"]:
        if n.get("role") == "main":
            continue
        key, name = n["mac"] or n["key"], n["name"]
        now = "offline" if n.get("online") is False else "silent" if name in silent else n.get("backhaul")
        st = state.setdefault(key, {"last": None, "changes": [], "unstable": False})
        if now in _LINK:
            if st["last"] and st["last"] != now:
                st["changes"].append([ts, st["last"], now])
            st["last"] = now
        st["changes"] = [c for c in st["changes"] if ts - c[0] < FLAP_WINDOW_S]
        count = len(st["changes"])
        if not st["unstable"] and count >= FLAP_CHANGES:
            st["unstable"] = True
            seen = sorted({_LINK[x] for c in st["changes"] for x in c[1:]})
            out.append(("critical", "unstable", name, f"{name} is unstable: {count} changes in 15 min between "
                        f"{', '.join(seen)}. Check its cable and socket. Repeat alerts are muted until it settles"))
        elif st["unstable"] and not count:
            st["unstable"] = False
            if st["last"] in ("offline", "silent"):
                out.append(("critical", "node_offline", name, f"{name} is still {_LINK[st['last']]} after 15 min"))
            else:
                out.append(("info", "stable", name, f"{name} has been steady on {_LINK[st['last']]} for 15 min"))
        n["unstable_changes"] = count if st["unstable"] else 0
    return out


def _cname(c: dict) -> str:
    return c.get("name") or c.get("mac") or "?"


def client_diff(prev: list[dict], cur: list[dict]) -> list[tuple[str, str, str, str]]:
    """Device connects, disconnects and roams between nodes (severity "client")."""
    out = []
    p = {c["mac"]: c for c in prev if c.get("mac")}
    n = {c["mac"]: c for c in cur if c.get("mac")}
    for m, c in n.items():
        if m not in p:
            how = "wired" if c.get("wired") else (c.get("band") or "Wi-Fi")
            out.append(("client", "client_connected", m, f"{_cname(c)} connected to {c.get('node')} ({how})"))
        elif p[m].get("node") != c.get("node"):
            out.append(("client", "client_roamed", m,
                        f"{_cname(c)} moved from {p[m].get('node')} to {c.get('node')}"
                        + (f" ({c['band']})" if c.get("band") else "")))
        elif p[m].get("band") and c.get("band") and p[m]["band"] != c["band"]:
            out.append(("client", "client_band", m,
                        f"{_cname(c)} switched from {p[m]['band']} to {c['band']} on {c.get('node')}"))
    for m, c in p.items():
        if m not in n:
            out.append(("client", "client_disconnected", m, f"{_cname(c)} disconnected from {c.get('node')}"))
    return out
