"""Turn raw router objects into a normalised picture of the mesh.

The HB710 exposes the EasyMesh "Data Elements" model (TR-181
Device.WiFi.DataElements) flattened into DEV2_* objects. Field names vary a little
between firmware builds, so every lookup tries several candidate names and the
raw rows are kept as well (see the Raw data tab) so new fields can be mapped later.
"""
from __future__ import annotations

from typing import Any, Iterable

from .devices import classify, is_random_mac

# The objects each poll reads, and how (gl = list, go = single object).
OBJECTS: dict[str, str] = {
    "DEV2_DEV_INFO": "go",                 # model, firmware, uptime of the main unit
    "DEV2_WIFI_APDEV": "gl",               # one row per mesh node (EasyMesh device)
    "DEV2_WIFI_DE_BACKHAUL_STA": "gl",     # wireless backhaul links
    "DEV2_WIFI_APDEV_ETHERNET": "gl",      # wired backhaul / Ethernet ports per node
    "DEV2_WIFI_APDEV_ASSOCDEV": "gl",      # Wi-Fi clients per node / radio
    "DEV2_WIFI_APDEV_ETHASSOCDEV": "gl",   # wired clients per node
    "DEV2_X_TP_AGENTINFO": "gl",           # TP-Link extras per agent
    "DEV2_HOST_ENTRY": "gl",               # DHCP / host table
    "RE_FW_UPGRADE_INFO": "gl",            # satellite firmware / available updates
    "FW_UPGRADE_INFO": "go",               # main unit firmware / available update
    "FW_AUTO_UPGRADE": "go",               # auto-upgrade setting (read only)
    "DEV2_SYSLOG_CFG": "go",
    "DEV2_WIFI_APDEV_RADIO": "gl",         # per node radio: band, channel, width
    "DEV2_WIFI_DE_RADIO": "gl",            # per node radio: channel utilisation, noise
    "DEV2_WIFI_DE_BSS": "gl",              # SSIDs per radio
    "DEV2_WIFI_DE_STA": "gl",              # connected Wi-Fi stations: bytes, retries, speeds
    "DEV2_WIFI_BANDSTEERING": "go",        # Band Steering on or off, as the web admin's Wireless page reads it
    "DEV2_WIFI_APDEV_MEMSTATUS": "gl",     # memory per node
    "DEV2_ETH_INTF": "gl",                 # main unit's own Ethernet ports and speeds (its web admin reads this on every page)
}

# Every object this program may ever ask the router for. Each one has been read on a
# live HB710 without trouble. Some legacy objects (WIFI_RADIO_STATS) crash the router's
# web server, so nothing outside this list is ever requested.
SAFE_OBJECTS: frozenset[str] = frozenset(OBJECTS) | {
    "DEV2_WIFI_APDEV_AP", "DEV2_WIFI_APDEV_STATS", "DEV2_WIFI_APDEV_QOE", "DEV2_WIFI_APDEV_STEHISTORY",
    "DEV2_WIFI_DE_NEIGHBORBSS", "DEV2_WIFI_DE_ASSOC_DATA", "DEV2_WIFI_DE_DISASSOC_DATA",
    "DEV2_WIFI_DE_FAILCNNCT_DATA", "DEV2_WIFI_DE_CHANNEL_SCAN", "DEV2_WIFI_RADIO",
    # Read only after loading main/dhcp.htm, exactly as the web admin's DHCP page does (see HB710.read_dhcp).
    "DEV2_DHCPV4_SERVER_POOL", "DEV2_DHCPV4_POOL_STATICADDR",
}


def _norm(k: str) -> str:
    return k.lower().replace("_", "").replace("x_tp_", "").replace("xtp", "")


def pick(row: dict | None, *names: str, default: Any = None) -> Any:
    """First non-empty value among candidate keys (case / X_TP_ / underscore-insensitive)."""
    if not row:
        return default
    index = {_norm(k): v for k, v in row.items()}
    for name in names:
        v = index.get(_norm(name))
        if v not in (None, "", "N/A"):
            return v
    return default


def to_int(v: Any) -> int | None:
    try:
        if v in (None, ""):
            return None
        return int(float(v))
    except (TypeError, ValueError):
        return None


def mac(v: Any) -> str | None:
    if not v or not isinstance(v, str):
        return None
    m = v.strip().upper().replace("-", ":")
    return m if len(m) == 17 else None


