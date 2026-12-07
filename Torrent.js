.pragma library

var MAX_ETA = 8640000
var MAX_LIST = 150
var MAX_DONE = 20
var MAX_KNOWN = 400
var MAX_SHOWN = 40
var FILTERS = [
  { value: "active", label: "Active", tooltip: "Moving data, checking, or in trouble" },
  { value: "downloading", label: "Downloading", tooltip: "Everything not finished yet" },
  { value: "seeding", label: "Finished", tooltip: "Everything downloaded" },
  { value: "all", label: "All" }
]
var KINDS = ["error", "downloading", "stalled", "queued", "checking", "seeding", "stopped", "done", "other"]
var PROBLEMS = ["", "not-running", "webui-off", "auth", "rejected", "timeout", "too-big", "missing", "error"]
var CONNECTIONS = ["connected", "firewalled", "disconnected"]
var KIND_SET = { error: 1, downloading: 1, stalled: 1, queued: 1, checking: 1, seeding: 1, stopped: 1, done: 1, other: 1 }
var ACTIVE_KIND = { error: 1, downloading: 1, stalled: 1, checking: 1, queued: 1 }
var PROBLEM_SET = { "": 1, "not-running": 1, "webui-off": 1, auth: 1, rejected: 1, timeout: 1, "too-big": 1, missing: 1, error: 1 }
var CONN_SET = { connected: 1, firewalled: 1, disconnected: 1 }
var UNITS = ["B", "KB", "MB", "GB", "TB", "PB"]
var GLYPH = {
  magnet: "\u{F0347}", download: "\u{F01DA}", upload: "\u{F0552}", pause: "\u{F03E4}",
  play: "\u{F040A}", done: "\u{F05E0}", alert: "\u{F0028}", checking: "\u{F04E6}",
  stalled: "\u{F051F}", queued: "\u{F0150}", open: "\u{F03CC}", announce: "\u{F0B23}", power: "\u{F0425}"
}
var KIND_GLYPH = {
  error: GLYPH.alert, downloading: GLYPH.download, stalled: GLYPH.stalled, queued: GLYPH.queued,
  checking: GLYPH.checking, seeding: GLYPH.upload, stopped: GLYPH.pause, done: GLYPH.done
}
var STATE_LABELS = {
  metaDL: "Getting metadata", forcedMetaDL: "Getting metadata", missingFiles: "Files missing",
  moving: "Moving", checkingResumeData: "Loading", allocating: "Allocating",
  queuedUP: "Queued to seed", forcedDL: "Forced", forcedUP: "Forced"
}
var KIND_LABELS = {
  error: "Error", downloading: "Downloading", stalled: "Waiting for peers", queued: "Queued",
  checking: "Checking", seeding: "Seeding", stopped: "Stopped", done: "Finished", other: "Unknown"
}
var PROBLEM_LINES = {
  "not-running": "Not running", "webui-off": "Web UI is off", auth: "Web UI wants a password",
  rejected: "Web UI refused", timeout: "Not answering", "too-big": "Answer too large", missing: "Too old", error: "Web UI error"
}
var PROBLEM_TIPS = {
  "not-running": "qBittorrent is not running\nRight click starts it",
  "webui-off": "qBittorrent's Web UI is off", auth: "qBittorrent's Web UI wants a password",
  rejected: "qBittorrent's Web UI turned the plugin away", timeout: "qBittorrent is not answering",
  error: "qBittorrent's Web UI did not answer properly"
}
var HASH_RE = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/
var STATE_RE = /^[A-Za-z]{1,24}$/
var VERSION_RE = /^v?[0-9][0-9A-Za-z.+-]{0,30}$/
var IP_RE = /^[0-9a-fA-F.:]{2,45}$/
var VPN_IFACE_RE = /^(?:proton|pvpn|wg|tun|tap|ppp|nordlynx|mullvad|ipsec|vpn)/i
var STRIP_RE = /[<>&\u0000-\u0009\u000b-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]/g
var NL_RE = /\n/g

function plain(value, limit, keepLines) {
  if (value === undefined || value === null || value === "") return ""
  var s = String(value)
  var clean = true
  for (var i = 0; i < s.length; i++) {
    var c = s.charCodeAt(i)
    if (c < 0x20 || c >= 0x7F || c === 0x3C || c === 0x3E || c === 0x26) { clean = false; break }
  }
  if (!clean) {
    s = s.replace(STRIP_RE, "")
    if (!keepLines) s = s.replace(NL_RE, " ")
  }
  var cap = limit || 200
  return s.length > cap ? s.slice(0, cap) : s
}

function num(value, low, high, fallback) {
  return typeof value === "number" && isFinite(value) && value >= low && value <= high ? value : fallback
}
function whole(value, high) { return Math.floor(num(value, 0, high || 1e18, 0)) }

