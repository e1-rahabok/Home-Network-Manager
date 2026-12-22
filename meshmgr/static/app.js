"use strict";
// Home Network Manager front end: no external scripts, so it works with no Internet.

// ---------------------------------------------------------------- utilities
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const api = async (path, opts) => { const r = await fetch(path, opts); if (!r.ok) throw new Error(`${r.status} ${path}`); return r.json(); };
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
const fmtTime = ts => ts ? new Date(ts * 1000).toLocaleString() : "–";
const fmtClock = ts => new Date(ts * 1000).toLocaleTimeString();
const fmtDur = s => { if (s == null) return "–"; s = Math.round(s); const d = Math.floor(s/86400), h = Math.floor(s%86400/3600), m = Math.floor(s%3600/60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : m ? `${m}m` : `${s}s`; };
const ago = ts => ts ? fmtDur(Date.now()/1000 - ts) + " ago" : "–";
const fmtBytes = b => { if (b == null) return "–"; const u = ["B","KB","MB","GB","TB"]; let i = 0; while (b >= 1000 && i < 4) { b /= 1000; i++; } return `${b.toFixed(b < 10 && i ? 1 : 0)} ${u[i]}`; };
const fmtKbps = k => k == null ? "–" : k >= 1000 ? `${(k/1000).toFixed(k >= 10000 ? 0 : 1)} Mbps` : `${Math.round(k)} kbps`;
const fmtDbm = d => d == null ? "–" : `${Math.round(d)} dBm`;
const sigClass = d => d == null ? "unk" : d < -75 ? "bad" : d < -67 ? "meh" : "good";
const PALETTE = ["--accent","--s2","--s3","--warn","--ok","--s4","--crit","--s5"];
const colorFor = (() => { const m = {}; let i = 0; return name => m[name] ||= css(PALETTE[i++ % PALETTE.length]); })();

// ---------------------------------------------------------------- icons
const ICONS = {
  router: '<rect x="3" y="12" width="18" height="7" rx="2"/><path d="M7 12 5 5M17 12l2-7"/><circle cx="7.5" cy="15.5" r=".9" fill="currentColor"/><circle cx="11" cy="15.5" r=".9" fill="currentColor"/>',
  internet: '<path d="M7 18h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 9.2 4.5 4.5 0 0 0 7 18z"/>',
  phone: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18.5h2"/>',
  tablet: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M11 18.5h2"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1"/><path d="M2 19.5h20"/>',
  computer: '<rect x="3" y="4" width="18" height="12" rx="1"/><path d="M9 20.5h6M12 16v4.5"/>',
  camera: '<rect x="2.5" y="7" width="14" height="10" rx="2"/><circle cx="9.5" cy="12" r="3"/><path d="m16.5 10.5 5-2.5v8l-5-2.5"/>',
  printer: '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="1"/><rect x="7" y="14" width="10" height="7"/>',
  tv: '<rect x="2" y="4" width="20" height="13" rx="1"/><path d="M8 21h8"/>',
  speaker: '<rect x="6" y="2" width="12" height="20" rx="3"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="6.5" r="1"/>',
  console: '<rect x="2" y="7" width="20" height="10" rx="5"/><path d="M7 10v4M5 12h4"/><circle cx="16" cy="11" r=".9" fill="currentColor"/><circle cx="18" cy="13.5" r=".9" fill="currentColor"/>',
  watch: '<rect x="7" y="6" width="10" height="12" rx="2"/><path d="M9 6V2h6v4M9 18v4h6v-4"/>',
  iot: '<rect x="6" y="6" width="12" height="12" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  unknown: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.3a2.5 2.5 0 1 1 3.4 2.3c-.6.3-1 .8-1 1.5v.6M12 16.8v.4"/>',
  wifi: '<path d="M2 8.5a15 15 0 0 1 20 0M5 12a10.5 10.5 0 0 1 14 0M8.5 15.5a5.5 5.5 0 0 1 7 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/>',
  wired: '<rect x="6" y="3" width="12" height="11" rx="1"/><path d="M9 3v3M12 3v3M15 3v3M12 14v7"/>',
  overview: '<rect x="3" y="3" width="7" height="9"/><rect x="14" y="3" width="7" height="5"/><rect x="14" y="12" width="7" height="9"/><rect x="3" y="16" width="7" height="5"/>',
  map: '<circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M12 7.5v4M12 11.5 5 16.5M12 11.5l7 5"/>',
  clients: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>',
  radio: '<path d="M5 12a7 7 0 0 1 14 0M8 12a4 4 0 0 1 8 0"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><path d="M12 13.5V21"/>',
  traffic: '<path d="M7 20V8M3 12l4-4 4 4M17 4v12M13 12l4 4 4-4"/>',
  events: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 20a2 2 0 0 0 4 0"/>',
  logs: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 15.5h7M9 8.5h3"/>',
  firmware: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M12 8v6M9 11l3 3 3-3M8 17h8"/>',
  diag: '<path d="M3 12h4l2-6 4 12 2-6h6"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
};
const TYPE_LABEL = { phone:"Phone", tablet:"Tablet", laptop:"Laptop", computer:"Computer", camera:"Camera", printer:"Printer",
  tv:"TV / streamer", speaker:"Speaker", console:"Console", watch:"Watch", iot:"Smart home", unknown:"Unknown" };
const svgIcon = (name, cls = "ico", extra = "") => `<svg class="${cls}" ${extra} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.unknown}</svg>`;
const iconAt = (name, x, y, size = 20, cls = "ico") =>
  `<svg x="${x}" y="${y}" width="${size}" height="${size}" viewBox="0 0 24 24" class="${cls}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.unknown}</svg>`;

// ---------------------------------------------------------------- state & time range
const RANGES = [["live","Live",10],["15m","15 min",15],["1h","1 hour",60],["6h","6 hours",360],["24h","24 hours",1440],["7d","7 days",10080],["30d","30 days",43200]];
const S = { status: null, range: localStorage.getItem("range") || "24h", stream: null, page: null, renderBusy: false, lastRender: 0 };
const minutes = () => (RANGES.find(r => r[0] === S.range) || RANGES[4])[2];
const isLive = () => S.range === "live";

function renderRange() {
  $("#range").innerHTML = RANGES.map(([k, l]) => `<button data-r="${k}" class="${S.range === k ? "on" : ""}">${k === "live" ? '<span class="livedot"></span>' : ""}${l}</button>`).join("");
  $("#range").querySelectorAll("button").forEach(b => b.onclick = () => { S.range = b.dataset.r; localStorage.setItem("range", S.range); $("#page").dataset.key = ""; renderRange(); setupStream(); render(true); });
}

function setupStream() {
  if (isLive() && !S.stream) {
    S.stream = new EventSource("/api/stream");
    S.stream.onmessage = e => {
      const m = JSON.parse(e.data);
      if (!S.status) return;
      S.status.ping = m.ping; S.status.status = m.status; S.status.dns_ms = m.dns_ms; S.status.live = true;
      if (m.snapshot) { S.status.snapshot = m.snapshot; S.status.snapshot_ts = m.snapshot_ts; }
      renderStatus();
      if (Date.now() - S.lastRender > 2000) render(false);
    };
  } else if (!isLive() && S.stream) { S.stream.close(); S.stream = null; }
}

// ---------------------------------------------------------------- charts
const charts = {};
function chartCard(id, title, unit, extra = "") {
  return `<div class="card chart-card"><div class="head"><b>${esc(title)}</b><span class="muted">${esc(unit)}</span></div>${extra}<div id="${id}"><div class="muted" style="height:190px;display:grid;place-items:center">Loading…</div></div></div>`;
}

function drawChart(id, series, opts = {}) {
  const el = document.getElementById(id); if (!el) return;
  const W = Math.max(280, el.clientWidth || 640), H = 190, L = 46, R = 10, T = 8, B = 22;
  const now = Date.now() / 1000, t0 = now - minutes() * 60;
  const all = series.flatMap(s => s.points.map(p => p[1])).filter(v => v != null);
  if (!all.length) { el.innerHTML = `<div class="muted" style="height:190px;display:grid;place-items:center">No data in this time range</div>`; return; }
  let lo = opts.min ?? Math.min(...all), hi = opts.max ?? Math.max(...all);
  if (opts.zero && lo > 0) lo = 0;
  if (lo === hi) { lo -= 1; hi += 1; }
  if (opts.min == null || opts.max == null) { const pad = (hi - lo) * 0.08; if (opts.max == null) hi += pad; if (opts.min == null && !(opts.zero && lo === 0)) lo -= pad; }
  const x = t => L + (t - t0) / (now - t0) * (W - L - R);
  const y = v => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const fmtY = opts.fmt || (v => Math.abs(hi - lo) < 10 ? v.toFixed(1) : Math.round(v));
  let g = "";
  for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4; g += `<line class="gridl" x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L-5}" y="${y(v)+3}" text-anchor="end">${fmtY(v)}</text>`; }
  const span = now - t0;
  const nx = W < 480 ? 3 : 5;
  for (let i = 0; i <= nx; i++) { const t = t0 + span * i / nx; const d = new Date(t*1000);
    const lab = span > 2*86400 ? d.toLocaleDateString(undefined,{month:"short",day:"numeric"}) : span <= 3600 ? d.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit",second:"2-digit"}) : d.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit"});
    g += `<text x="${x(t)}" y="${H-5}" text-anchor="${i === 0 ? "start" : i === nx ? "end" : "middle"}">${lab}</text>`; }
  const step = Math.max(...series.map(s => s.points.length > 1 ? (s.points[s.points.length-1][0] - s.points[0][0]) / (s.points.length - 1) : 60));
  const gap = Math.max(step * 3, isLive() ? 5 : 150);
  const paths = series.map(s => {
    let d = "", prev = null;
    for (const [t, v] of s.points) { if (v == null) { prev = null; continue; }
      d += (prev == null || t - prev > gap ? "M" : "L") + x(t).toFixed(1) + "," + y(v).toFixed(1); prev = t; }
    return `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="1.7" stroke-linejoin="round"/>`;
  }).join("");
  const legend = series.length > 1 || opts.legend ? `<div class="legend">${series.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>` : "";
  el.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${g}${paths}<line class="xh" y1="${T}" y2="${H-B}" x1="-10" x2="-10"/><rect x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}" fill="transparent"/></svg>${legend}`;
  const svg = el.querySelector("svg"), xh = svg.querySelector(".xh"), tip = $("#tip");
  svg.onmousemove = ev => {
    const r = svg.getBoundingClientRect(); const px = (ev.clientX - r.left) / r.width * W;
    if (px < L || px > W - R) { tip.style.display = "none"; return; }
    const t = t0 + (px - L) / (W - L - R) * (now - t0);
    xh.setAttribute("x1", px); xh.setAttribute("x2", px);
    const rows = series.map(s => { let best = null, bd = Infinity; for (const p of s.points) { const dd = Math.abs(p[0] - t); if (dd < bd) { bd = dd; best = p; } }
      return best && bd < gap ? `<div><i style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${s.color};margin-right:5px"></i>${esc(s.name)}: <b>${best[1] == null ? "–" : (opts.tipFmt || fmtY)(best[1])}</b> ${esc(opts.unit || "")}</div>` : ""; }).join("");
    tip.innerHTML = `<div class="muted">${new Date(t*1000).toLocaleString()}</div>${rows}`; tip.style.display = "block";
    tip.style.left = Math.min(ev.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (ev.clientY + 14) + "px";
  };
  svg.onmouseleave = () => { tip.style.display = "none"; xh.setAttribute("x1", -10); xh.setAttribute("x2", -10); };
}

async function seriesChart(id, table, field, filters = {}, opts = {}) {
  const q = new URLSearchParams({ table, field, minutes: minutes(), points: isLive() ? 600 : 300, ...filters });
  try {
    const data = await api(`/api/series?${q}`);
    let series = Object.entries(data).map(([name, points]) => ({ name: (opts.names && opts.names[name]) || name, color: colorFor((opts.names && opts.names[name]) || name), points }));
    if (opts.filter) series = series.filter(opts.filter);
    if (opts.scale) series.forEach(s => s.points = s.points.map(([t, v]) => [t, v == null ? null : v * opts.scale]));
    drawChart(id, series, opts);
  } catch (e) { const el = document.getElementById(id); if (el) el.innerHTML = `<div class="bad">${esc(e.message)}</div>`; }
}

// ---------------------------------------------------------------- shared views
const snap = () => { const s = S.status?.snapshot || { nodes: [] };
  if (!s.clients) s.clients = (s.nodes || []).flatMap(n => (n.client_list || []).map(c => ({ node: n.name, ...c })));
  return s; };
const nodeByName = name => snap().nodes.find(n => n.name === name);
const nodeByMac = mac => snap().nodes.find(n => n.mac === mac);
const nodeLink = n => `<a href="#/node/${encodeURIComponent(n.mac || n.key)}">${esc(n.name)}</a>`;
const clientLink = c => `<a href="#/client/${encodeURIComponent(c.mac)}">${esc(c.name || c.mac)}</a>`;

function quality(sig, wired, rate) {
  if (wired) return !rate ? "mut" : rate < 500 ? "crit" : rate < 1000 ? "warn" : "ok";
  if (sig == null) return "mut";
  return sig < -75 ? "crit" : sig < -67 ? "warn" : "ok";
}

// One device can be connected by cable and Wi-Fi at once. Rows with the same `device` are its links.
function groupDevices(rows) {
  const by = new Map();
  for (const c of rows) { const k = c.device || c.mac; by.has(k) ? by.get(k).push(c) : by.set(k, [c]); }
  return [...by.values()].map(l => {
    l.sort((a, b) => (b.online !== 0) - (a.online !== 0) || (b.wired ? 1 : 0) - (a.wired ? 1 : 0));
    const first = k => l.map(c => c[k]).find(v => v != null) ?? null;
    const sum = k => l.some(c => c[k] != null) ? l.reduce((t, c) => t + (c[k] || 0), 0) : null;
    return { ...l[0], links: l, type: l.map(c => c.type).find(t => t && t !== "unknown") || l[0].type, signal_dbm: first("signal_dbm"), rate_mbps: first("rate_mbps"), connected_s: first("connected_s"),
      down_kbps: sum("down_kbps"), up_kbps: sum("up_kbps"), down_bytes: sum("down_bytes"), up_bytes: sum("up_bytes") };
  });
}
const perLink = f => c => (c.links || [c]).map(l => `<div>${f(l)}</div>`).join("");
const rateText = c => c.rate_mbps ? `${c.rate_mbps} Mbps` : "speed not reported";
// Map lines: solid = cable, dotted = Wi-Fi; colour and thickness = link speed. v0: speed not known.
const SPEEDS = [["v1", "up to 100 Mbps", 1.5], ["v2", "up to 500", 2.5], ["v3", "up to 1000", 4], ["v4", "above 1000", 6]];
const speedClass = mbps => !mbps ? "v0" : mbps <= 100 ? "v1" : mbps <= 500 ? "v2" : mbps <= 1000 ? "v3" : "v4";
function lineAttrs(cls, wired) {
  const w = SPEEDS.find(x => x[0] === cls)?.[2] ?? 1.5;
  return `class="link ${cls}" fill="none" stroke-width="${w}"` + (wired ? "" : ` stroke-linecap="round" stroke-dasharray="0.1 ${Math.max(4.5, w * 1.75)}"`);
}
const lineSample = (cls, wired) => `<svg class="ln" viewBox="0 0 34 10"><line x1="4" y1="5" x2="31" y2="5" ${lineAttrs(cls, wired)}/></svg>`;
const linkName = c => c.wired ? "Wired" : c.band || "Wi-Fi";
// What else this device is connected by, for a row that shows only some of its links.
function otherLinks(c, shown) {
  const rest = (snap().clients || []).filter(x => (x.device || x.mac) === (c.device || c.mac) && !shown.some(y => y.mac === x.mac));
  return rest.length ? ` · also ${rest.map(x => `${x.wired ? "wired" : x.band || "Wi-Fi"} via ${x.node}`).join(", ")}` : "";
}