def rows(raw: dict, oid: str) -> list[dict]:
    v = raw.get(oid)
    if isinstance(v, list):
        return [r for r in v if isinstance(r, dict)]
    return []


def stack_head(row: dict) -> str | None:
    s = row.get("stack")
    return s.split(",")[0] if isinstance(s, str) and s else None


def rcpi_to_dbm(v: Any) -> float | None:
    """EasyMesh reports signal as RCPI (0-220). dBm = RCPI/2 - 110."""
    n = to_int(v)
    if n is None:
        return None
    if n == 0:  # no reading yet, not a real -110 dBm
        return None
    if n < 0:  # already dBm
        return float(n)
    if n > 220:
        return None
    return n / 2 - 110


def _truthy(v: Any) -> bool | None:
    if v in (None, ""):
        return None
    return str(v).strip().lower() in ("1", "true", "online", "connected", "up", "yes")


def _core(raw: dict) -> dict:
    """Build {'nodes': [...], 'firmware': {...}, 'clients_total': n} from one poll's raw objects.

    Field names below were checked against HB710 firmware 0.2.0 Build 240827 and
    0.5.0 Build 260721 (Dec 2026). DEV2_WIFI_APDEV carries the per-node backhaul
    summary; clients are matched to nodes by the AP MAC each client row carries.
    """
    apdevs = rows(raw, "DEV2_WIFI_APDEV")
    assoc = rows(raw, "DEV2_WIFI_APDEV_ASSOCDEV")
    ethassoc = rows(raw, "DEV2_WIFI_APDEV_ETHASSOCDEV")
    re_fw = rows(raw, "RE_FW_UPGRADE_INFO")
    devinfo = (rows(raw, "DEV2_DEV_INFO") or [{}])[0]

    node_macs: set[str] = set()
    for d in apdevs:
        for k in ("MACAddress", "X_TP_MACAddress", "X_TP_AlMac", "X_TP_MldMACAddress"):
            if mac(d.get(k)):
                node_macs.add(mac(d.get(k)))
    # Each node also has radio / AL MACs that differ only in the first octet (8C -> 8E / 92 ...).
    node_tails = {m[3:] for m in node_macs}

    def is_node(m: str | None) -> bool:
        return bool(m) and (m in node_macs or m[3:] in node_tails)

    wifi_by_ap: dict[str, list[dict]] = {}
    for r in assoc:
        if str(r.get("active", "1")) != "1" or is_node(mac(r.get("MACAddress"))):
            continue
        ap = mac(pick(r, "X_TP_ApDeviceMac", "X_TP_ApDeviceMldMac", "X_TP_RadioMac"))
        wifi_by_ap.setdefault(ap or f"head:{stack_head(r)}", []).append(r)
    wired_by_ap: dict[str, list[dict]] = {}
    for r in ethassoc:
        # The firmware leaves "active" at 0 for wired clients; a port with a link speed is in use.
        live = str(r.get("active")) == "1" or (to_int(r.get("linkSpeed")) or 0) > 0
        if not live or is_node(mac(r.get("MACAddress"))):
            continue
        ap = mac(pick(r, "APDeviceMACAddress", "APDeviceID"))
        wired_by_ap.setdefault(ap or f"head:{stack_head(r)}", []).append(r)
    fw_by_mac = {mac(pick(r, "mac", "MACAddress")): r for r in re_fw}
    hosts = {mac(pick(r, "physAddress", "MACAddress")): r for r in rows(raw, "DEV2_HOST_ENTRY")}
    radio_band = {"1": "2.4GHz", "2": "5GHz", "3": "6GHz"}

    def client(r: dict, wired: bool) -> dict:
        m = mac(r.get("MACAddress"))
        host = hosts.get(m) or {}
        name = pick(r, "X_TP_HostName") or pick(host, "hostName")
        if name == "Unknown":
            name = pick(host, "hostName") or None
        ip = pick(r, "X_TP_IPAddress", "IPAddress") or pick(host, "IPAddress")
        if wired:
            rate, band, signal = to_int(r.get("linkSpeed")), None, None
        else:
            kbps = to_int(r.get("lastDataDownlinkRate"))
            rate = round(kbps / 1000) if kbps else None
            stack = (r.get("stack") or "").split(",")
            band = radio_band.get(stack[1]) if len(stack) > 1 else None
            signal = rcpi_to_dbm(r.get("signalStrength"))
        return {
            "mac": m, "name": name, "ip": ip, "wired": wired,
            "type": classify(name, m, pick(host, "vendorClassID")),
            "band": band, "standard": pick(r, "operatingStandard"), "vendor_class": pick(host, "vendorClassID"),
            "rate_mbps": rate, "signal_dbm": signal,
            "since": pick(r, "associationTime"),
        }

    # A device cabled to the main unit's side of the network (for example through a switch) is often missing from the
    # per-unit lists. The router then shows it only in its address table, with no speed.
    listed = {mac(r.get("MACAddress")) for group in (*wifi_by_ap.values(), *wired_by_ap.values()) for r in group}

    def only_in_address_table(m: str | None, h: dict) -> bool:
        return (bool(m) and m not in listed and not is_node(m) and not is_random_mac(m)
                and str(h.get("active")) == "1" and str(h.get("X_TP_LanConnType")) == "0"
                and str(h.get("interfaceType", "")).lower() == "ethernet"
                and "ethernet" in str(h.get("layer1Interface", "")).lower())

    unlisted = [{"MACAddress": m, "X_TP_HostName": h.get("hostName"), "X_TP_IPAddress": h.get("IPAddress")}
                for m, h in hosts.items() if only_in_address_table(m, h)]

    nodes = []
    for dev in apdevs:
        h = stack_head(dev) or str(len(nodes) + 1)
        m = mac(pick(dev, "MACAddress", "X_TP_MACAddress"))
        is_main = str(pick(dev, "X_TP_IsController", default="0")) == "1"
        link_type = str(pick(dev, "backhaulLinkType", default="") or "").lower()
        if is_main:
            backhaul = "uplink"
        elif "eth" in link_type:
            backhaul = "ethernet"
        elif "wi" in link_type:
            backhaul = "wifi"
        else:
            backhaul = None
        rate = to_int(pick(dev, "X_TP_LinkRate"))
        signal = rcpi_to_dbm(pick(dev, "backhaulSignalStrength")) if backhaul == "wifi" else None
        fw_row = fw_by_mac.get(m) or {}
        wifi = wifi_by_ap.get(m, []) + wifi_by_ap.get(f"head:{h}", [])
        wired = wired_by_ap.get(m, []) + wired_by_ap.get(f"head:{h}", []) + (unlisted if is_main else [])
        nodes.append({
            "key": h,
            "mac": m,
            "name": pick(dev, "X_TP_HostName", default=m or f"node {h}"),
            "ip": pick(dev, "X_TP_IPAddress"),
            "model": pick(dev, "X_TP_ModelName", "productClass"),
            "serial": pick(dev, "serialNumber", "X_TP_SerialNumber"),
            "firmware": pick(dev, "softwareVersion") or (pick(devinfo, "softwareVersion") if is_main else None),
            "role": "main" if is_main else "satellite",
            "online": _truthy(pick(dev, "X_TP_Active")),
            "internet": _truthy(pick(dev, "X_TP_InetStatus")),
            "backhaul": backhaul,
            "backhaul_band": pick(dev, "X_TP_Band") if backhaul == "wifi" else None,
            "backhaul_rate_mbps": rate if (rate and not is_main) else None,
            "backhaul_signal_dbm": signal,
            "backhaul_utilization": to_int(pick(dev, "backhaulLinkUtilization")) if backhaul == "wifi" else None,
            "parent_mac": None if is_main else mac(pick(dev, "backhaulMACAddress")),
            "parent_name": None,
            "uptime_s": to_int(pick(dev, "X_TP_UpTime")),
            "cpu_pct": to_int(pick(dev, "X_TP_CPUUsage")),
            "last_contact": pick(dev, "lastContactTime"),
            "upgrade_pending": _truthy(pick(dev, "X_TP_NeedStartUpgrade")) or _truthy(fw_row.get("needStartUpgrade")),
            "clients_wifi": len(wifi),
            "clients_wired": len(wired),
            "clients": len(wifi) + len(wired),
            "client_list": sorted([client(r, False) for r in wifi] + [client(r, True) for r in wired],
                                  key=lambda c: (c["wired"], c["type"], (c["name"] or "~").lower())),
        })
    names = {n["mac"]: n["name"] for n in nodes}
    for n in nodes:
        n["parent_name"] = names.get(n["parent_mac"])

    fw_main = (rows(raw, "FW_UPGRADE_INFO") or [{}])[0]
    auto = (rows(raw, "FW_AUTO_UPGRADE") or [{}])[0]
    versions = sorted({n["firmware"] for n in nodes if n["firmware"]})
    retry = None
    if auto.get("retryYear") and auto.get("retryMonth") and auto.get("retryDay"):
        retry = f"{auto['retryYear']}-{int(auto['retryMonth']):02d}-{int(auto['retryDay']):02d}"
    return {
        "nodes": nodes,
        "clients_total": sum(n["clients"] for n in nodes),
        "main": {
            "model": pick(devinfo, "X_TP_DeviceModel", "modelName"),
            "hardware": pick(devinfo, "hardwareVersion"),
            "firmware": pick(devinfo, "softwareVersion"),
            "uptime_s": to_int(pick(devinfo, "upTime")),
        },
        "firmware": {
            "versions": versions,
            "mismatch": len(versions) > 1,
            "auto_upgrade": _truthy(auto.get("enable")),
            "auto_upgrade_retries": to_int(auto.get("retryCount")),
            "auto_upgrade_retry_limit": to_int(auto.get("retryLimit")),
            "auto_upgrade_last_retry": retry,
            "new_version": pick(fw_main, "version") or None,
        },
    }