function bytes(n) {
  var v = Number(n)
  if (!isFinite(v) || v < 0) return "0 B"
  var i = 0
  while (v >= 1000 && i < 5) { v /= 1000; i++ }
  return (i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)) + " " + UNITS[i]
}
function rate(bps) { var v = Number(bps); return !isFinite(v) || v < 1 ? "0 B/s" : bytes(v) + "/s" }
function compactRate(bps) {
  var v = Number(bps)
  if (!isFinite(v) || v < 1) return "0"
  if (v < 1000) return Math.round(v) + "B"
  if (v < 999500) return Math.max(1, Math.round(v / 1000)) + "K"
  if (v < 9.95e6) return (v / 1e6).toFixed(1) + "M"
  if (v < 999.5e6) return Math.round(v / 1e6) + "M"
  return (v / 1e9).toFixed(1) + "G"
}
function duration(seconds) {
  var s = Math.floor(Number(seconds))
  if (!isFinite(s) || s < 0) return ""
  if (s < 60) return s + "s"
  var m = Math.floor(s / 60)
  if (m < 60) return m + "m"
  var h = Math.floor(m / 60)
  return h < 24 ? h + "h " + (m % 60) + "m" : Math.floor(h / 24) + "d " + (h % 24) + "h"
}
function eta(seconds) { var s = Number(seconds); return isFinite(s) && s >= 0 && s < MAX_ETA ? duration(s) : "" }
function percent(progress) {
  var p = num(progress, 0, 1, 0)
  return p >= 1 ? "100%" : p > 0 && p < 0.01 ? "<1%" : Math.floor(p * 100) + "%"
}
function limitText(bps) { var v = whole(bps); return v > 0 ? "limit " + rate(v) : "" }

function cleanTorrent(raw) {
  if (!raw || typeof raw !== "object" || typeof raw.hash !== "string" || !HASH_RE.test(raw.hash)) return null
  return {
    hash: raw.hash, name: plain(raw.name, 200) || raw.hash.slice(0, 12),
    state: typeof raw.state === "string" && STATE_RE.test(raw.state) ? raw.state : "unknown",
    kind: KIND_SET[raw.kind] ? raw.kind : "other",
    progress: num(raw.progress, 0, 1, 0), dl: whole(raw.dl, 1e12), up: whole(raw.up, 1e12),
    eta: Math.floor(num(raw.eta, -1, MAX_ETA - 1, -1)), size: whole(raw.size), left: whole(raw.left),
    ratio: num(raw.ratio, 0, 1e6, 0), seeds: whole(raw.seeds, 1e7), peers: whole(raw.peers, 1e7),
    added: whole(raw.added, 1e12), completed: whole(raw.completed, 1e12)
  }
}

function emptyCounts() {
  return { total: 0, downloading: 0, seeding: 0, stopped: 0, checking: 0, error: 0, active: 0, incomplete: 0 }
}

function cleanReport(msg) {
  var out = {
    reachable: false, running: true, problem: "", error: "", version: "", webuiPort: 0,
    transfer: { dl: 0, up: 0, dlTotal: 0, upTotal: 0, dlLimit: 0, upLimit: 0, dht: 0, connection: "" },
    prefs: { listenPort: 0, randomPort: false, upnp: false, iface: "", ifaceAddress: "" },
    free: -1, counts: emptyCounts(), torrents: [], done: []
  }
  if (!msg || typeof msg !== "object" || msg.ok !== true) {
    out.problem = "error"
    out.error = msg && typeof msg.error === "string" ? plain(msg.error, 300) : "The bridge stopped unexpectedly"
    return out
  }
  out.running = msg.running !== false
  out.webuiPort = whole(msg.webuiPort, 65535)
  out.problem = PROBLEM_SET[msg.problem] ? msg.problem : "error"
  out.error = plain(msg.error, 300)
  if (msg.reachable !== true) { if (out.problem === "") out.problem = "error"; return out }
  out.reachable = true; out.problem = ""; out.error = ""
  out.version = VERSION_RE.test(String(msg.version)) ? String(msg.version) : ""
  var t = msg.transfer && typeof msg.transfer === "object" ? msg.transfer : {}
  out.transfer = {
    dl: whole(t.dl, 1e12), up: whole(t.up, 1e12), dlTotal: whole(t.dlTotal), upTotal: whole(t.upTotal),
    dlLimit: whole(t.dlLimit, 1e12), upLimit: whole(t.upLimit, 1e12), dht: whole(t.dht, 1e7),
    connection: CONN_SET[t.connection] ? t.connection : ""
  }
  var p = msg.prefs && typeof msg.prefs === "object" ? msg.prefs : {}
  out.prefs = {
    listenPort: whole(p.listenPort, 65535), randomPort: p.randomPort === true, upnp: p.upnp === true,
    iface: plain(p.iface, 32), ifaceAddress: IP_RE.test(String(p.ifaceAddress)) ? String(p.ifaceAddress) : ""
  }
  out.free = typeof msg.free === "number" && isFinite(msg.free) && msg.free >= 0 ? Math.floor(msg.free) : -1
  var c = msg.counts && typeof msg.counts === "object" ? msg.counts : {}, counts = emptyCounts()
  for (var key in counts) counts[key] = whole(c[key], 1e6)
  out.counts = counts
  var list = msg.torrents
  if (list && typeof list.length === "number") {
    for (var i = 0; i < list.length && out.torrents.length < MAX_LIST; i++) {
      var row = cleanTorrent(list[i]); if (row) out.torrents.push(row)
    }
  }
  var done = msg.done
  if (done && typeof done.length === "number") {
    for (var j = 0; j < done.length && out.done.length < MAX_DONE; j++) {
      var d = done[j]
      if (d && typeof d.hash === "string" && HASH_RE.test(d.hash))
        out.done.push({ hash: d.hash, name: plain(d.name, 200) || d.hash.slice(0, 12), completed: whole(d.completed, 1e12) })
    }
  }
  return out
}