// Green only when the router lists the unit AND it answers this server. `silent`: don't trust its reported link.
function nodePing(n) { const p = S.status?.ping || {}; return (n.ip && p[n.ip]) || Object.values(p).find(x => x.label === n.name); }
function health(n) {
  const p = nodePing(n), down = p?.down_s || 0;
  if (n.online === false) return n.answers_ping ? { cls: "warn", text: "answers ping, not in mesh list", silent: true } : { cls: "crit", text: "offline", silent: true };
  if (down >= 30) return { cls: "crit", text: "not responding", silent: true };
  if (!n.ip) return { cls: "warn", text: "no address yet", silent: true };
  if (n.unstable_changes) return { cls: "warn", text: "unstable" };
  if (down >= 10) return { cls: "warn", text: "missing pings" };
  return { cls: "ok", text: "online" };
}
function linkInfo(n) {
  const wired = n.backhaul === "ethernet", h = health(n), kind = wired ? "Ethernet" : n.backhaul_band || (n.backhaul ? "Wi-Fi" : "Link unknown");
  if (h.silent) return { wired, q: "v0", text: `${kind} · reported by router, ${h.text}` };
  return { wired, q: speedClass(n.backhaul_rate_mbps),
    text: `${kind} · ${n.backhaul_rate_mbps ? n.backhaul_rate_mbps + " Mbps" : "speed unknown"}${!wired && n.backhaul_signal_dbm != null ? " · " + fmtDbm(n.backhaul_signal_dbm) : ""}` };
}
const onlinePill = n => { const h = health(n); return `<span class="pill ${{ ok: "good", warn: "meh", crit: "bad" }[h.cls]}">${h.text}</span>`; };

function alertsList() {
  const out = [], s = S.status, sn = s?.snapshot;
  if (!s) return out;
  for (const n of sn?.nodes || []) {
    if (n.online === false) out.push(n.answers_ping ? ["warning", `The router lists ${nodeLink(n)} as offline, but it answers ping`] : ["critical", `${nodeLink(n)} is offline`]);
    if (n.unstable_changes) out.push(["critical", `${nodeLink(n)} is unstable: ${n.unstable_changes} changes between cable, Wi-Fi and down in 15 min (check its cable and socket)`]);
    if (n.internet === false && n.role === "main") out.push(["critical", "The main router reports no Internet connection"]);
    if (n.wired_lost_since) out.push(["critical", `${nodeLink(n)} lost its cable link and has been on Wi-Fi for ${fmtDur(Date.now() / 1000 - n.wired_lost_since)} (check cable, socket or switch)`]);
    else if (n.backhaul === "ethernet" && n.backhaul_rate_mbps && n.backhaul_rate_mbps < n.wired_best_mbps) out.push(["warning", `${nodeLink(n)} cable runs at ${n.backhaul_rate_mbps} Mbps; it has reached ${n.wired_best_mbps} Mbps before`]);
    if (n.backhaul === "ethernet" && n.backhaul_rate_mbps && n.backhaul_rate_mbps < 1000) out.push(["warning", `${nodeLink(n)} wired backhaul runs at only ${n.backhaul_rate_mbps} Mbps (cable, wall jack or a 100 Mbps switch in the path)`]);
    if (n.backhaul === "wifi" && n.backhaul_signal_dbm != null && n.backhaul_signal_dbm < -70) out.push(["warning", `${nodeLink(n)} wireless backhaul is weak (${fmtDbm(n.backhaul_signal_dbm)}); moving it closer to ${esc(n.parent_name || "its parent")} would help`]);
    for (const r of n.radios || []) if (r.util_pct >= 70) out.push(["warning", `${nodeLink(n)} ${esc(r.band)} channel ${r.channel} is ${r.util_pct}% busy`]);
    if (n.mem_pct >= 90) out.push(["warning", `${nodeLink(n)} memory is ${n.mem_pct}% used`]);
  }
  if (sn?.firmware?.mismatch) out.push(["warning", `Mismatched firmware: ${sn.nodes.filter(n => n.firmware).map(n => `${esc(n.name)} ${esc((n.firmware.match(/Build \d+/) || [n.firmware])[0])}`).join(", ")}. <a href="#/firmware">See firmware</a>`]);
  if (s.backup?.error) out.push(["warning", `The last backup of your device names failed: ${esc(s.backup.error)}`]);
  for (const d of s.new_devices || []) out.push(["warning", `New device: <a href="#/client/${encodeURIComponent(d.mac)}">${esc(d.name || d.mac)}</a> first seen ${ago(d.ts)}${d.online ? "" : ", not connected now"}. Open it to say you know it`]);
  for (const [ip, p] of Object.entries(s.ping || {})) if (p.down_s >= 30) out.push(["critical", `${esc(p.label)} (${esc(ip)}) has not answered ping for ${fmtDur(p.down_s)}`]);
  return out;
}

// The main unit's link to the Internet or to the switch. With two or more LAN ports in use,
// the router doesn't say which one the switch is on, so the speed stays unknown.
function mainPort(n, wan) {
  const ports = (n?.ports || []).filter(p => p.wan === wan), up = ports.filter(p => p.up), p = up[0];
  if (!ports.length) return { name: "LAN", q: "v0", text: "speed not reported" };
  if (!up.length) return { name: "LAN", q: "v0", text: "no cable link" };
  if (up.length > 1) return { name: "LAN", q: "v0", text: `speed unclear, ${up.length} LAN ports in use` };
  return { name: p.name, q: speedClass(p.rate_mbps), text: p.rate_mbps ? `${p.rate_mbps} Mbps` : "speed not reported" };
}

// The switch can't be read: a port's state is worked out from what the unit at the far end reports.
const portTo = (ports, n) => (ports || []).find(p => p.to && (p.to === n.name || p.to === n.mac));
function portState(p) {
  const n = p.to && (snap().nodes || []).find(x => x.name === p.to || x.mac === p.to);
  if (!n) return { q: "v0", text: p.note || (p.run === "unused" ? "unused" : "nothing known") };
  if (n.backhaul !== "ethernet") return { q: "v0", node: n, text: "no cable link reported" };
  const h = health(n);
  return h.silent ? { q: "v0", node: n, text: h.text } : { q: linkInfo(n).q, node: n, live: true, text: n.backhaul_rate_mbps ? n.backhaul_rate_mbps + " Mbps" : "connected, speed unknown" };
}

// Where a unit's cable goes: its wall box port `pp` and its switch port `sp`. Either can be unknown.
function cableRun(n) {
  const sw = S.status?.switch, box = sw?.panel?.ports || [];
  let sp = portTo(sw?.ports, n); const pp = portTo(box, n) || (sp && box.find(x => x.switch === sp.port));
  sp ||= pp && sw.ports.find(x => x.port === pp.switch);
  return sp || pp ? { sp, pp } : null;
}
const runText = ({ sp, pp }) => `${sp ? `${S.status.switch.name} port ${sp.port}` : "switch port not known"}${pp ? `, wall box port ${pp.port}` : sp ? ` (${sp.run})` : ""}`;
// A wall box port shows the unit on it, or else the switch port it is joined to.
function boxPortState(p) {
  const s = S.status.switch.ports.find(x => x.port === p.switch), st = portState(p.to ? p : s || {});
  return { ...st, text: `${s ? `to switch port ${s.port}` : p.note || "not connected to the switch"}${p.to || s ? `: ${p.to ? p.to + ", " : ""}${st.text}` : ""}` };
}
const cableOrder = n => { const c = cableRun(n); return (c?.pp || c?.sp)?.port ?? 99; };  // rooms in port order, so cables cross less
// A box of numbered ports: the switch, or the wall box. Each port: { port, run, q, text }.
function portBox(name, sub, title, ports, sx, y, half) {
  const xs = {}, w = 70, hh = 37;
  const svg = `<g><title>${esc(title)}</title><rect x="${sx - half}" y="${y - hh}" width="${half * 2}" height="${hh * 2}" rx="10" class="nodebox" stroke-dasharray="5 4"/>
    <text x="${sx - half + 12}" y="${y - hh + 17}" style="font-weight:600">${esc(name)}</text><text x="${sx + half - 12}" y="${y - hh + 17}" text-anchor="end" class="s">${esc(sub)}</text>` +
    ports.map((p, i) => { const x = xs[p.port] = sx + (i - (ports.length - 1) / 2) * w;
      return `<g><title>Port ${p.port} · ${esc(p.run)}\n${esc(p.text)}</title><rect x="${x - 31}" y="${y - 10}" width="62" height="41" rx="5" class="nodebox"/><circle cx="${x - 20}" cy="${y + 4}" r="4" class="${p.q}" fill="currentColor"/><text x="${x + 4}" y="${y + 8}" text-anchor="middle" style="font-weight:600">${p.port}</text><text x="${x}" y="${y + 23}" text-anchor="middle" class="s">${esc(p.run)}</text></g>`; }).join("") + "</g>" +
    ports.filter(p => p.note).map((p, i, a) => `<text x="${sx + half + 10}" y="${y + 4 + (i - (a.length - 1) / 2) * 15}" class="s">Port ${p.port}: ${esc(p.note)}</text>`).join("");
  return { svg, xs };
}