def _hexish(s: str) -> bool:
    return len(s) >= 24 and all(ch in "0123456789abcdef" for ch in s.lower())


def normalise(raw: dict) -> dict:
    """Core mesh picture plus radios, SSIDs, memory, traffic and per-client counters."""
    snap = _core(raw)
    nodes = snap["nodes"]
    # The router names the build variant (e.g. EU1) for the main unit only.
    spec = pick((rows(raw, "DEV2_DEV_INFO") or [{}])[0], "X_TP_BuildSpec")
    for n in nodes:
        n["build_spec"] = spec if n["role"] == "main" else None
    by_ip = {n["ip"]: n for n in nodes if n.get("ip")}
    by_key = {n["key"]: n for n in nodes}

    # Data Elements objects use their own device order; map it to nodes by IP.
    de_radios = rows(raw, "DEV2_WIFI_DE_RADIO")
    de_head_to_node: dict[str, dict] = {}
    for r in de_radios:
        n = by_ip.get(r.get("X_TP_IPAddress"))
        if n is not None:
            de_head_to_node[stack_head(r)] = n
    for n in nodes:
        n["radios"] = []
    for r in de_radios:
        n = de_head_to_node.get(stack_head(r))
        if n is None:
            continue
        util = to_int(r.get("utilization"))
        n["radios"].append({
            "band": r.get("X_TP_Band"),
            "channel": to_int(r.get("X_TP_Channel")),
            "width": r.get("X_TP_Bandwidth"),
            # TR-181 reports utilisation as 0-255.
            "util_pct": round(util * 100 / 255) if util is not None else None,
            "noise": to_int(r.get("noise")),
            "clients": to_int(r.get("X_TP_AssociatedDeviceNumberOfEntries")),
            "enabled": str(r.get("enabled", "1")) == "1",
        })
    for n in nodes:
        n["radios"].sort(key=lambda x: {"2.4GHz": 0, "5GHz": 1, "6GHz": 2}.get(x["band"] or "", 9))

    # SSIDs (hidden backhaul SSIDs are long hex strings; leave them out).
    radio_band = {"1": "2.4GHz", "2": "5GHz", "3": "6GHz"}
    ssids: dict[str, dict] = {}
    for b in rows(raw, "DEV2_WIFI_DE_BSS"):
        name = b.get("SSID") or ""
        if not name or _hexish(name) or str(b.get("enabled", "1")) != "1":
            continue
        st = (b.get("stack") or "").split(",")
        band = radio_band.get(st[1]) if len(st) > 1 else None
        s = ssids.setdefault(name, {"ssid": name, "bands": set(), "clients": 0, "nodes": set()})
        if band:
            s["bands"].add(band)
        s["clients"] += to_int(b.get("STANumberOfEntries")) or 0
        node = de_head_to_node.get(st[0])
        if node:
            s["nodes"].add(node["name"])
    snap["ssids"] = [{**s, "bands": sorted(s["bands"]), "nodes": sorted(s["nodes"])} for s in ssids.values()]

    # Memory per node (same order as DEV2_WIFI_APDEV).
    for m in rows(raw, "DEV2_WIFI_APDEV_MEMSTATUS"):
        n = by_key.get(stack_head(m))
        total, free = to_int(m.get("total")), to_int(m.get("free"))
        if n is not None and total:
            n["mem_pct"] = round(100 * (total - (free or 0)) / total)

    # Node throughput: the router reports kbit/s for each node (checked against byte counters); the main unit's figure is the WAN.
    apdev = {stack_head(d): d for d in rows(raw, "DEV2_WIFI_APDEV")}
    for n in nodes:
        d = apdev.get(n["key"], {})
        up, down = to_int(d.get("X_TP_UpSpeed")), to_int(d.get("X_TP_DownSpeed"))
        n["up_kbps"] = up
        n["down_kbps"] = down
    main = next((n for n in nodes if n["role"] == "main"), None)
    snap["wan"] = {"up_kbps": main.get("up_kbps") if main else None,
                   "down_kbps": main.get("down_kbps") if main else None,
                   "internet": main.get("internet") if main else None}

    # The main unit's own Ethernet ports. maxBitRate is the negotiated speed, -1 when nothing is connected.
    if main:
        main["ports"] = []
        for r in rows(raw, "DEV2_ETH_INTF"):
            if r.get("enable") == "1" and r.get("X_TP_IfNameAlias"):
                up, rate = r.get("status") == "Up", to_int(r.get("maxBitRate")) or 0
                wan = r.get("upstream") == "1"
                main["ports"].append({"name": "Internet port" if wan else r["X_TP_IfNameAlias"], "wan": wan, "up": up,
                                      "rate_mbps": rate if up and rate > 0 else None})

    # Per-client counters from the live station table.
    sta = {mac(r.get("MACAddress")): r for r in rows(raw, "DEV2_WIFI_DE_STA")}
    for n in nodes:
        for c in n.get("client_list", []):
            c["node"] = n["name"]
            c["node_mac"] = n["mac"]
            r = sta.get(c["mac"])
            if not r:
                continue
            c["tx_bytes"] = to_int(r.get("bytesSent"))      # router -> client
            c["rx_bytes"] = to_int(r.get("bytesReceived"))  # client -> router
            c["retrans"] = to_int(r.get("retransCount"))
            c["connected_s"] = to_int(r.get("lastConnectTime"))
            c["max_rate_mbps"] = round((to_int(r.get("X_TP_MaxLinkRate")) or 0) / 1000) or None
            c["up_rate_mbps"] = round((to_int(r.get("lastDataUplinkRate")) or 0) / 1000) or None
            c["standard"] = c.get("standard") or r.get("X_TP_OperatingStandard")
            down, up = to_int(r.get("X_TP_DownSpeed")), to_int(r.get("X_TP_UpSpeed"))
            c["down_kbps"] = down
            c["up_kbps"] = up
    snap["clients"] = [c for n in nodes for c in n.get("client_list", [])]
    snap["band_steering"] = {"1": True, "0": False}.get(str((rows(raw, "DEV2_WIFI_BANDSTEERING") or [{}])[0].get("enable")))
    return snap