function canStart(t) { return !!t && (t.kind === "stopped" || t.kind === "done" || t.kind === "error") }
function kindGlyph(kind) { return KIND_GLYPH[kind] || GLYPH.magnet }
function stateLabel(t) { return !t ? "" : STATE_LABELS[t.state] || KIND_LABELS[t.kind] || "Unknown" }

function detail(t) {
  if (!t) return ""
  var parts = [], k = t.kind
  if (k === "downloading" || k === "stalled" || k === "queued" || k === "stopped") {
    parts.push(percent(t.progress))
    if (t.dl > 0) parts.push(rate(t.dl))
    if (k === "downloading") { var e = eta(t.eta); if (e !== "") parts.push(e + " left") }
    if (k !== "downloading" || t.state === "forcedDL" || t.state === "metaDL" || t.state === "forcedMetaDL")
      parts.push(stateLabel(t).toLowerCase())
    if (k === "downloading" || k === "stalled") parts.push(t.seeds + (t.seeds === 1 ? " seed" : " seeds"))
  } else if (k === "checking") { parts.push(stateLabel(t) + " " + percent(t.progress)) }
  else if (k === "seeding") { parts.push(t.up > 0 ? "Sending " + rate(t.up) : stateLabel(t)); parts.push("ratio " + t.ratio.toFixed(2)) }
  else if (k === "done") { parts.push("Finished"); parts.push("ratio " + t.ratio.toFixed(2)) }
  else if (k === "error") { parts.push(stateLabel(t)); parts.push(percent(t.progress)) }
  else parts.push(percent(t.progress))
  if (t.size > 0) parts.push(bytes(t.size))
  return parts.join(" \u00b7 ")
}

function inFilter(t, filter) {
  if (!t) return false
  if (filter === "downloading") return t.progress < 1 && t.kind !== "done"
  if (filter === "seeding") return t.progress >= 1 || t.kind === "done"
  if (filter === "active") return t.dl > 0 || t.up > 0 || !!ACTIVE_KIND[t.kind]
  return true
}
function filterRows(list, filter, limit) {
  var out = [], cap = limit || MAX_SHOWN
  for (var i = 0; i < (list ? list.length : 0) && out.length < cap; i++) if (inFilter(list[i], filter)) out.push(list[i])
  return out
}
function filterTotal(counts, filter) {
  if (!counts) return -1
  if (filter === "downloading") return counts.incomplete
  if (filter === "seeding") return Math.max(0, counts.total - counts.incomplete)
  return filter === "all" ? counts.total : -1
}
function cleanFilter(value) {
  for (var i = 0; i < FILTERS.length; i++) if (FILTERS[i].value === value) return value
  return "active"
}

function statusLine(r) {
  if (!r || !r.reachable) return PROBLEM_LINES[r ? r.problem : "error"] || "Web UI error"
  var c = r.counts
  if (c.total === 0) return "No torrents"
  var parts = []
  if (c.error > 0) parts.push(c.error + (c.error === 1 ? " error" : " errors"))
  if (c.checking > 0) parts.push(c.checking + " checking")
  if (c.downloading > 0) parts.push(c.downloading + " downloading")
  if (c.seeding > 0) parts.push(c.seeding + " seeding")
  if (parts.length === 0) return c.stopped === c.total ? "All " + c.total + " stopped" : c.total + " torrents"
  if (c.stopped > 0 && parts.length < 3) parts.push(c.stopped + " stopped")
  return parts.join(" \u00b7 ")
}