function renderTopology(el, opts = {}) {
  const sn = snap(), nodes = sn.nodes || [];
  if (!nodes.length) { el.innerHTML = '<div class="muted">No router data yet.</div>'; return; }
  const byMac = Object.fromEntries(nodes.map(n => [n.mac, n]));
  const kids = {}, roots = [];
  for (const n of nodes) { if (n.parent_mac && byMac[n.parent_mac] && n.role !== "main") (kids[n.parent_mac] ||= []).push(n); else roots.push(n); }
  roots.sort((a, b) => (a.role === "main" ? -1 : 1) - (b.role === "main" ? -1 : 1));
  const order = [], depth = {};
  const sw = S.status?.switch, swMain = sw && nodes.find(n => (n.name === sw.uplink.to || n.mac === sw.uplink.to) && n.role === "main");
  for (const k of Object.values(kids)) k.sort((a, b) => cableOrder(a) - cableOrder(b));
  const walk = (n, d) => { depth[n.mac] = d; order.push(n); for (const k of kids[n.mac] || []) walk(k, d + 1); };
  roots.forEach(r => walk(r, 0));
  const showClients = opts.clients !== false;
  if (el.clientWidth && el.clientWidth < 600) { renderTree(el, sn, order, depth, showClients, swMain ? sw : null); return; }
  if (swMain) for (const n of order) if (n.role !== "main") depth[n.mac] += sw.panel ? 2 : 1;  // the switch and the wall box get their own levels
  const CW = 260, LEVEL = 128, TOP = 96, ROW = 38;
  const maxD = Math.max(...Object.values(depth));
  const clientTop = TOP + maxD * LEVEL + 92;
  const maxClients = showClients ? Math.max(0, ...order.map(n => groupDevices(n.client_list || []).length)) : 0;
  const W = order.length * CW + 20 + (swMain ? 110 : 0), H = showClients ? clientTop + maxClients * ROW + 16 : TOP + maxD * LEVEL + 40;
  const pos = {}; order.forEach((n, i) => pos[n.mac] = { x: 20 + i * CW + CW / 2, y: TOP + depth[n.mac] * LEVEL });
  const ping = S.status?.ping || {};
  let links = "", boxes = "", clients = "", labels = "";
  for (const r of roots) {
    const p = pos[r.mac], q = r.internet === false ? "crit" : "ok", wan = mainPort(r, true);
    const inet = Object.values(ping).filter(x => x.internet && x.rtt_ms != null).map(x => x.rtt_ms);
    links += `<line x1="${p.x}" y1="40" x2="${p.x}" y2="${p.y - 24}" ${lineAttrs(wan.q, true)}/>` + (wan.q === "v0" ? "" : `<text x="${p.x + 10}" y="${p.y - 32}" class="lbl">${wan.text}</text>`);
    boxes += iconAt("internet", p.x - 16, 6, 32, `ico ${q}`) + `<text x="${p.x + 22}" y="22" class="s">Internet${r.internet === false ? " (down)" : ""}</text>` +
      `<text x="${p.x + 22}" y="35" class="s">↓ ${fmtKbps(sn.wan?.down_kbps)} ↑ ${fmtKbps(sn.wan?.up_kbps)}${inet.length ? " · " + Math.min(...inet).toFixed(0) + " ms" : ""}</text>`;
  }
  const SWH = 37;
  const exits = {};  // where each unit's cable leaves the last box towards its room
  if (swMain) {
    const a = pos[swMain.mac], cols = order.length > 1 ? (order.length - 1) / 2 : 0, sx = Math.max(a.x + 150, 20 + CW / 2 + (cols + 0.5) * CW), y = TOP + LEVEL;
    const up = mainPort(swMain, false), uq = up.q;
    const all = [...sw.ports.map(p => ({ ...p, ...portState(p) })), { ...sw.uplink, run: "main", q: uq, text: `to ${sw.uplink.to}, ${up.text}` }].sort((x, z) => x.port - z.port);
    const box = portBox(sw.name, "unmanaged, not monitored", `${sw.name}: unmanaged, so it cannot be read. Port states come from what the units report.`, all, sx, y, all.length * 35 + 8);
    const ux = box.xs[sw.uplink.port], my = (a.y + 24 + y - SWH) / 2;
    links += `<path d="M${a.x} ${a.y + 24} C${a.x} ${my} ${ux} ${my} ${ux} ${y - SWH}" ${lineAttrs(uq, true)}/><text x="${ux + 10}" y="${y - SWH - 8}" class="s">${up.name} to switch port ${sw.uplink.port}${sw.uplink.label ? ` (${esc(sw.uplink.label)} port)` : ""}${uq === "v0" ? `, ${up.text}` : `, <tspan class="lbl">${up.text}</tspan>`}</text>`;
    boxes += box.svg;
    let pb, py = y + LEVEL;
    if (sw.panel) {
      const pp = sw.panel.ports.map(p => ({ ...p, ...boxPortState(p) }));
      pb = portBox(sw.panel.name, "passive, not monitored", `${sw.panel.name}: passive, so it cannot be read.`, pp, sx, py, pp.length * 35 + 8);
      for (const p of pp.filter(p => p.switch && box.xs[p.switch] != null)) {
        const x1 = box.xs[p.switch], x2 = pb.xs[p.port], y1 = y + SWH, y2 = py - SWH, m = (y1 + y2) / 2;
        links += `<path d="M${x1} ${y1} C${x1} ${m} ${x2} ${m} ${x2} ${y2}" ${lineAttrs(p.q, true)}/>`;
      }
      boxes += pb.svg;
    }
    for (const n of order) {
      const c = cableRun(n); if (!c) continue;
      exits[n.mac] = c.pp ? { x: pb.xs[c.pp.port], y: py + SWH } : { x: box.xs[c.sp.port], y: y + SWH };
    }
    exits.below = (pb ? py : y) + SWH;
  }
  for (const n of order) {
    const par = byMac[n.parent_mac]; if (!par || n.role === "main") continue;
    const a = pos[par.mac], b = pos[n.mac], { wired, q, text: label } = linkInfo(n);
    const run = exits[n.mac], viaSwitch = run && wired && par === swMain, y2 = b.y - 24;
    const x1 = viaSwitch ? run.x : a.x, y1 = viaSwitch ? run.y : a.y + 24;
    const bend = swMain && par === swMain && !viaSwitch ? exits.below : y1, my = (bend + y2) / 2;  // Wi-Fi goes down past the switch first
    if (run && !viaSwitch) { const m = (run.y + y2) / 2; links += `<path d="M${run.x} ${run.y} C${run.x} ${m} ${b.x + 60} ${m} ${b.x + 60} ${y2}" ${lineAttrs("v0", true)}/>`; }
    links += `<path d="M${x1} ${y1} L${x1} ${bend} C${x1} ${my} ${b.x} ${my} ${b.x} ${y2}" ${lineAttrs(q, wired)}/>`;
    const left = x1 > b.x + 40;  // the line arrives from the right, so the label goes on the left
    labels += iconAt(wired ? "wired" : "wifi", left ? b.x - 22 : b.x + 8, y2 - 21, 14, `ico ${q}`) + `<text x="${left ? b.x - 28 : b.x + 26}" y="${y2 - 10}" ${left ? 'text-anchor="end"' : ""} class="lbl">${esc(label)}</text>` +
      (run && !viaSwitch ? `<text x="${left ? b.x - 28 : b.x + 26}" y="${y2 - 24}" ${left ? 'text-anchor="end"' : ""} class="s lbl">${(({ sp, pp }) => pp ? `wall box port ${pp.port}` : `switch port ${sp.port}`)(cableRun(n))}: no cable link</text>` : "");
  }
  order.forEach(n => {
    const p = pos[n.mac], st = health(n).cls, pg = nodePing(n);
    boxes += `<g class="cl" data-href="#/node/${encodeURIComponent(n.mac)}"><title>${esc(n.name)}\n${esc(n.ip || "")}  ${esc(n.mac || "")}\n${esc(n.firmware || "")}</title>
      <rect x="${p.x - 100}" y="${p.y - 24}" width="200" height="48" rx="10" class="nodebox"/>
      <circle cx="${p.x - 86}" cy="${p.y - 10}" r="4.5" class="${st}" fill="currentColor"/>
      ${iconAt("router", p.x - 80, p.y - 15, 28)}
      <text x="${p.x - 46}" y="${p.y - 3}" style="font-weight:600">${esc(n.name)}</text>
      <text x="${p.x - 46}" y="${p.y + 12}" class="s">${esc(n.ip || "")} · ${n.clients} clients${pg?.rtt_ms != null ? " · " + pg.rtt_ms.toFixed(0) + " ms" : ""}</text></g>`;
    if (!showClients) return;
    const list = groupDevices(n.client_list || []); if (!list.length) return;
    const tx = p.x - 96, lastY = clientTop + (list.length - 1) * ROW;
    clients += `<line x1="${tx}" y1="${p.y + 24}" x2="${tx}" y2="${lastY}" class="guide"/>`;
    list.forEach((c, j) => {
      const yy = clientTop + j * ROW, both = c.links.length > 1, other = otherLinks(c, c.links);
      const sub = (both ? c.links.map(l => `${linkName(l)} ${rateText(l)}`).join(" + ") : `${linkName(c)} · ${rateText(c)}${c.signal_dbm != null && !other ? " · " + fmtDbm(c.signal_dbm) : ""}`) + other;
      const lines = c.links.map((l, i) => { const y = yy + (both ? i * 7 - 3.5 : 0); return `<line x1="${tx + 3}" y1="${y}" x2="${tx + 22}" y2="${y}" ${lineAttrs(speedClass(l.rate_mbps), l.wired)}/>`; }).join("");
      const icons = c.links.map((l, i) => iconAt(l.wired ? "wired" : "wifi", tx + 52 + i * 14, yy - 13, 12, `ico ${speedClass(l.rate_mbps)}`)).join("");
      const nx = tx + 54 + c.links.length * 14;
      clients += `<g class="cl" data-href="#/client/${encodeURIComponent(c.mac)}"><title>${esc(c.name || "(no name)")}\n${TYPE_LABEL[c.type] || c.type} · ${esc(sub)}\n${c.links.map(l => `${linkName(l)}: ${esc(l.ip || "")} · ${esc(l.mac || "")}`).join("\n")}${c.standard ? "\n802.11" + esc(c.standard) : ""}${c.connected_s ? "\nconnected for " + fmtDur(c.connected_s) : ""}</title>
        ${lines}
        <rect x="${tx + 24}" y="${yy - 15}" width="${CW - 40}" height="30" fill="transparent"/>
        ${iconAt(c.type, tx + 26, yy - 11, 22)}
        ${icons}
        <text x="${nx}" y="${yy - 1}">${esc((c.name || c.mac || "?").slice(0, 24))}</text>
        <text x="${tx + 52}" y="${yy + 12}" class="s">${esc(sub)}</text></g>`;
    });
  });
  el.innerHTML = `<svg class="topo" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${links}${clients}${boxes}${labels}</svg>`;
  el.querySelectorAll("g.cl").forEach(g => g.onclick = () => location.hash = g.dataset.href);
}

// Phones: the same map as an indented list, so nothing is cut off at the side.
function renderTree(el, sn, order, depth, showClients, sw) {
  const root = order[0], wan = mainPort(root, true), lan = mainPort(root, false);
  el.innerHTML = `<div class="tree"><div class="tnet">${svgIcon("internet", `ico ${root.internet === false ? "crit" : "ok"}`)}<span>Internet${root.internet === false ? " (down)" : ""}</span><span class="muted">↓ ${fmtKbps(sn.wan?.down_kbps)} ↑ ${fmtKbps(sn.wan?.up_kbps)}</span></div><div class="tlink">${lineSample(wan.q, true)}${esc(wan.text)} to ${esc(root.name)}</div>` +
    order.map(n => {
      const { wired, q, text } = linkInfo(n), pg = nodePing(n);
      const up = n.role === "main" ? "" : `<div class="tlink">${lineSample(q, wired)}${svgIcon(wired ? "wired" : "wifi", `ico ${q}`)}${esc(text)} to ${esc(order.find(x => x.mac === n.parent_mac)?.name || "?")}</div>`;
      const kids = showClients ? groupDevices(n.client_list || []).map(c => `<a class="tcl" href="#/client/${encodeURIComponent(c.mac)}">${svgIcon(c.type)}<span>${esc(c.name || c.mac || "?")}${c.links.map(l => `<small>${lineSample(speedClass(l.rate_mbps), l.wired)}${esc(`${linkName(l)} · ${rateText(l)}${l.signal_dbm != null ? " · " + fmtDbm(l.signal_dbm) : ""}`)}</small>`).join("")}${otherLinks(c, c.links) ? `<small class="muted">${esc(otherLinks(c, c.links).slice(3))}</small>` : ""}</span></a>`).join("") : "";
      return `<div class="tnode" style="margin-left:${depth[n.mac] * 14}px">${up}<a class="tbox" href="#/node/${encodeURIComponent(n.mac)}">${svgIcon("router")}<span><b>${esc(n.name)}</b><small class="muted">${esc(n.ip || "")} · ${n.clients} clients${pg?.rtt_ms != null ? " · " + pg.rtt_ms.toFixed(0) + " ms" : ""}</small></span><i class="${health(n).cls}" title="${health(n).text}">●</i></a>${kids}</div>${sw && n.role === "main" ? `<div class="tnode" style="margin-left:14px"><div class="tbox tsw"><span><b>${esc(sw.name)}</b> <span class="muted">unmanaged, not monitored</span><small><i class="${lan.q}">●</i> Port ${sw.uplink.port} to ${esc(sw.uplink.to)} ${esc(lan.name)}: ${esc(lan.text)}</small>${sw.ports.map(p => { const st = portState(p); return `<small><i class="${st.q}">●</i> Port ${p.port}${p.to ? ` (${esc(p.run)}) ${esc(p.to)}` : ""}: ${esc(st.text)}</small>`; }).join("")}</span></div></div>${sw.panel ? `<div class="tnode" style="margin-left:14px"><div class="tbox tsw"><span><b>${esc(sw.panel.name)}</b> <span class="muted">passive, not monitored</span>${sw.panel.ports.map(p => { const st = boxPortState(p); return `<small><i class="${st.q}">●</i> Port ${p.port} (${esc(p.run)}): ${esc(st.text)}</small>`; }).join("")}</span></div></div>` : ""}` : ""}`;
    }).join("") + `</div>`;
}

function topoLegend() {
  const types = ["phone","tablet","laptop","computer","camera","printer","tv","speaker","iot","unknown"];
  return `<div class="topo-legend">` +
    `<span>${lineSample("v0", true)}Cable</span><span>${lineSample("v0", false)}Wi-Fi</span>` +
    SPEEDS.map(([c, t]) => `<span>${lineSample(c, true)}${t}</span>`).join("") + `<span>${lineSample("v0", true)}grey: speed not known, or no link</span>` +
    types.map(t => `<span>${svgIcon(t)}${TYPE_LABEL[t]}</span>`).join("") + `</div>`;
}

function bar(pct, cls) { return pct == null ? "–" : `<div class="row" style="gap:6px;flex-wrap:nowrap"><div class="bar ${cls || (pct >= 70 ? "bad" : pct >= 40 ? "meh" : "ok")}" style="flex:1"><div style="width:${Math.min(100, pct)}%"></div></div><span style="min-width:34px;text-align:right">${pct}%</span></div>`; }