def _ip_num(ip: str | None) -> int | None:
    parts = (ip or "").split(".")
    if len(parts) != 4 or not all(x.isdigit() and int(x) < 256 for x in parts):
        return None
    return int(parts[0]) << 24 | int(parts[1]) << 16 | int(parts[2]) << 8 | int(parts[3])


def dhcp_summary(pools: list[dict] | None, reserved: list[dict] | None) -> dict | None:
    """The main DHCP range, lease time and reservations, from the router's DHCP pool objects."""
    main = next((p for p in pools or [] if str(p.get("X_TP_MainPool")) == "1"), (pools or [None])[0])
    if not main:
        return None
    lo, hi = _ip_num(main.get("minAddress")), _ip_num(main.get("maxAddress"))
    return {
        "enabled": str(main.get("enable", "1")) == "1",
        "first": main.get("minAddress"),
        "last": main.get("maxAddress"),
        "size": hi - lo + 1 if lo is not None and hi is not None and hi >= lo else None,
        "lease_s": to_int(main.get("leaseTime")),
        "reserved": [{"mac": str(r.get("chaddr", "")).upper(), "ip": r.get("yiaddr"), "enabled": str(r.get("enable", "1")) == "1"}
                     for r in reserved or [] if r.get("chaddr")],
    }


def dhcp_in_use(summary: dict | None, ips) -> int | None:
    """How many of the given addresses fall inside the DHCP range."""
    if not summary:
        return None
    lo, hi = _ip_num(summary.get("first")), _ip_num(summary.get("last"))
    if lo is None or hi is None:
        return None
    return len({n for n in map(_ip_num, ips) if n is not None and lo <= n <= hi})