function barState(r, showSpeed) {
  if (!r || !r.reachable) return { glyph: GLYPH.magnet, text: "", dimmed: true, alert: false }
  var c = r.counts
  if (c.error > 0) return { glyph: GLYPH.alert, text: "", dimmed: false, alert: true }
  var dl = r.transfer.dl
  if (c.downloading > 0 || dl >= 1000) {
    var moving = dl >= 1000
    return { glyph: GLYPH.download, text: showSpeed && moving ? compactRate(dl) : "", dimmed: !moving, alert: false }
  }
  if (r.transfer.up >= 1000) return { glyph: GLYPH.upload, text: "", dimmed: false, alert: false }
  if (c.checking > 0) return { glyph: GLYPH.checking, text: "", dimmed: false, alert: false }
  return { glyph: GLYPH.magnet, text: "", dimmed: true, alert: false }
}

function tooltip(r, vpnPort) {
  if (!r || !r.reachable) return "qBittorrent\n" + (PROBLEM_TIPS[r ? r.problem : "error"] || PROBLEM_TIPS.error)
  var lines = ["qBittorrent \u00b7 " + statusLine(r).toLowerCase(), "Down " + rate(r.transfer.dl) + " \u00b7 Up " + rate(r.transfer.up)]
  var lp = r.prefs.listenPort
  if (lp > 0) lines.push("Port " + lp + (vpnPort > 0 ? (vpnPort === lp ? ", matches the VPN" : ", the VPN forwards " + vpnPort) : ""))
  return plain(lines.join("\n"), 400, true)
}

function portInfo(listenPort, vpnPort, follow) {
  var lp = whole(listenPort, 65535), vp = whole(vpnPort, 65535)
  var mismatch = vp > 0 && lp !== vp
  return {
    value: lp > 0 ? String(lp) : "\u2014",
    sub: mismatch ? "The VPN forwards " + vp + (follow ? "; matching it" : "; click to match")
                  : vp > 0 ? "Matches the VPN's forwarded port" : "For incoming connections",
    alert: mismatch && !follow, canSync: mismatch
  }
}

function connectionInfo(connection, dht) {
  var nodes = whole(dht, 1e7), sub = nodes > 0 ? "DHT " + nodes + " nodes" : ""
  if (connection === "connected") return { value: "Open", sub: sub || "Peers can connect in", alert: false }
  if (connection === "firewalled") return { value: "Firewalled", sub: "Peers cannot connect in; check the port", alert: true }
  if (connection === "disconnected") return { value: "Offline", sub: "No network for torrents", alert: true }
  return { value: "\u2014", sub: sub, alert: false }
}

function networkInfo(iface, address, vpnUp) {
  var name = plain(iface, 32)
  if (name === "") return {
    value: "Any",
    sub: vpnUp ? "Torrents can go around the VPN; bind it in Options, Advanced" : "Every network interface",
    alert: !!vpnUp, vpn: false
  }
  var vpn = VPN_IFACE_RE.test(name)
  return {
    value: name,
    sub: vpn ? "Bound to the VPN: nothing leaks if it drops" : (address ? "Bound to " + address : "Bound to this interface"),
    alert: false, vpn: vpn
  }
}

function shouldSyncPort(s) {
  if (!s || s.follow !== true || s.reachable !== true || s.busy === true) return false
  var vp = whole(s.vpnPort, 65535), lp = whole(s.listenPort, 65535)
  if (vp < 1 || lp < 1 || vp === lp) return false
  var dt = Number(s.now) - Number(s.lastAt)
  return !(s.lastPort === vp && dt >= 0 && dt < 120000)
}

function newlyDone(known, done, primed) {
  var next = known && typeof known.length === "number" ? known.slice(0) : [], seen = Object.create(null), fresh = []
  for (var k = 0; k < next.length; k++) seen[next[k]] = true
  for (var i = 0; i < (done ? done.length : 0); i++) {
    var d = done[i]
    if (!d || seen[d.hash]) continue
    seen[d.hash] = true; next.push(d.hash)
    if (primed) fresh.push(d)
  }
  return { fresh: fresh, known: next.length > MAX_KNOWN ? next.slice(next.length - MAX_KNOWN) : next }
}

function pollInterval(s) {
  if (!s) return 10000
  if (s.watching) return 1500
  if (!s.reachable) return s.expecting ? 2000 : (s.problem === "not-running" ? 30000 : 15000)
  return s.downloading ? 3000 : 10000
}

function noticeText(value, limit) { return plain(value, limit || 200).replace(/^[\s-]+/, "") }