function sortable(tableEl, rows, cols, onRow) {
  let key = tableEl.dataset.sort || cols.find(c => c.sort)?.key, dir = +(tableEl.dataset.dir || 1);
  const draw = () => {
    const sorted = [...rows].sort((a, b) => { const c = cols.find(c => c.key === key); const va = c?.val ? c.val(a) : a[key], vb = c?.val ? c.val(b) : b[key];
      if (va == null && vb == null) return 0; if (va == null) return 1; if (vb == null) return -1; return (va > vb ? 1 : va < vb ? -1 : 0) * dir; });
    tableEl.innerHTML = `<thead><tr>${cols.map(c => `<th class="${c.num ? "num " : ""}${c.key ? "sort" : ""}" data-k="${c.key || ""}">${esc(c.label)}${key === c.key ? (dir > 0 ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>` +
      `<tbody>${sorted.map((r, i) => `<tr class="${onRow ? "click" : ""}" data-i="${rows.indexOf(r)}">${cols.map(c => `<td class="${c.num ? "num" : ""}">${c.html(r)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${cols.length}" class="muted">Nothing to show.</td></tr>`}</tbody>`;
    tableEl.querySelectorAll("th.sort").forEach(th => th.onclick = () => { const k = th.dataset.k; dir = k === key ? -dir : 1; key = k; tableEl.dataset.sort = key; tableEl.dataset.dir = dir; draw(); });
    if (onRow) tableEl.querySelectorAll("tbody tr.click").forEach(tr => tr.onclick = ev => { if (ev.target.closest("a,button,input,select")) return; onRow(rows[+tr.dataset.i]); });
  };
  draw();
}

function eventRows(events) {
  return events.map(e => { const c = e.severity === "critical" ? "bad" : e.severity === "warning" ? "meh" : e.severity === "client" ? "muted" : "unk";
    return `<tr class="ev"><td style="white-space:nowrap">${fmtTime(e.ts)}</td><td class="${c}">${esc(e.severity)}</td><td class="muted">${esc(e.kind)}</td><td>${esc(e.message)}</td></tr>`; }).join("")
    || `<tr><td colspan="4" class="muted">No events in this time range.</td></tr>`;
}

// ---------------------------------------------------------------- pages
const PAGES = {
  overview: { title: "Overview", icon: "overview", render: pageOverview },
  map: { title: "Network map", icon: "map", render: pageMap },
  nodes: { title: "Mesh nodes", icon: "router", render: pageNodes },
  node: { title: "Node", hidden: true, render: pageNode },
  clients: { title: "Devices", icon: "clients", render: pageClients },
  client: { title: "Device", hidden: true, render: pageClient },
  wifi: { title: "Wi-Fi & radios", icon: "radio", render: pageWifi },
  traffic: { title: "Traffic", icon: "traffic", render: pageTraffic },
  events: { title: "Events", icon: "events", render: pageEvents },
  logs: { title: "Logs", icon: "logs", render: pageLogs },
  firmware: { title: "Firmware", icon: "firmware", render: pageFirmware },
  diagnostics: { title: "Diagnostics", icon: "diag", render: pageDiagnostics },
  settings: { title: "Settings", icon: "settings", render: pageSettings },
};

function renderNav() {
  const [page] = parseHash();
  const nAlerts = alertsList().filter(a => a[0] === "critical").length;
  $("#navlinks").innerHTML = Object.entries(PAGES).filter(([, p]) => !p.hidden).map(([k, p]) =>
    `<a href="#/${k}" class="${page === k || (page === "node" && k === "nodes") || (page === "client" && k === "clients") ? "on" : ""}" title="${p.title}">${svgIcon(p.icon, "")}<span class="lbl">${p.title}</span>${k === "overview" && nAlerts ? `<span class="badge">${nAlerts}</span>` : ""}</a>`).join("");
}

function renderStatus() {
  const s = S.status; if (!s) return;
  $("#status").innerHTML = `${s.live ? '<span class="livedot"></span><b>Live</b> · ' : ""}${esc(s.status)}${s.snapshot_ts ? ` · router data ${ago(s.snapshot_ts)}` : ""}`;
  $("#pauseBtn").textContent = s.paused_until && s.paused_until * 1000 > Date.now() ? "Resume" : "Pause 30 min";
  $("#navfoot").innerHTML = `Router ${esc(s.router)}<br>Polling every ${s.poll_seconds}s${isLive() ? " (10s live)" : ""}<br>LAN only`;
}

const parseHash = () => { const h = location.hash.replace(/^#\/?/, "").split("/"); return [h[0] || "overview", decodeURIComponent(h[1] || "")]; };

async function render(full) {
  if (S.renderBusy) { S.renderAgain ||= !!full; return; }  // such as a menu click while a page still loads
  S.renderBusy = true; S.lastRender = Date.now();
  try {
    if (full || !isLive()) S.status = await api("/api/status");
    renderStatus(); renderNav();
    const [page, arg] = parseHash();
    const p = PAGES[page] || PAGES.overview;
    if (full || S.page !== page + arg) { $("#title").textContent = p.title; S.page = page + arg; }
    await p.render(arg, full);
  } catch (e) { $("#status").innerHTML = `<span class="bad">Cannot reach the server: ${esc(e.message)}</span>`; }
  finally { S.renderBusy = false; if (S.renderAgain) { S.renderAgain = false; render(true); } }
}

// Keep scroll and focused inputs intact on refresh: only rebuild when needed.
function setPage(html, key) {
  const main = $("#page");
  if (main.dataset.key !== key) { main.innerHTML = html; main.dataset.key = key; return true; }
  return false;
}

async function pageOverview(_, full) {
  const sn = snap(), s = S.status;
  const nodes = sn.nodes || [], clients = sn.clients || [];
  const down = nodes.filter(n => health(n).cls === "crit"), online = nodes.length - down.length;
  const inet = Object.entries(s.ping || {}).filter(([, p]) => p.internet);
  const inetRtt = inet.map(([, p]) => p.rtt_ms).filter(v => v != null);
  const alerts = alertsList();
  setPage(`<div class="kpis" id="kpis"></div><h2>Alerts</h2><div class="alerts" id="alerts"></div>
    <h2>Network map <a href="#/map" style="font-weight:400;font-size:13px">open full map</a></h2><div class="topo-wrap" id="topo"></div>
    <h2>Trends</h2><div class="charts">${chartCard("c-wan", "Internet throughput (WAN)", "Mbps")}${chartCard("c-ping", "Latency from this server", "ms")}${chartCard("c-cl", "Connected devices per node", "devices")}${chartCard("c-bh", "Backhaul link rate", "Mbps")}</div>`, "overview");
  const k = (l, v, sub, cls = "") => `<div class="card kpi"><div class="l">${l}</div><div class="v ${cls}">${v}</div><div class="s">${sub || ""}</div></div>`;
  $("#kpis").innerHTML = [
    k("Mesh nodes online", `${online} / ${nodes.length}`, down.map(n => `${esc(n.name)} ${health(n).text}`).join(", ") || "all up", online < nodes.length ? "bad" : "good"),
    k("Connected devices", groupDevices(clients).length, `${clients.filter(c => !c.wired).length} Wi-Fi links · ${clients.filter(c => c.wired).length} wired links`),
    k("Internet now", `↓ ${fmtKbps(sn.wan?.down_kbps)}`, `↑ ${fmtKbps(sn.wan?.up_kbps)}`),
    k("Internet latency", inetRtt.length ? `${Math.min(...inetRtt).toFixed(0)} ms` : "–", inet.map(([, p]) => `${esc(p.label)} ${p.rtt_ms != null ? p.rtt_ms.toFixed(0) + " ms" : "no reply"}`).join(" · "), inetRtt.length ? "" : "bad"),
    k("DNS lookup", s.dns_ms != null ? `${s.dns_ms} ms` : "–", "resolver via the router"),
    k("Alerts", alerts.length, `${alerts.filter(a => a[0] === "critical").length} critical`, alerts.some(a => a[0] === "critical") ? "bad" : alerts.length ? "meh" : "good"),
  ].join("");
  $("#alerts").innerHTML = alerts.map(([sev, msg]) => `<div class="${sev}">${msg}</div>`).join("") || '<div class="info">No problems detected right now.</div>';
  renderTopology($("#topo"));
  const main = nodes.find(n => n.role === "main");
  await Promise.all([
    main ? (async () => { const q = p => new URLSearchParams({ table: "node_samples", field: p, minutes: minutes(), name: main.name, points: isLive() ? 600 : 300 });
      const [d, u] = await Promise.all([api(`/api/series?${q("down_kbps")}`), api(`/api/series?${q("up_kbps")}`)]);
      drawChart("c-wan", [{ name: "Download", color: css("--accent"), points: (d[main.name] || []).map(([t, v]) => [t, v == null ? null : v / 1000]) },
                          { name: "Upload", color: css("--s2"), points: (u[main.name] || []).map(([t, v]) => [t, v == null ? null : v / 1000]) }], { zero: true, unit: "Mbps" }); })() : null,
    seriesChart("c-ping", "ping_samples", "rtt_ms", {}, { zero: true, unit: "ms" }),
    seriesChart("c-cl", "node_samples", "clients", {}, { zero: true, unit: "devices" }),
    seriesChart("c-bh", "node_samples", "rate_mbps", {}, { zero: true, unit: "Mbps", filter: s => nodeByName(s.name)?.role !== "main" }),
  ]);
}

async function pageMap() {
  setPage(`<div class="note">Select a node or a device for its details. Lines: solid = cable, dotted = Wi-Fi; colour and thickness = link speed. Idle phones and cameras drop to a low speed to save power, so red on those is often normal.${S.status.switch ? ` The switch${S.status.switch.panel ? " and the wall box" : ""} cannot be read, so port states are worked out from what the units report.` : ""}</div><div class="topo-wrap">${topoLegend()}<div id="topo"></div></div>`, "map");
  renderTopology($("#topo"));
}

async function pageNodes() {
  const nodes = snap().nodes || [], ping = S.status.ping || {};
  setPage(`<div class="ucards" id="ncards"></div><h2>Backhaul history</h2><div class="charts">${chartCard("n-rate", "Backhaul link rate", "Mbps")}${chartCard("n-sig", "Backhaul signal", "dBm")}${chartCard("n-util", "Backhaul airtime used", "%")}${chartCard("n-cpu", "CPU", "%")}${chartCard("n-mem", "Memory used", "%")}${chartCard("n-ping", "Ping from this server", "ms")}</div>`, "nodes");
  $("#ncards").innerHTML = nodes.map(n => {
    const p = nodePing(n);
    const bh = n.role === "main" ? "Main router (Internet uplink)" : `${n.backhaul === "wifi" ? "Wi-Fi " + (n.backhaul_band || "") : n.backhaul === "ethernet" ? "Ethernet" : "unknown"}${n.parent_name ? " via " + esc(n.parent_name) : ""}`;
    const q = n.role === "main" ? "" : quality(n.backhaul_signal_dbm, n.backhaul === "ethernet", n.backhaul_rate_mbps);
    const h = health(n), devs = groupDevices(n.client_list || []), run = cableRun(n), runSt = run && portState(run.pp?.to ? run.pp : run.sp);
    const link = n.role === "main" ? "–" : h.silent ? `<span class="${h.cls === "crit" ? "bad" : "meh"}">${esc(linkInfo(n).text)}</span>`
      : `<span class="${{ crit: "bad", warn: "meh" }[q] || ""}">${n.backhaul_rate_mbps ? n.backhaul_rate_mbps + " Mbps" : "speed unknown"}${n.backhaul_signal_dbm != null ? " · " + fmtDbm(n.backhaul_signal_dbm) : ""}${n.backhaul_utilization != null ? " · " + n.backhaul_utilization + "% busy" : ""}</span>`;
    return `<div class="card ucard"><h3>${nodeLink(n)} ${onlinePill(n)}</h3>
      <div class="sub">${esc(n.ip || "no address")} · ${esc(n.mac || "")} · ${esc(n.model || "")}${n.serial ? " · serial " + esc(n.serial) : ""}</div>
      <div class="ucols"><div class="kv"><span>Backhaul</span><span>${bh}</span><span>Link</span><span>${link}</span>
      ${run ? `<span>Cable run</span><span>${esc(runText(run))}: ${esc(runSt.text)}</span>` : ""}
      <span>Traffic</span><span>↓ ${fmtKbps(n.down_kbps)} ↑ ${fmtKbps(n.up_kbps)}</span>
      <span>Ping</span><span>${p?.rtt_ms != null ? p.rtt_ms.toFixed(1) + " ms" : p?.down_s ? `<span class="bad">no reply ${fmtDur(p.down_s)}</span>` : "–"}</span>
      <span>Uptime</span><span>${fmtDur(n.uptime_s)}</span></div>
      <div class="kv"><span>CPU</span><span>${bar(n.cpu_pct)}</span><span>Memory</span><span>${bar(n.mem_pct, n.mem_pct >= 90 ? "bad" : n.mem_pct >= 80 ? "meh" : "ok")}</span>
      <span>Firmware</span><span class="${snap().firmware?.mismatch ? "meh" : ""}">${esc(n.firmware || "–")}${n.upgrade_pending ? " <b>(upgrade waiting)</b>" : ""}</span></div></div>
      <div class="ucols"><div><h4>Radios</h4>${(n.radios || []).length ? `<div class="uradio muted"><span>Band</span><span>Channel</span><span>Airtime</span><span>Devices</span></div>` + n.radios.map(x => `<div class="uradio"><span>${esc(x.band)}</span><span>${x.channel ?? "–"}${x.width ? ` <span class="muted">${esc(x.width)}</span>` : ""}</span><span>${bar(x.util_pct)}</span><span>${x.clients ?? "–"}</span></div>`).join("") : '<div class="muted">No radio data</div>'}</div>
      <div><h4>Devices (${devs.length})</h4>${devs.map(c => `<div class="udev">${svgIcon(c.type)}${clientLink(c)}<span class="muted">${c.links.map(l => `<span class="${{ crit: "bad", warn: "meh" }[quality(l.signal_dbm, l.wired, l.rate_mbps)] || ""}">${esc(`${linkName(l)} ${l.rate_mbps ? l.rate_mbps + " Mbps" : ""}${l.signal_dbm != null ? " " + fmtDbm(l.signal_dbm) : ""}`.trim())}</span>`).join(" + ")}</span></div>`).join("") || '<div class="muted">None connected</div>'}</div></div></div>`;
  }).join("");
  const sat = s => nodeByName(s.name)?.role !== "main";
  const nodeIps = Object.fromEntries(nodes.map(n => [n.name, n.ip]));
  await Promise.all([
    seriesChart("n-rate", "node_samples", "rate_mbps", {}, { zero: true, unit: "Mbps", filter: sat }),
    seriesChart("n-sig", "node_samples", "signal_dbm", {}, { unit: "dBm" }),
    seriesChart("n-util", "node_samples", "utilization", {}, { zero: true, unit: "%" }),
    seriesChart("n-cpu", "node_samples", "cpu_pct", {}, { zero: true, unit: "%" }),
    seriesChart("n-mem", "node_samples", "mem_pct", {}, { unit: "%" }),
    seriesChart("n-ping", "ping_samples", "rtt_ms", {}, { zero: true, unit: "ms", filter: s => Object.keys(nodeIps).includes(s.name) || s.name === "Main router" }),
  ]);
}

async function pageNode(key) {
  const n = (snap().nodes || []).find(x => x.mac === key || x.key === key);
  if (!n) { setPage(`<div class="muted">Unknown node.</div>`, "node-none"); return; }
  const fresh = setPage(`<div class="row"><a href="#/nodes">← All nodes</a></div><h2>${svgIcon("router")} ${esc(n.name)}</h2>
    <div class="grid"><div class="card" id="ninfo"></div><div class="card" id="nradios"></div></div>
    <h2>History</h2><div class="charts">${chartCard("d-rate", "Backhaul link rate", "Mbps")}${chartCard("d-sig", "Backhaul signal", "dBm")}${chartCard("d-tr", "Traffic through this node", "Mbps")}${chartCard("d-cl", "Connected devices", "devices")}${chartCard("d-cpu", "CPU and memory", "%")}${chartCard("d-radio", "Channel airtime used per band", "%")}${chartCard("d-ping", "Ping from this server", "ms")}</div>
    <h2>Connected devices</h2><table id="ncl"></table><h2>Events ${logLink(n.mac, "unit")}</h2><table><tbody id="nev"></tbody></table>`, "node" + key);
  const p = S.status.ping?.[n.ip];
  $("#ninfo").innerHTML = `<h3>Details ${onlinePill(n)}</h3><div class="kv" style="margin-top:8px">
    <span>Role</span><span>${n.role === "main" ? "Main router (EasyMesh controller)" : "Satellite (agent)"}</span>
    <span>IP / MAC</span><span>${esc(n.ip)} · ${esc(n.mac)}</span><span>Model / serial</span><span>${esc(n.model)} · ${esc(n.serial || "–")}</span>
    <span>Backhaul</span><span>${n.role === "main" ? "Internet uplink" : `${esc(n.backhaul || "?")} ${esc(n.backhaul_band || "")} via ${esc(n.parent_name || "?")}`}</span>
    <span>Link rate</span><span>${n.backhaul_rate_mbps ? n.backhaul_rate_mbps + " Mbps" : n.role === "main" ? "–" : "speed unknown"}</span><span>Signal</span><span class="${sigClass(n.backhaul_signal_dbm)}">${fmtDbm(n.backhaul_signal_dbm)}</span>
    <span>Internet</span><span>${n.internet === false ? '<span class="bad">no</span>' : "yes"}</span>
    <span>Traffic now</span><span>↓ ${fmtKbps(n.down_kbps)} ↑ ${fmtKbps(n.up_kbps)}</span>
    <span>CPU / memory</span><span>${n.cpu_pct ?? "–"}% / ${n.mem_pct ?? "–"}%</span>
    <span>Ping</span><span>${p?.rtt_ms != null ? p.rtt_ms.toFixed(1) + " ms" : "–"}</span>
    <span>Uptime</span><span>${fmtDur(n.uptime_s)}</span><span>Last contact</span><span>${esc(n.last_contact || "–")}</span>
    <span>Firmware</span><span>${esc(n.firmware)}${n.upgrade_pending ? " <b class='meh'>(upgrade waiting)</b>" : ""}</span></div>`;
  $("#nradios").innerHTML = `<h3>Radios</h3><table style="margin-top:8px"><thead><tr><th>Band</th><th class="num">Channel</th><th>Width</th><th>Airtime used</th><th class="num">Noise</th><th class="num">Devices</th></tr></thead><tbody>` +
    (n.radios || []).map(r => `<tr><td>${esc(r.band)}</td><td class="num">${r.channel ?? "–"}</td><td>${esc(r.width || "–")}</td><td style="min-width:120px">${bar(r.util_pct)}</td><td class="num">${r.noise ?? "–"}</td><td class="num">${r.clients ?? "–"}</td></tr>`).join("") + `</tbody></table>`;
  sortable($("#ncl"), groupDevices(n.client_list || []), clientCols(false), c => location.hash = `#/client/${encodeURIComponent(c.mac)}`);
  const ev = await api(`/api/events?subject=${encodeURIComponent(n.name)}&limit=100${isLive() ? "" : "&minutes=" + minutes()}`);
  $("#nev").innerHTML = eventRows(ev);
  const q = f => new URLSearchParams({ table: "node_samples", field: f, minutes: minutes(), name: n.name, points: isLive() ? 600 : 300 });
  const one = async f => (await api(`/api/series?${q(f)}`))[n.name] || [];
  const [d, u, cpu, mem] = await Promise.all([one("down_kbps"), one("up_kbps"), one("cpu_pct"), one("mem_pct")]);
  drawChart("d-tr", [{ name: "Download", color: css("--accent"), points: d.map(([t, v]) => [t, v == null ? null : v / 1000]) }, { name: "Upload", color: css("--s2"), points: u.map(([t, v]) => [t, v == null ? null : v / 1000]) }], { zero: true, unit: "Mbps" });
  drawChart("d-cpu", [{ name: "CPU", color: css("--accent"), points: cpu }, { name: "Memory", color: css("--s3"), points: mem }], { min: 0, max: 100, unit: "%" });
  await Promise.all([
    seriesChart("d-rate", "node_samples", "rate_mbps", { name: n.name }, { zero: true, unit: "Mbps" }),
    seriesChart("d-sig", "node_samples", "signal_dbm", { name: n.name }, { unit: "dBm" }),
    seriesChart("d-cl", "node_samples", "clients", { name: n.name }, { zero: true, unit: "devices" }),
    seriesChart("d-radio", "radio_samples", "util_pct", { node: n.name }, { min: 0, max: 100, unit: "%", legend: true }),
    n.ip ? seriesChart("d-ping", "ping_samples", "rtt_ms", { label: S.status.ping?.[n.ip]?.label || n.name }, { zero: true, unit: "ms" }) : null,
  ]);
}

// Short form of what is known: maker, model, system, then the person's own labels.
function profileLine(p) {
  if (!p) return "";
  return [p.chip_maker === p.maker ? null : p.maker, p.model?.value, p.os, p.labels.owner, p.labels.room, p.labels.purpose].filter(Boolean).join(" · ");
}
const SOURCE = { mDNS: "announced by the device", SSDP: "announced by the device", DHCP: "from its address request", router: "from the router", scan: "from your scan", self: "read from this computer", name: "from its name" };
function profileCard(p, c, type) {
  const src = f => f ? `${esc(f.value)} <span class="muted">(${SOURCE[f.source] || esc(f.source)})</span>` : "", dash = '<span class="muted">not known</span>';
  const maker = p.chip_maker && p.chip_maker === p.maker ? `<span class="muted">not known, but its network chip is by ${esc(p.chip_maker)}</span>` : p.maker ? esc(p.maker) : p.private_mac ? '<span class="muted">hidden: the device uses a private address</span>'
    : S.status.makers.entries ? '<span class="muted">not in the maker list</span>' : '<span class="muted">waiting for the maker list, see <a href="#/settings">Settings</a></span>';
  const s = p.scan || {}, first = Math.min(...c.links.map(l => l.first_seen).filter(Boolean)), L = p.labels;
  const rows = [["Type", esc(TYPE_LABEL[type] || type)], ["Maker", maker], ["Model", src(p.model) || dash],
    ["System", p.os ? `${esc(p.os)} <span class="muted">(${SOURCE[p.os_exact] || "best guess"})</span>` : dash],
    ["Hardware", esc(p.hardware || "")], ["Service tag", p.service_tag ? `${esc(p.service_tag)} <span class="muted">(probably, from its name)</span>` : ""],
    ["Network chip", p.chip_maker && p.chip_maker !== p.maker ? esc(p.chip_maker) : ""],
    ["Owner", esc(L.owner || "")], ["Room", esc(L.room || "")], ["Purpose", esc(L.purpose || "")]];
  const more = [["Router name", esc(c.name || "–")], ["Calls itself", p.dhcp_name && p.dhcp_name !== c.name ? esc(p.dhcp_name) : ""], ["Announced name", src(p.announced_name)],
    ...(s.details || []).map(([k, v]) => [esc(k), esc(v)]), ["Network software", src(p.vendor_class)], ["Software", src(p.software)],
    ["Answers ping like", s.family ? `${esc(s.family)} <span class="muted">(TTL ${esc(s.ttl)})</span>` : ""],
    ["Offers", p.services.length ? esc(p.services.join(", ")) : '<span class="muted">nothing announced yet</span>'],
    ["First seen", isFinite(first) ? fmtTime(first) : ""]];
  const kv = r => `<div class="kv" style="margin-top:8px">${r.filter(x => x[1]).map(([k, v]) => `<span>${k}</span><span>${v}</span>`).join("")}</div>`;
  return `<div class="card"><h3><span>Device</span>${c.new ? '<span class="pill meh">new</span>' : ""}</h3>${kv(rows)}
    ${c.new ? '<div class="row" style="margin-top:8px"><button id="known">I know this device</button></div>' : ""}</div>
    <div class="card"><h3>More about it</h3>${kv(more)}</div>`;
}
function scanResult(s) {
  if (!s) return "Not scanned yet. Scan it to learn more about this device.";
  const rows = s.ports.map(p => `<tr><td>${p.port}</td><td>${esc(p.what)}</td><td>${(p.detail || []).map(esc).join(" · ") || '<span class="muted">says nothing about itself</span>'}</td></tr>`).join("");
  return `<div class="note"><b>${fmtTime(s.ts)}</b>: ${s.ports.length} of ${s.tried} ports open${s.seconds ? `, took ${fmtDur(s.seconds)}` : ""}${s.tried < 100 ? ". This is an old, smaller scan. Scan again for the full result" : ""}.</div>`
    + (rows ? `<table><thead><tr><th>Port</th><th>Service</th><th>What it says</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<div class="note">${s.answered ? "The device is awake but has no open port. That is normal for phones and for computers with a firewall." : "No answer at all. It may be asleep, or it ignores scans."}</div>`);
}

function clientCols(withNode = true, withProfile = false) {
  return [
    { key: "name", label: "Device", sort: true, val: c => (c.name || "~" + c.mac).toLowerCase(), html: c => `<span class="row" style="flex-wrap:nowrap;gap:6px">${svgIcon(c.type)}${clientLink(c)}</span>` },
    { key: "type", label: "Type", html: c => esc(TYPE_LABEL[c.type] || c.type) },
    ...(withProfile ? [{ key: "profile", label: "Details", val: c => profileLine(c.profile).toLowerCase() || null, html: c => `${c.links.some(l => l.new) ? '<span class="pill meh">new</span> ' : ""}${esc(profileLine(c.profile)) || '<span class="muted">–</span>'}` }] : []),
    ...(withNode ? [{ key: "node", label: "Connected to", html: perLink(c => { const n = nodeByName(c.node); return n ? nodeLink(n) : esc(c.node || "–"); }) }] : []),
    { key: "band", label: "Link", val: c => c.wired ? "wired" : c.band, html: perLink(c => `${svgIcon(c.wired ? "wired" : "wifi")} ${c.wired ? "Wired" : esc(c.band || "Wi-Fi")}${c.standard ? ` <span class="muted">${c.wired ? "" : "11" + esc(c.standard)}</span>` : ""}`) },
    { key: "signal_dbm", label: "Signal", num: true, html: perLink(c => `<span class="${sigClass(c.signal_dbm)}">${fmtDbm(c.signal_dbm)}</span>`) },
    { key: "rate_mbps", label: "Link rate", num: true, html: perLink(c => c.rate_mbps ? `<span class="${c.wired && c.rate_mbps < 1000 ? "bad" : ""}">${c.rate_mbps} Mbps</span>` : c.online === 0 ? "–" : '<span class="muted">not reported</span>') },
    { key: "down_kbps", label: "Now ↓/↑", num: true, html: perLink(c => `${fmtKbps(c.down_kbps)} / ${fmtKbps(c.up_kbps)}`) },
    { key: "ip", label: "IP", val: c => (c.ip || "").split(".").map(x => x.padStart(3, "0")).join("."), html: perLink(c => esc(c.ip || "–")) },
    { key: "connected_s", label: "Connected for", num: true, html: perLink(c => fmtDur(c.connected_s)) },
  ];
}

async function pageClients() {
  const all = await api(`/api/clients?minutes=${minutes()}`);
  const fresh = setPage(`<div class="tools"><input id="q" placeholder="Search name, IP, MAC or maker" style="min-width:240px">
      <select id="fOnline"><option value="on">Connected now</option><option value="all">All ever seen</option></select>
      <select id="fNode"><option value="">All nodes</option>${(snap().nodes || []).map(n => `<option>${esc(n.name)}</option>`).join("")}</select>
      <select id="fType"><option value="">All types</option>${Object.entries(TYPE_LABEL).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>
      <select id="fLink"><option value="">Any link</option><option>2.4GHz</option><option>5GHz</option><option>6GHz</option><option value="wired">Wired</option></select>
      <span class="muted" id="cnt"></span></div><div class="tools"><button id="allBtn"></button><span class="note" id="allMsg" style="margin:0"></span></div><table id="ct"></table>
      <h2>Devices by type</h2><div class="kpis" id="bytype"></div>`, "clients");
  const draw = () => {
    const q = $("#q").value.toLowerCase(), on = $("#fOnline").value === "on", node = $("#fNode").value, type = $("#fType").value, link = $("#fLink").value;
    const linkOk = r => (!node || r.node === node) && (!link || (link === "wired" ? r.wired : r.band === link)), textOk = r => !q || [r.name, r.ip, r.mac, profileLine(r.profile)].some(v => (v || "").toLowerCase().includes(q));
    // A device matches when any of its links does, and then all its links are shown.
    const rows = groupDevices(all.filter(r => !on || r.online)
      .map(r => ({ ...r, ...(r.live || {}), name: r.name, type: r.type, device: r.device, online: r.online, first_seen: r.first_seen, last_seen: r.last_seen, up_bytes: r.up_bytes, down_bytes: r.down_bytes })))
      .filter(d => (!type || d.type === type) && d.links.some(linkOk) && d.links.some(textOk));
    $("#cnt").textContent = `${rows.length} devices`;
    const cols = clientCols(true, true);
    cols.splice(8, 0, { key: "down_bytes", label: `Data (${RANGES.find(r => r[0] === S.range)[1]})`, num: true, val: c => (c.down_bytes || 0) + (c.up_bytes || 0), html: c => c.down_bytes == null ? "–" : `↓ ${fmtBytes(c.down_bytes)} ↑ ${fmtBytes(c.up_bytes)}` });
    cols.splice(3, 0, { key: "ports", label: "Open ports", val: c => c.profile.scan ? c.profile.scan.ports.length : null, html: c => { const s = c.profile.scan; return !s ? '<span class="muted">not scanned</span>'
      : `<span title="${esc(s.ports.map(p => `${p.port} ${p.what}`).join("\n"))}\nscanned ${fmtTime(s.ts)}">${s.ports.map(p => p.port).join(", ") || (s.answered ? "none" : "no answer")}</span>`; } });
    if (!on) cols.push({ key: "last_seen", label: "Last seen", num: true, html: c => c.online ? '<span class="good">now</span>' : ago(c.last_seen) });
    sortable($("#ct"), rows, cols, c => location.hash = `#/client/${encodeURIComponent(c.mac)}`);
    const counts = {}; for (const r of groupDevices(all.filter(r => r.online))) counts[r.type] = (counts[r.type] || 0) + 1;
    $("#bytype").innerHTML = Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([t, n]) => `<div class="card kpi"><div class="l">${svgIcon(t)} ${TYPE_LABEL[t] || t}</div><div class="v">${n}</div></div>`).join("");
  };
  if (fresh) ["q", "fOnline", "fNode", "fType", "fLink"].forEach(id => $("#" + id).oninput = draw);
  const b = S.status.scan, busy = b?.active, nameOf = m => { const r = all.find(r => r.mac === m); return r?.name || m || "…"; };
  $("#allBtn").textContent = busy ? "Stop scan" : "Scan all devices";
  if (busy) S.scanAllError = null;
  $("#allMsg").textContent = S.scanAllError || (busy ? `Scanning ${nameOf(b.current)}: ${b.done + b.skipped + 1} of ${b.total}. ${b.step || ""}`
    : b ? `${b.stopped ? "Stopped" : "Finished"} ${fmtClock(b.finished)}: ${b.done} scanned${b.skipped ? `, ${b.skipped} skipped` : ""}` : "Active scan of every connected device, one after the other. Can take 15 to 40 minutes. Router and mesh units are left out. Runs only when you press it.");
  $("#allBtn").onclick = async () => {
    const r = await fetch(busy ? "/api/scan/stop" : "/api/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    S.scanAllError = r.ok ? null : (await r.json()).detail; render(true);
  };
  if (busy) { clearTimeout(S.scanTimer); S.scanTimer = setTimeout(() => { if (parseHash()[0] === "clients") render(true); }, 3000); }
  draw();
}

async function pageClient(mac) {
  let c;
  try { c = await api(`/api/clients/${encodeURIComponent(mac)}?minutes=${minutes()}`); } catch { setPage(`<div class="muted">Unknown device.</div>`, "client-none"); return; }
  if (S.scanMac !== mac) { S.scanMac = mac; S.scanError = null; }
  const links = c.links, name = c.custom_name || c.name || mac, type = c.custom_type || c.type, up = links.filter(l => l.online);
  const fresh = setPage(`<div class="row"><a href="#/clients">← All devices</a></div><h2>${svgIcon(type)} <span id="cname"></span> <span id="cpill"></span></h2>
    <div class="grid" id="cabout"></div>
    <div style="margin-top:12px"><div class="card"><h3>Active scan</h3><div class="note">Tries about 1,100 ports, then asks every open service and the device itself for its model, system, names and versions. Takes 1 to 4 minutes per connection. No password is tried, and it only runs when you press it.</div>
      <div class="row"><button id="scanBtn">Scan this device</button><span class="note" id="scanMsg" style="margin:0"></span></div><div id="scanOut"></div></div></div>
    <h2>Network</h2><div class="grid" id="clinks"></div>
    <h2>Where it was connected</h2><div class="card" id="tls"></div>
    <h2>History</h2><div class="charts">${chartCard("x-sig", "Wi-Fi signal", "dBm")}${chartCard("x-rate", "Link rate", "Mbps")}${chartCard("x-tr", "Traffic", "Mbps")}${chartCard("x-rt", "Retransmissions (cumulative)", "packets")}</div>
    <h2>Name, icon and connections</h2><div class="grid"><div class="card"><h3>Name and icon</h3><div class="note">Your own label for this device. Stored on this server only.</div>
      <div class="row"><input id="eName" placeholder="Name" style="flex:1"><select id="eType">${S.status.device_types.map(t => `<option value="${t}">${TYPE_LABEL[t] || t}</option>`).join("")}</select><button id="eSave">Save</button><button id="eReset">Reset</button></div>
      <div class="note" id="eMsg"></div></div>
      <div class="card"><h3>Same device, another connection?</h3><div class="note">The router lists cable and Wi-Fi as separate entries. Computers with the same name are joined automatically; join anything else here.</div>
      <div class="row"><select id="jWith" style="flex:1;min-width:0"></select><button id="jBtn">Join</button>${links.length > 1 ? '<button id="jSplit">Show separately</button>' : ""}</div><div class="note" id="jMsg"></div></div></div>
    <h2>Your notes</h2><div class="grid"><div class="card"><h3>Owner, room and purpose</h3><div class="note">Kept in data/devices.json on this server only.</div>
      <div class="row"><input id="lOwner" placeholder="Owner" style="flex:1;min-width:80px"><input id="lRoom" placeholder="Room" style="flex:1;min-width:80px"><input id="lPurpose" placeholder="Purpose" style="flex:1;min-width:80px"><button id="lSave">Save</button></div><div class="note" id="lMsg"></div></div></div>
    <h2>Events ${logLink(c.device, "device")}</h2><table><tbody id="cev"></tbody></table>`, "client" + c.device + links.length);
  $("#cname").textContent = name;
  $("#cpill").innerHTML = up.length > 1 ? `<span class="pill good">${up.length} connections</span>` : up.length ? '<span class="pill good">connected</span>' : '<span class="pill unk">offline</span>';
  // When it last changed unit or band, so a move between two page views is not mistaken for an error.
  const since = l => { const h = l.history; let i = h.length - 1; if (i < 0) return ""; const k = r => `${r.node} ${r.band}`; while (i > 0 && k(h[i - 1]) === k(h[i])) i--;
    return i > 0 ? ` <span class="muted">since ${fmtClock(h[i].ts)}, before that ${esc(h[i - 1].node)}${h[i - 1].band && h[i - 1].band !== "wired" ? " " + esc(h[i - 1].band) : ""}</span>` : ""; };
  $("#clinks").innerHTML = links.map(l => { const v = l.live || {}, on = !!l.online, q = quality(v.signal_dbm, l.wired, v.rate_mbps), n = nodeByName(l.node);
    return `<div class="card"><h3><span>${svgIcon(l.wired ? "wired" : "wifi")} ${l.wired ? "Cable" : "Wi-Fi"}</span>${on ? '<span class="pill good">connected</span>' : '<span class="pill unk">not connected</span>'}</h3><div class="kv" style="margin-top:8px">
    <span>${on ? "Connected to" : "Was on"}</span><span>${n ? nodeLink(n) : esc(l.node || "–")}${on ? since(l) : ""}${on && l.wired && n?.role === "main" ? ' <span class="muted">(directly or through a switch)</span>' : ""}</span>
    ${l.wired ? "" : `<span>Band</span><span>${esc(v.band || l.band || "–")}${v.standard ? " · 802.11" + esc(v.standard) : ""}</span><span>Signal</span><span class="${sigClass(v.signal_dbm)}">${fmtDbm(v.signal_dbm)}</span>`}
    <span>Link rate</span><span class="${{ crit: "bad", warn: "meh" }[l.wired ? q : ""] || ""}">${!on ? "–" : v.rate_mbps ? `${l.wired ? "" : "↓ "}${v.rate_mbps} Mbps${v.up_rate_mbps ? ` ↑ ${v.up_rate_mbps} Mbps` : ""}${v.max_rate_mbps ? ` <span class="muted">(max ${v.max_rate_mbps})</span>` : ""}${v.rate_source ? ` <span class="muted">(read from ${esc(v.rate_source)})</span>` : ""}` : '<span class="muted">the router does not report it for this cable</span>'}</span>
    <span>IP / MAC</span><span>${esc(l.ip || "–")} · ${esc(l.mac)}${l.mac && "26AE".includes(l.mac[1]) ? ' <span class="muted">(private MAC)</span>' : ""}</span>
    <span>Traffic now</span><span>↓ ${fmtKbps(v.down_kbps)} ↑ ${fmtKbps(v.up_kbps)}</span>
    <span>Since connect</span><span>↓ ${fmtBytes(v.tx_bytes)} ↑ ${fmtBytes(v.rx_bytes)}</span>
    <span>Connected for</span><span>${fmtDur(v.connected_s)}</span>
    <span>First / last seen</span><span>${fmtTime(l.first_seen)} / ${on ? "now" : fmtTime(l.last_seen)}</span></div></div>`; }).join("");
  $("#cabout").innerHTML = profileCard(c.profile, c, type);
  if ($("#known")) $("#known").onclick = async () => { await post(`/api/clients/${encodeURIComponent(links[0].mac)}/accept`); render(true); };
  $("#scanBtn").disabled = !c.scanning && !up.length; $("#scanBtn").textContent = c.scanning ? "Stop scan" : "Scan this device";
  if (c.scanning) S.scanError = null;
  $("#scanMsg").textContent = S.scanError || (c.scanning ? c.scan_step : up.length ? "" : "The device has to be connected.");
  $("#scanOut").innerHTML = scanResult(c.profile.scan);
  $("#scanBtn").onclick = async () => {
    const r = await fetch(c.scanning ? "/api/scan/stop" : `/api/clients/${encodeURIComponent(links[0].mac)}/scan`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    S.scanError = r.ok ? null : (await r.json()).detail; render(true);
  };
  if (c.scanning) { clearTimeout(S.scanTimer); S.scanTimer = setTimeout(() => { if (parseHash()[0] === "client") render(true); }, 2000); }
  if (fresh) {
    const again = () => { $("#page").dataset.key = ""; render(true); }, path = `/api/clients/${encodeURIComponent(links[0].mac)}`;
    $("#eName").value = c.custom_name || ""; $("#eName").placeholder = c.name || "Name"; $("#eType").value = type || "unknown";
    $("#eSave").onclick = async () => { await post(path, { name: $("#eName").value, type: $("#eType").value }); again(); };
    $("#eReset").onclick = async () => { await post(path, { name: "", type: "" }); again(); };
    for (const [id, k] of [["lOwner", "owner"], ["lRoom", "room"], ["lPurpose", "purpose"]]) $("#" + id).value = c.profile.labels[k] || "";
    $("#lSave").onclick = async () => { try { await post(path + "/labels", { owner: $("#lOwner").value, room: $("#lRoom").value, purpose: $("#lPurpose").value }); $("#lMsg").textContent = "Saved."; } catch { $("#lMsg").textContent = "Could not save. Check data/devices.json on the server."; } };
    const others = groupDevices(await api("/api/clients?minutes=1")).filter(o => o.device !== c.device).sort((a, b) => (a.name || "~").localeCompare(b.name || "~"));
    $("#jWith").innerHTML = `<option value="">Choose an entry…</option>` + others.map(o => `<option value="${esc(o.mac)}">${esc(o.name || "(no name)")} · ${esc(linkName(o))} · ${esc(o.ip || o.mac)}</option>`).join("");
    $("#jBtn").onclick = async () => { if (!$("#jWith").value) { $("#jMsg").textContent = "Choose an entry first."; return; } await post(path + "/join", { with: $("#jWith").value }); again(); };
    if ($("#jSplit")) $("#jSplit").onclick = async () => { await post(path + "/separate"); again(); };
  }
  // connection timeline per link: which node / band over the window
  const t0 = Date.now() / 1000 - minutes() * 60, t1 = Date.now() / 1000, keys = new Set();
  $("#tls").innerHTML = links.map(l => { const h = l.history; let segs = "";
    for (let i = 0; i < h.length; i++) {
      const a = Math.max(h[i].ts, t0), b = i + 1 < h.length ? Math.min(h[i + 1].ts, h[i].ts + 180) : Math.min(t1, h[i].ts + 90);
      const k = `${h[i].node} · ${h[i].band || "?"}`; keys.add(k);
      segs += `<div title="${esc(k)} from ${fmtTime(h[i].ts)}" style="position:absolute;left:${(a - t0) / (t1 - t0) * 100}%;width:${Math.max(0.2, (b - a) / (t1 - t0) * 100)}%;background:${colorFor(k)}"></div>`;
    }
    return `<div class="note">${l.wired ? "Cable" : "Wi-Fi"}</div><div class="timeline" style="position:relative">${segs || '<div class="muted" style="padding:2px 8px">Not seen in this time range</div>'}</div>`; }).join("")
    + `<div class="legend" style="margin-top:6px">${[...keys].map(k => `<span><i style="background:${colorFor(k)};height:8px"></i>${esc(k)}</span>`).join("")}<span class="muted">gaps = not connected</span></div>`;
  const label = l => (l.wired ? "Cable" : "Wi-Fi") + (links.filter(x => x.wired === l.wired).length > 1 ? " " + l.mac.slice(-5) : "");
  const colours = ["--accent", "--s2", "--s3", "--warn"], per = (f, list = links, scale = 1) => list.map((l, i) => ({ name: label(l), color: css(colours[i % 4]), points: l.history.map(r => [r.ts, r[f] == null ? null : r[f] * scale]) }));
  const wifi = links.filter(l => !l.wired), both = links.length > 1;
  drawChart("x-sig", per("signal_dbm", wifi), { unit: "dBm" });
  drawChart("x-rate", per("rate_mbps"), { zero: true, unit: "Mbps", legend: true });
  drawChart("x-tr", links.flatMap((l, i) => [["Download", "down_kbps"], ["Upload", "up_kbps"]].map(([t, f], j) => ({ name: both ? `${label(l)} ${t.toLowerCase()}` : t, color: css(colours[(i * 2 + j) % 4]), points: l.history.map(r => [r.ts, r[f] == null ? null : r[f] / 1000]) }))), { zero: true, unit: "Mbps" });
  drawChart("x-rt", per("retrans", wifi), { zero: true, unit: "" });
  $("#cev").innerHTML = eventRows(c.events);
}

async function pageWifi() {
  const nodes = snap().nodes || [];
  setPage(`<div class="note">EasyMesh runs every unit on the same channel per band, so channel numbers matching across units is normal. "Airtime used" is how busy the channel is, from your own and your neighbours' traffic; above about 70% Wi-Fi slows down.</div>
    <h2>Radios</h2><table id="rt"></table><h2>Networks (SSIDs)</h2><table id="st"></table>
    <h2>Channel airtime used</h2><div class="charts">${chartCard("w-24", "2.4 GHz", "%")}${chartCard("w-5", "5 GHz", "%")}${chartCard("w-6", "6 GHz", "%")}</div>
    <h2>Devices per band</h2><div class="kpis" id="bands"></div>
    <h2>Weak Wi-Fi devices</h2><table id="weak"></table>`, "wifi");
  const rows = nodes.flatMap(n => (n.radios || []).map(r => ({ ...r, node: n.name, nodeObj: n })));
  sortable($("#rt"), rows, [
    { key: "node", label: "Node", sort: true, html: r => nodeLink(r.nodeObj) }, { key: "band", label: "Band", html: r => esc(r.band) },
    { key: "channel", label: "Channel", num: true, html: r => r.channel ?? "–" }, { key: "width", label: "Width", html: r => esc(r.width || "–") },
    { key: "util_pct", label: "Airtime used", html: r => `<div style="min-width:140px">${bar(r.util_pct)}</div>` },
    { key: "noise", label: "Noise", num: true, html: r => r.noise ?? "–" }, { key: "clients", label: "Devices", num: true, html: r => r.clients ?? "–" },
  ]);
  sortable($("#st"), snap().ssids || [], [
    { key: "ssid", label: "SSID", sort: true, html: s => `<b>${esc(s.ssid)}</b>` }, { key: "bands", label: "Bands", html: s => esc(s.bands.join(", ")) },
    { key: "nodes", label: "Broadcast by", html: s => s.nodes.length === nodes.length ? "all nodes" : esc(s.nodes.join(", ")) },
    { key: "clients", label: "Devices", num: true, html: s => s.clients },
  ]);
  const clients = snap().clients || [], by = {};
  for (const c of clients) { const k = c.wired ? "Wired" : c.band || "?"; by[k] = (by[k] || 0) + 1; }
  $("#bands").innerHTML = Object.entries(by).map(([k, v]) => `<div class="card kpi"><div class="l">${k}</div><div class="v">${v}</div></div>`).join("");
  sortable($("#weak"), clients.filter(c => !c.wired && c.signal_dbm != null && c.signal_dbm < -67), clientCols(true).slice(0, 6), c => location.hash = `#/client/${encodeURIComponent(c.mac)}`);
  const radioName = s => s.name.replace(/ (2\.4|5|6)GHz$/, "");
  await Promise.all([["w-24", "2.4GHz"], ["w-5", "5GHz"], ["w-6", "6GHz"]].map(([id, band]) =>
    seriesChart(id, "radio_samples", "util_pct", { band }, { min: 0, max: 100, unit: "%", legend: true, names: Object.fromEntries(nodes.map(n => [`${n.name} ${band}`, n.name])) })));
}

async function pageTraffic() {
  const nodes = snap().nodes || [], main = nodes.find(n => n.role === "main");
  const all = await api(`/api/clients?minutes=${minutes()}`);
  setPage(`<div class="note">Throughput figures come from the router's own counters. "Data" is the amount each device moved in the selected time range.</div>
    <div class="charts">${chartCard("t-wan", "Internet (WAN) throughput", "Mbps")}${chartCard("t-node", "Download through each node", "Mbps")}</div>
    <h2>Top devices by data</h2><table id="top"></table><h2>Busiest devices right now</h2><table id="now"></table>`, "traffic");
  const withData = groupDevices(all.filter(r => r.down_bytes != null).map(r => ({ ...r, ...(r.live || {}), name: r.name, type: r.type, device: r.device, down_bytes: r.down_bytes, up_bytes: r.up_bytes }))).map(r => ({ ...r, total: (r.down_bytes || 0) + (r.up_bytes || 0) }));
  const maxT = Math.max(1, ...withData.map(r => r.total));
  sortable($("#top"), withData.sort((a, b) => b.total - a.total).slice(0, 25), [
    { key: "name", label: "Device", html: c => `<span class="row" style="flex-wrap:nowrap;gap:6px">${svgIcon(c.type)}${clientLink(c)}</span>` },
    { key: "node", label: "Node", html: perLink(c => esc(c.node || "–")) },
    { key: "total", label: "Total", num: true, sort: true, html: c => fmtBytes(c.total) },
    { key: "down_bytes", label: "Download", num: true, html: c => fmtBytes(c.down_bytes) }, { key: "up_bytes", label: "Upload", num: true, html: c => fmtBytes(c.up_bytes) },
    { label: "Share", html: c => `<div style="min-width:120px">${bar(Math.round(c.total / maxT * 100), "ok")}</div>` },
  ], c => location.hash = `#/client/${encodeURIComponent(c.mac)}`);
  const live = groupDevices(snap().clients || []).filter(c => (c.down_kbps || 0) + (c.up_kbps || 0) > 0).sort((a, b) => (b.down_kbps + b.up_kbps) - (a.down_kbps + a.up_kbps)).slice(0, 10);
  sortable($("#now"), live, clientCols(true).filter(c => ["name", "node", "band", "down_kbps", "rate_mbps"].includes(c.key)), c => location.hash = `#/client/${encodeURIComponent(c.mac)}`);
  await Promise.all([
    main ? (async () => { const q = f => new URLSearchParams({ table: "node_samples", field: f, minutes: minutes(), name: main.name, points: isLive() ? 600 : 300 });
      const [d, u] = await Promise.all([api(`/api/series?${q("down_kbps")}`), api(`/api/series?${q("up_kbps")}`)]);
      drawChart("t-wan", [{ name: "Download", color: css("--accent"), points: (d[main.name] || []).map(([t, v]) => [t, v == null ? null : v / 1000]) }, { name: "Upload", color: css("--s2"), points: (u[main.name] || []).map(([t, v]) => [t, v == null ? null : v / 1000]) }], { zero: true, unit: "Mbps" }); })() : null,
    seriesChart("t-node", "node_samples", "down_kbps", {}, { zero: true, unit: "Mbps", scale: 0.001 }),
  ]);
}

async function pageEvents(_, full) {
  const fresh = setPage(`<div class="tools"><label><input type="checkbox" id="sc" checked> critical</label><label><input type="checkbox" id="sw" checked> warning</label>
    <label><input type="checkbox" id="si" checked> info</label><label><input type="checkbox" id="sl"> device connects / roams</label>
    <input id="eq" placeholder="Search" style="min-width:220px"><span class="muted" id="ecnt"></span></div>
    <table><thead><tr><th style="width:180px">When</th><th style="width:80px">Severity</th><th style="width:150px">Kind</th><th>What happened</th></tr></thead><tbody id="et"></tbody></table>`, "events");
  const load = async () => {
    const sev = [["sc", "critical"], ["sw", "warning"], ["si", "info"], ["sl", "client"]].filter(([id]) => $("#" + id).checked).map(x => x[1]);
    const ev = sev.length ? await api(`/api/events?limit=1000&severity=${sev.join(",")}${isLive() ? "" : "&minutes=" + minutes()}`) : [];
    const q = $("#eq").value.toLowerCase();
    const rows = ev.filter(e => !q || e.message.toLowerCase().includes(q) || (e.subject || "").toLowerCase().includes(q));
    $("#ecnt").textContent = `${rows.length} events`; $("#et").innerHTML = eventRows(rows);
  };
  if (fresh) ["sc", "sw", "si", "sl", "eq"].forEach(id => $("#" + id).oninput = load);
  await load();
}

const logLink = (key, what) => `<a href="#/logs/${encodeURIComponent(key)}" style="font-weight:400;font-size:13px">all logs of this ${what}</a>`;
const LEVELS = [["error", "Errors", "bad"], ["warning", "Warnings", "meh"], ["info", "Info", "unk"]];
const L = { level: "", source: "", q: "" };  // filters, kept while you look at other pages
async function pageLogs(device) {
  const fresh = setPage(`<div class="tools"><select id="lDev" aria-label="Device"></select>
      <select id="lSrc" aria-label="Source"><option value="">Router and monitor</option><option value="router">Router's System Log</option><option value="monitor">This monitor's events</option></select>
      <input id="lq" placeholder="Search the logs" style="min-width:220px"><button id="lClear">Clear filters</button></div>
    <div class="kpis" id="lk"></div>
    <div class="card chart-card" style="margin-top:12px"><div class="head"><b>Entries over time</b><span class="legend">${LEVELS.map(([k, l]) => `<span><i class="lv ${k}"></i>${l}</span>`).join("")}</span></div><div id="lchart"></div></div>
    <h2>Suspicious</h2><div class="alerts" id="lf"></div>
    <div id="lper"><h2>By device</h2><table id="ld"></table></div>
    <h2>Log entries <span class="muted" style="font-weight:400;font-size:13px" id="lcnt"></span></h2>
    <table><thead><tr><th style="width:170px">When</th><th style="width:80px">Level</th><th style="width:150px">Device</th><th>What happened</th><th style="width:130px">Source</th></tr></thead><tbody id="lt"></tbody></table>
    <div class="row" style="margin-top:8px"><button id="lMore">Show more</button></div><div class="note" id="lnote"></div>`, "logs" + device);
  if (fresh) {
    L.limit = 100; $("#lSrc").value = L.source; $("#lq").value = L.q;
    $("#lDev").onchange = () => { location.hash = "#/logs" + ($("#lDev").value ? "/" + encodeURIComponent($("#lDev").value) : ""); };
    $("#lSrc").onchange = () => { L.source = $("#lSrc").value; draw(); };
    $("#lq").oninput = () => { L.q = $("#lq").value; clearTimeout(L.timer); L.timer = setTimeout(draw, 250); };
    $("#lClear").onclick = () => { L.level = L.source = L.q = ""; if (device) location.hash = "#/logs"; else { $("#lSrc").value = $("#lq").value = ""; draw(); } };
    $("#lMore").onclick = () => { L.limit += 300; draw(); };
  }
  const deviceLink = (key, name) => !key ? '<span class="muted">–</span>' : `<a href="#/logs/${encodeURIComponent(key)}" title="Show only this one">${esc(name)}</a>`;
  async function draw() {
    const asked = L.asked = Symbol();
    const d = await api(`/api/logs?${new URLSearchParams({ minutes: minutes(), level: L.level, source: L.source, q: L.q, device, limit: L.limit })}`);
    if (asked !== L.asked || !$("#lk")) return;  // a newer request, or another page, has taken over
    const n = d.counts, named = d.devices.filter(x => x.device);
    const names = named.map(x => [x.device, x.name]).sort((a, b) => a[1].localeCompare(b[1]));
    if (device && !names.some(x => x[0] === device)) names.unshift([device, nodeByMac(device)?.name || (snap().clients || []).find(c => (c.device || c.mac) === device)?.name || device]);
    $("#lDev").innerHTML = `<option value="">All devices and units</option>` + names.map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`).join(""); $("#lDev").value = device;
    $("#lk").innerHTML = [["", "All entries", n.total, ""], ...LEVELS.map(([k, l, c]) => [k, l, n[k], n[k] && k !== "info" ? c : ""]), ["suspicious", "Suspicious", n.suspicious, n.suspicious ? "meh" : ""]]
      .map(([k, l, v, c]) => `<button class="card kpi ${L.level === k ? "on" : ""}" data-l="${k}" aria-pressed="${L.level === k}"><div class="l">${l}</div><div class="v ${c}">${v.toLocaleString()}</div></button>`).join("");
    $("#lk").querySelectorAll("button").forEach(b => b.onclick = () => { L.level = L.level === b.dataset.l ? "" : b.dataset.l; L.limit = 100; draw(); });
    logChart($("#lchart"), d);
    $("#lf").innerHTML = d.findings.map(f => `<div class="warning"><b>${esc(f.title)}</b>: ${deviceLink(f.device, f.name)}${f.count > 1 ? `, ${f.count} entries` : ""} <span class="muted">${f.count > 1 && f.last - f.first > 60 ? `${fmtTime(f.first)} to ` : ""}${fmtTime(f.last)}</span><div class="note" style="margin:2px 0 0">${esc(f.why)} Last entry: ${esc(f.message)}</div></div>`).join("") || '<div class="info">Nothing suspicious in this time range.</div>';
    $("#lper").hidden = !!device;
    if (!device) sortable($("#ld"), named, [{ key: "name", label: "Device", html: x => deviceLink(x.device, x.name) },
      ...[["total", "Entries"], ["error", "Errors", "bad"], ["warning", "Warnings", "meh"], ["suspicious", "Suspicious", "meh"]].map(([k, l, c]) => ({ key: k, label: l, num: true, html: x => `<span class="${x[k] ? c || "" : "muted"}">${x[k]}</span>` })),
      { key: "last", label: "Last entry", html: x => fmtTime(x.last) }], x => location.hash = `#/logs/${encodeURIComponent(x.device)}`);
    $("#lcnt").textContent = d.matching > d.entries.length ? `newest ${d.entries.length} of ${d.matching.toLocaleString()}` : `${d.matching}`;
    $("#lMore").hidden = d.matching <= d.entries.length;
    $("#lt").innerHTML = d.entries.map(e => `<tr><td style="white-space:nowrap">${fmtTime(e.ts)}</td><td class="${LEVELS.find(x => x[0] === e.level)[2]}">${esc(e.level)}</td><td>${deviceLink(e.device, e.name)}</td>
      <td>${e.flags.map(f => `<span class="pill meh">${esc(f)}</span> `).join("")}${e.plain ? `${esc(e.name || "A device")} ${esc(e.plain)} <span class="muted">${esc(e.message)}</span>` : esc(e.message)}${e.clock === false ? ' <span class="muted">(just after a restart, before the router knew the time)</span>' : ""}</td><td class="muted">${e.source === "router" ? "Router" : "Monitor"} · ${esc(e.kind)}</td></tr>`).join("")
      || `<tr><td colspan="5" class="muted">No entries match.</td></tr>`;
    $("#lnote").textContent = `${d.router_read ? `Router log last read ${ago(d.router_read)}; it is read every 5 minutes.` : "The router's log has not been read yet."}${d.router_error ? ` The last try failed (${d.router_error}).` : ""}`
      + " So far this router has only logged address requests (DHCP), its firewall starting and its Internet address. It has not logged Wi-Fi joins or admin sign-ins, so those can't be checked there. Connects, moves and outages come from this monitor.";
  }
  await draw();
}

// Stacked bars, one per slice of the time range. Errors sit at the bottom so that few of them still show.
function logChart(el, d) {
  const W = Math.max(280, el.clientWidth || 640), H = 150, X = 40, B = 20, T = 8, n = d.chart.length, w = (W - X - 6) / n, sum = b => b.error + b.warning + b.info;
  const top = Math.max(1, ...d.chart.map(sum)), h = v => v / top * (H - T - B), day = d.step * n > 2 * 86400;
  const when = t => new Date(t * 1000).toLocaleString(undefined, day ? { month: "short", day: "numeric" } : { hour: "2-digit", minute: "2-digit" });
  el.innerHTML = `<svg class="chart" style="height:${H}px" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${[0, 1].map(f => `<line class="gridl" x1="${X}" x2="${W - 6}" y1="${H - B - h(top * f)}" y2="${H - B - h(top * f)}"/><text x="${X - 5}" y="${H - B - h(top * f) + 3}" text-anchor="end">${top * f}</text>`).join("")}`
    + d.chart.map((b, i) => { let y = H - B; const x = X + i * w;
      return LEVELS.map(([k]) => { if (!b[k]) return ""; const full = Math.max(2, h(b[k])); y -= full; return `<rect class="lv ${k}" x="${x + 1}" y="${y}" width="${Math.max(1, w - 2)}" height="${full > 4 ? full - 1 : full}" rx="1"/>`; }).join("") + `<rect data-i="${i}" x="${x}" y="${T}" width="${w}" height="${H - T - B}" fill="transparent"/>`; }).join("")
    + [0, .25, .5, .75, 1].map(f => `<text x="${X + f * (W - X - 6)}" y="${H - 4}" text-anchor="${f === 0 ? "start" : f === 1 ? "end" : "middle"}">${when(d.chart[0].ts + f * n * d.step)}</text>`).join("") + "</svg>";
  const tip = $("#tip"), svg = el.firstChild;
  svg.onmousemove = ev => { const b = d.chart[ev.target.dataset.i]; if (!b) { tip.style.display = "none"; return; }
    tip.innerHTML = `<div class="muted">${fmtTime(b.ts)}, ${fmtDur(d.step)}</div>${LEVELS.map(([k, l]) => `<div>${l}: <b>${b[k]}</b></div>`).join("")}`; tip.style.display = "block";
    tip.style.left = Math.min(ev.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (ev.clientY + 14) + "px"; };
  svg.onmouseleave = () => { tip.style.display = "none"; };
}

async function pageFirmware() {
  const fw = await api("/api/firmware");
  setPage(`<div class="grid"><div class="card" id="fwsum"></div><div class="card"><h3>What the router does</h3><div class="note">The HB710 ISP firmware upgrades itself from your ISP / TP-Link when auto-upgrade is on. This page only watches it; this server never starts an upgrade.</div><div class="note">"Mismatched" means units run different builds or variants. It does not prove they are incompatible.</div></div></div>
    <h2>Firmware per node</h2><table id="fwt"></table><h2>Firmware history</h2><table id="fwh"></table>`, "firmware");
  const s = fw.summary || {};
  $("#fwsum").innerHTML = `<h3>Status ${s.mismatch ? '<span class="pill meh">versions differ</span>' : '<span class="pill good">all the same</span>'}</h3><div class="kv" style="margin-top:8px">
    <span>Auto-upgrade</span><span>${s.auto_upgrade == null ? "–" : s.auto_upgrade ? '<span class="good">on</span>' : '<span class="meh">off</span>'}</span>
    <span>Attempts</span><span>${s.auto_upgrade_retries ?? "–"} of ${s.auto_upgrade_retry_limit ?? "–"}${s.auto_upgrade_last_retry ? `, last on ${esc(s.auto_upgrade_last_retry)}` : ""}</span>
    <span>Newer build</span><span>${s.new_version ? `<span class="meh">${esc(s.new_version)} offered by the router</span>` : "unknown. The router's own check lists nothing, which does not prove a unit is up to date"}</span>
    <span>Versions in use</span><span>${(s.versions || []).map(esc).join("<br>") || "–"}</span></div>`;
  sortable($("#fwt"), fw.current, [
    { key: "name", label: "Node", sort: true, html: r => esc(r.name) }, { key: "role", label: "Role", html: r => r.role === "main" ? "Main" : "Satellite" },
    { key: "label_variant", label: "Variant on label", html: r => esc(r.label_variant || "–") },
    { key: "build_spec", label: "Variant reported by router", html: r => r.build_spec ? `<span class="${r.label_variant && r.label_variant !== r.build_spec ? "meh" : ""}">${esc(r.build_spec)}</span>` : '<span class="muted">not reported</span>' },
    { key: "model", label: "Model", html: r => esc(r.model) }, { key: "serial", label: "Serial", html: r => esc(r.serial || "–") },
    { key: "firmware", label: "Firmware", html: r => `${esc(r.firmware)}${r.upgrade_pending ? " <b class='meh'>(upgrade waiting)</b>" : ""}` },
    { label: "Up to date?", html: () => '<span class="muted">unknown</span>' },
  ]);
  sortable($("#fwh"), fw.history, [
    { key: "name", label: "Node", sort: true, html: r => esc(r.name) }, { key: "firmware", label: "Firmware", html: r => esc(r.firmware) },
    { key: "first_seen", label: "First seen", num: true, html: r => fmtTime(r.first_seen) }, { key: "last_seen", label: "Last seen", num: true, html: r => fmtTime(r.last_seen) },
  ]);
}

async function pageDiagnostics() {
  const [sum, polls] = await Promise.all([api(`/api/ping/summary?minutes=${minutes()}`), api("/api/polls?limit=30")]);
  setPage(`<h2 style="margin-top:4px">Reachability (${RANGES.find(r => r[0] === S.range)[1]})</h2><table id="ps"></table>
    <div class="charts" style="margin-top:12px">${chartCard("g-rtt", "Round-trip time", "ms")}${chartCard("g-loss", "Packet loss", "%")}</div>
    <h2>Router polls</h2><table id="pl"></table>
    <h2>Raw router data <span class="muted" style="font-weight:400;font-size:13px">latest poll, for troubleshooting</span></h2><div id="raw" class="muted">Loading…</div>`, "diag");
  sortable($("#ps"), sum, [
    { key: "label", label: "Target", sort: true, html: r => esc(r.label) }, { key: "ip", label: "IP", html: r => esc(r.ip) },
    { key: "loss_pct", label: "Loss", num: true, html: r => `<span class="${r.loss_pct > 5 ? "bad" : r.loss_pct > 0 ? "meh" : "good"}">${r.loss_pct.toFixed(1)}%</span>` },
    { key: "avg_ms", label: "Avg", num: true, html: r => r.avg_ms != null ? r.avg_ms.toFixed(1) + " ms" : "–" },
    { key: "min_ms", label: "Min", num: true, html: r => r.min_ms != null ? r.min_ms.toFixed(1) + " ms" : "–" },
    { key: "max_ms", label: "Max", num: true, html: r => r.max_ms != null ? r.max_ms.toFixed(0) + " ms" : "–" },
    { key: "n", label: "Samples", num: true, html: r => r.n },
  ]);
  $("#pl").innerHTML = `<thead><tr><th>When</th><th>Result</th><th class="num">Seconds</th></tr></thead><tbody>` + polls.map(p =>
    `<tr><td>${fmtTime(p.ts)}</td><td class="${p.ok ? "good" : "muted"}">${esc(p.status)}${p.error ? " – " + esc(p.error) : ""}</td><td class="num">${p.duration_s?.toFixed(2) ?? ""}</td></tr>`).join("") + "</tbody>";
  await Promise.all([seriesChart("g-rtt", "ping_samples", "rtt_ms", {}, { zero: true, unit: "ms" }), seriesChart("g-loss", "ping_samples", "loss_pct", {}, { min: 0, unit: "%" })]);
  if ($("#raw").dataset.done) return;
  try { const r = await api("/api/raw"); $("#raw").dataset.done = 1;
    $("#raw").innerHTML = `<div class="muted" style="margin-bottom:6px">From ${fmtTime(r.ts)}</div>` + Object.entries(r.objects).map(([oid, v]) =>
      `<details><summary><b>${esc(oid)}</b> <span class="muted">${Array.isArray(v) ? v.length + " rows" : v && v.error ? "error" : "no answer"}</span></summary><pre>${esc(JSON.stringify(v, null, 2))}</pre></details>`).join("");
  } catch { $("#raw").textContent = "No router data yet."; }
}

async function pageSettings() {
  const all = await api("/api/clients?minutes=60");
  const fresh = setPage(`<div class="grid"><div class="card"><h3>Server</h3><div class="kv" style="margin-top:8px">
      <span>Router</span><span>${esc(S.status.router)}</span><span>Router polling</span><span>every ${S.status.poll_seconds}s, every 10s in Live view</span>
      <span>Ping</span><span>every 15s, every second in Live view</span><span>Access</span><span>LAN only; Band Steering and the 5 GHz name are the only router settings it can change</span></div>
      <div class="note">Change these with the .env file next to the program (see .env.example) and restart it.</div>
      <div class="row"><button id="sPause">Pause router polling 30 min</button><button id="sResume">Resume</button></div></div>
    <div class="card"><h3>Live view</h3><div class="note">Live streams ping results every second and router data every 10 seconds while a page with Live selected is open. It returns to normal polling 15 seconds after you leave Live.</div></div></div>
    <h2>Router Wi-Fi</h2><div class="card"><div class="kv"><span>Band Steering</span><span id="bsNow"></span></div>
      <div class="note">With this on, the mesh tells devices which band to use, and may also push them between units. When it is turned off the router gives 5 GHz its own name; the second button gives both bands one name again. Each change restarts the Wi-Fi for a moment.</div>
      <div class="row"><button id="bsBtn"></button><button id="oneBtn">Use one name for 2.4 and 5 GHz</button><span class="muted" id="bsMsg"></span></div></div>
    <h2>Addresses (DHCP)</h2><div class="card"><div class="kv" id="dhcpKv"></div><div class="note">The router gives each device an address from this range and keeps it for the lease time after the device leaves. Shown here only; this site does not change it.</div></div>
    <h2>Device details</h2><div class="card"><div class="note" id="mkInfo"></div><div class="row"><button id="mkBtn">Update now</button><span class="muted" id="mkMsg"></span></div></div>
    <h2>Backup</h2><div class="card"><div class="note" id="bkInfo"></div></div>
    <h2>Phones</h2><div class="card"><div id="phones"></div><div class="row" id="pairrow"></div></div>
    <h2>Device names and icons</h2><div class="note">Set your own name and icon for any device. Leave the name empty to use the router's name.</div><table id="ov"></table>`, "settings");
  if (fresh) { $("#sPause").onclick = () => post("/api/pause?minutes=30").then(() => render(true)); $("#sResume").onclick = () => post("/api/resume").then(() => render(true)); }
  const bs = S.status.snapshot?.band_steering;
  $("#bsNow").innerHTML = bs == null ? '<span class="muted">not known yet</span>' : bs ? "on" : "off";
  $("#bsBtn").hidden = bs == null; $("#bsBtn").textContent = bs ? "Turn off" : "Turn on";
  $("#oneBtn").hidden = bs !== false;
  const change = async (path, body, question) => {
    if (!confirm(`${question} Every device loses Wi-Fi for a moment.`)) return;
    const buttons = [$("#bsBtn"), $("#oneBtn")];
    buttons.forEach(b => b.disabled = true); $("#bsMsg").textContent = "Changing it, up to a minute…";
    try {
      const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      $("#bsMsg").textContent = r.ok ? "Done. The router confirmed it." : (await r.json()).detail;
    } catch { $("#bsMsg").textContent = "The connection dropped. Wait a minute, then check the state shown here."; }
    buttons.forEach(b => b.disabled = false); render(true);
  };
  $("#bsBtn").onclick = () => change("/api/router/band-steering", { on: !bs }, `Turn Band Steering ${bs ? "off" : "on"}?`);
  $("#oneBtn").onclick = () => change("/api/router/one-name", {}, "Give 5 GHz the same name as 2.4 GHz?");
  const dh = S.status.dhcp, hours = s => s % 3600 ? `${Math.round(s / 60)} min` : `${s / 3600} h`;
  $("#dhcpKv").innerHTML = !dh ? '<span>Range</span><span class="muted">not read yet (read every 30 min)</span>' :
    `<span>Range</span><span>${esc(dh.first)} to ${esc(dh.last)}${dh.size ? ` (${dh.size} addresses)` : ""}${dh.enabled ? "" : ' <span class="bad">DHCP server off</span>'}</span>
     <span>In use now</span><span>${dh.in_use ?? "–"}${dh.size && dh.in_use != null ? ` of ${dh.size}` : ""}</span>
     <span>Lease time</span><span>${dh.lease_s ? hours(dh.lease_s) : "–"}</span>
     <span>Reserved</span><span>${dh.reserved.length ? dh.reserved.map(r => `${esc(r.ip)} for ${esc(r.mac)}${r.enabled ? "" : " (off)"}`).join("<br>") : "none"}</span>
     <span>Read</span><span>${ago(dh.read)}</span>`;
  const bk = S.status.backup;
  $("#bkInfo").innerHTML = `Names, icons, joined entries and known devices are copied to data/labels.json when they change, and come back by themselves if the database is lost. History and logs are not backed up.<br>
    ${bk.dir ? `Zips of the private files go to ${esc(bk.dir)} after each change. ${bk.last ? `Last one: ${esc(bk.last.name)}, ${ago(bk.last.ts)}.` : "None made yet."}${bk.left_out.length ? ` Left out because it holds a password or key: ${esc(bk.left_out.join(", "))}.` : ""}` : "To also get a zip in another folder after each change, set BACKUP_DIR in .env."}${bk.error ? `<br><span class="bad">The last backup failed: ${esc(bk.error)}</span>` : ""}`;
  const mk = S.status.makers, heard = S.status.listening;
  $("#mkInfo").innerHTML = `${mk.entries ? `Maker list: ${mk.entries.toLocaleString()} entries, downloaded ${fmtTime(mk.updated)}. Updates by itself once a month.` : "The maker list (about 3 MB from wireshark.org) has not arrived yet. It downloads by itself and is tried again every hour."} No address from your home is sent.<br>
    Listening for what devices announce: ${heard.length ? esc(heard.join(", ")) : "not active"}. Nothing is sent to them.`;
  if (fresh) $("#mkBtn").onclick = async () => { $("#mkBtn").disabled = true; $("#mkMsg").textContent = "Downloading…";
    try { await post("/api/makers/update", {}); $("#mkMsg").textContent = "Done."; render(true); } catch { $("#mkMsg").textContent = "Could not download it. This works only on the computer that runs the server, with Internet."; } $("#mkBtn").disabled = false; };
  const drawPhones = async () => {
    const p = await api("/api/paired");
    $("#phones").innerHTML = (p.devices.map(d => `<div class="row" style="margin-bottom:6px">${svgIcon("phone")} <b>${esc(d.name)}</b> <span class="muted">paired ${fmtTime(d.paired)}</span>${p.here ? `<button data-id="${esc(d.id)}">Remove</button>` : ""}</div>`).join("") || '<div class="note">No phone is paired yet.</div>')
      + (p.lan ? "" : '<div class="note meh">The server only accepts this computer right now, so a phone cannot reach it. Set BIND=0.0.0.0 in .env to allow paired phones on your Wi-Fi.</div>');
    $("#phones").querySelectorAll("button").forEach(b => b.onclick = async () => { await api(`/api/paired/${b.dataset.id}`, { method: "DELETE" }); drawPhones(); });
    if (p.here && !$("#pairBtn")) { $("#pairrow").innerHTML = '<button id="pairBtn">Pair a phone</button><span id="pairCode"></span>';
      $("#pairBtn").onclick = async () => { const c = await post("/api/pair/code"); $("#pairCode").innerHTML = `Type this code in the app: <b style="font-size:20px;letter-spacing:2px">${esc(c.code)}</b> <span class="muted">works once, until ${fmtClock(c.expires)}</span>`; }; }
  };
  await drawPhones();
  const types = S.status.device_types;
  sortable($("#ov"), all, [
    { key: "name", label: "Router name", sort: true, val: c => (c.name || "~").toLowerCase(), html: c => `${svgIcon(c.type)} ${esc(c.custom_name ? c.name + " (custom)" : c.name || "–")}` },
    { key: "mac", label: "MAC", html: c => esc(c.mac) },
    { key: "online", label: "Status", html: c => c.online ? '<span class="good">connected</span>' : ago(c.last_seen) },
    { label: "Your name", html: c => `<input data-mac="${esc(c.mac)}" class="oname" value="${esc(c.custom_name || "")}" placeholder="${esc(c.name || "")}">` },
    { label: "Icon", html: c => `<select data-mac="${esc(c.mac)}" class="otype">${types.map(t => `<option value="${t}" ${(c.custom_type || c.type) === t ? "selected" : ""}>${TYPE_LABEL[t] || t}</option>`).join("")}</select>` },
    { label: "", html: c => `<button data-mac="${esc(c.mac)}" class="osave">Save</button>` },
  ]);
  $("#ov").querySelectorAll(".osave").forEach(b => b.onclick = async () => {
    const m = b.dataset.mac; const name = $("#ov").querySelector(`.oname[data-mac="${m}"]`).value, type = $("#ov").querySelector(`.otype[data-mac="${m}"]`).value;
    await post(`/api/clients/${encodeURIComponent(m)}`, { name, type }); b.textContent = "Saved ✓"; setTimeout(() => b.textContent = "Save", 1500);
  });
}

// ---------------------------------------------------------------- wiring
$("#pollBtn").onclick = async () => { await post("/api/poll"); setTimeout(() => render(true), 3000); };
$("#pauseBtn").onclick = async () => { const paused = S.status?.paused_until && S.status.paused_until * 1000 > Date.now(); await post(paused ? "/api/resume" : "/api/pause?minutes=30"); render(true); };
function menuLabel() {
  const small = $("#nav").classList.contains("small"), b = $("#menuBtn");
  b.title = small ? "Show the menu names" : "Fold the menu to icons"; b.setAttribute("aria-label", b.title); b.setAttribute("aria-expanded", String(!small));
}
$("#menuBtn").onclick = () => {
  localStorage.setItem("menu", $("#nav").classList.toggle("small") ? "small" : "full");
  menuLabel(); render(true);  // the charts are drawn to the width of the page
};
menuLabel();
window.addEventListener("hashchange", () => { $("#page").dataset.key = ""; render(true); });
renderRange(); setupStream(); render(true);
setInterval(() => { if (!isLive() && !document.hidden && !document.activeElement?.matches("input,select")) render(true); }, 30000);
