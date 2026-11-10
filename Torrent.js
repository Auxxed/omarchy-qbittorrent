.pragma library

// Decisions and wording for the qBittorrent panel, kept out of the QML so
// node can test them (tests/test_torrent.js).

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

// Material Design glyphs from the Nerd Font.
var GLYPH = {
  magnet: "\u{F0347}",
  download: "\u{F01DA}",
  upload: "\u{F0552}",
  pause: "\u{F03E4}",
  play: "\u{F040A}",
  done: "\u{F05E0}",
  alert: "\u{F0028}",
  checking: "\u{F04E6}",
  stalled: "\u{F051F}",
  queued: "\u{F0150}",
  open: "\u{F03CC}",
  announce: "\u{F0B23}",
  power: "\u{F0425}"
}

var HASH_RE = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/
var STATE_RE = /^[A-Za-z]{1,24}$/
// Interface names a VPN client makes: Proton, WireGuard, OpenVPN, PPP, NordVPN, Mullvad.
var VPN_IFACE_RE = /^(?:proton|pvpn|wg|tun|tap|ppp|nordlynx|mullvad|ipsec|vpn)/i

// Text for sinks the plugin cannot pin to plain text (bar tooltip, section
// headers, notifications): no markup characters, no controls or bidi marks,
// capped. Line breaks stay only where asked for (the tooltip's own).
function plain(value, limit, keepLines) {
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[<>&\u0000-\u0009\u000b-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]/g, "")
  if (!keepLines) s = s.replace(/\n/g, " ")
  return s.slice(0, limit || 200)
}

function num(value, low, high, fallback) {
  if (typeof value !== "number" || !isFinite(value)) return fallback
  return value >= low && value <= high ? value : fallback
}

function whole(value, high) {
  return Math.floor(num(value, 0, high || 1e18, 0))
}

// ---------------------------------------------------------------- numbers

function bytes(n) {
  var v = Number(n)
  if (!isFinite(v) || v < 0) return "0 B"
  var units = ["B", "KB", "MB", "GB", "TB", "PB"]
  var i = 0
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i++ }
  return (i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)) + " " + units[i]
}

function rate(bytesPerSecond) {
  var v = Number(bytesPerSecond)
  if (!isFinite(v) || v < 1) return "0 B/s"
  return bytes(v) + "/s"
}

// The bar's short form: 850K, 3.4M, 12M, 1.2G.
function compactRate(bytesPerSecond) {
  var v = Number(bytesPerSecond)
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
  if (h < 24) return h + "h " + (m % 60) + "m"
  return Math.floor(h / 24) + "d " + (h % 24) + "h"
}

function eta(seconds) {
  var s = Number(seconds)
  return isFinite(s) && s >= 0 && s < MAX_ETA ? duration(s) : ""
}

// Rounded down, so 99.96% never reads as 100% while something is left.
function percent(progress) {
  var p = num(progress, 0, 1, 0)
  if (p >= 1) return "100%"
  if (p > 0 && p < 0.01) return "<1%"
  return Math.floor(p * 100) + "%"
}

function limitText(bytesPerSecond) {
  var v = whole(bytesPerSecond)
  return v > 0 ? "limit " + rate(v) : ""
}

// -------------------------------------------------------------- the report

function cleanTorrent(raw) {
  if (!raw || typeof raw !== "object") return null
  if (typeof raw.hash !== "string" || !HASH_RE.test(raw.hash)) return null
  var state = typeof raw.state === "string" && STATE_RE.test(raw.state) ? raw.state : "unknown"
  var kind = KINDS.indexOf(raw.kind) >= 0 ? raw.kind : "other"
  var e = num(raw.eta, -1, MAX_ETA - 1, -1)
  return {
    hash: raw.hash,
    name: plain(raw.name, 200) || raw.hash.slice(0, 12),
    state: state,
    kind: kind,
    progress: num(raw.progress, 0, 1, 0),
    dl: whole(raw.dl, 1e12),
    up: whole(raw.up, 1e12),
    eta: Math.floor(e),
    size: whole(raw.size),
    left: whole(raw.left),
    ratio: num(raw.ratio, 0, 1e6, 0),
    seeds: whole(raw.seeds, 1e7),
    peers: whole(raw.peers, 1e7),
    added: whole(raw.added, 1e12),
    completed: whole(raw.completed, 1e12)
  }
}

function emptyCounts() {
  return { total: 0, downloading: 0, seeding: 0, stopped: 0, checking: 0, error: 0, active: 0, incomplete: 0 }
}

// The bridge's report, checked again on this side of the process boundary:
// known keys only, finite numbers in range, bounded lists and strings.
function cleanReport(msg) {
  var out = {
    reachable: false,
    running: true,
    problem: "",
    error: "",
    version: "",
    webuiPort: 0,
    transfer: { dl: 0, up: 0, dlTotal: 0, upTotal: 0, dlLimit: 0, upLimit: 0, dht: 0, connection: "" },
    prefs: { listenPort: 0, randomPort: false, upnp: false, iface: "", ifaceAddress: "" },
    free: -1,
    counts: emptyCounts(),
    torrents: [],
    done: []
  }
  if (!msg || typeof msg !== "object" || msg.ok !== true) {
    out.problem = "error"
    out.error = msg && typeof msg.error === "string" ? plain(msg.error, 300) : "The bridge stopped unexpectedly"
    return out
  }
  out.running = msg.running !== false
  out.webuiPort = whole(msg.webuiPort, 65535)
  out.problem = PROBLEMS.indexOf(msg.problem) >= 0 ? msg.problem : "error"
  out.error = plain(msg.error, 300)
  if (msg.reachable !== true) {
    if (out.problem === "") out.problem = "error"
    return out
  }
  out.reachable = true
  out.problem = ""
  out.error = ""
  out.version = /^v?[0-9][0-9A-Za-z.+-]{0,30}$/.test(String(msg.version)) ? String(msg.version) : ""

  var t = msg.transfer && typeof msg.transfer === "object" ? msg.transfer : {}
  out.transfer = {
    dl: whole(t.dl, 1e12),
    up: whole(t.up, 1e12),
    dlTotal: whole(t.dlTotal),
    upTotal: whole(t.upTotal),
    dlLimit: whole(t.dlLimit, 1e12),
    upLimit: whole(t.upLimit, 1e12),
    dht: whole(t.dht, 1e7),
    connection: CONNECTIONS.indexOf(t.connection) >= 0 ? t.connection : ""
  }

  var p = msg.prefs && typeof msg.prefs === "object" ? msg.prefs : {}
  out.prefs = {
    listenPort: whole(p.listenPort, 65535),
    randomPort: p.randomPort === true,
    upnp: p.upnp === true,
    iface: plain(p.iface, 32),
    ifaceAddress: /^[0-9a-fA-F.:]{2,45}$/.test(String(p.ifaceAddress)) ? String(p.ifaceAddress) : ""
  }
  out.free = typeof msg.free === "number" && isFinite(msg.free) && msg.free >= 0 ? Math.floor(msg.free) : -1

  var c = msg.counts && typeof msg.counts === "object" ? msg.counts : {}
  var counts = emptyCounts()
  for (var key in counts) counts[key] = whole(c[key], 1e6)
  out.counts = counts

  var list = msg.torrents
  if (list && typeof list.length === "number") {
    for (var i = 0; i < list.length && out.torrents.length < MAX_LIST; i++) {
      var row = cleanTorrent(list[i])
      if (row) out.torrents.push(row)
    }
  }
  var done = msg.done
  if (done && typeof done.length === "number") {
    for (var j = 0; j < done.length && out.done.length < MAX_DONE; j++) {
      var d = done[j]
      if (!d || typeof d.hash !== "string" || !HASH_RE.test(d.hash)) continue
      out.done.push({ hash: d.hash, name: plain(d.name, 200) || d.hash.slice(0, 12), completed: whole(d.completed, 1e12) })
    }
  }
  return out
}

// ----------------------------------------------------------------- torrents

function canStart(t) {
  return !!t && (t.kind === "stopped" || t.kind === "done" || t.kind === "error")
}

function kindGlyph(kind) {
  if (kind === "error") return GLYPH.alert
  if (kind === "downloading") return GLYPH.download
  if (kind === "stalled") return GLYPH.stalled
  if (kind === "queued") return GLYPH.queued
  if (kind === "checking") return GLYPH.checking
  if (kind === "seeding") return GLYPH.upload
  if (kind === "stopped") return GLYPH.pause
  if (kind === "done") return GLYPH.done
  return GLYPH.magnet
}

function stateLabel(t) {
  if (!t) return ""
  var s = t.state
  if (s === "metaDL" || s === "forcedMetaDL") return "Getting metadata"
  if (s === "missingFiles") return "Files missing"
  if (s === "moving") return "Moving"
  if (s === "checkingResumeData") return "Loading"
  if (s === "allocating") return "Allocating"
  if (s === "queuedUP") return "Queued to seed"
  if (s === "forcedDL" || s === "forcedUP") return "Forced"
  var labels = {
    error: "Error", downloading: "Downloading", stalled: "Waiting for peers", queued: "Queued",
    checking: "Checking", seeding: "Seeding", stopped: "Stopped", done: "Finished", other: "Unknown"
  }
  return labels[t.kind] || "Unknown"
}

// The line under a torrent's name.
function detail(t) {
  if (!t) return ""
  var parts = []
  var k = t.kind
  if (k === "downloading" || k === "stalled" || k === "queued" || k === "stopped") {
    parts.push(percent(t.progress))
    if (t.dl > 0) parts.push(rate(t.dl))
    if (k === "downloading" && eta(t.eta) !== "") parts.push(eta(t.eta) + " left")
    if (k !== "downloading" || t.state === "forcedDL" || t.state === "metaDL" || t.state === "forcedMetaDL")
      parts.push(stateLabel(t).toLowerCase())
    if (k === "downloading" || k === "stalled") parts.push(t.seeds + (t.seeds === 1 ? " seed" : " seeds"))
  } else if (k === "checking") {
    parts.push(stateLabel(t) + " " + percent(t.progress))
  } else if (k === "seeding") {
    parts.push(t.up > 0 ? "Sending " + rate(t.up) : stateLabel(t))
    parts.push("ratio " + t.ratio.toFixed(2))
  } else if (k === "done") {
    parts.push("Finished")
    parts.push("ratio " + t.ratio.toFixed(2))
  } else if (k === "error") {
    parts.push(stateLabel(t))
    parts.push(percent(t.progress))
  } else {
    parts.push(percent(t.progress))
  }
  if (t.size > 0) parts.push(bytes(t.size))
  return parts.join(" · ")
}

function inFilter(t, filter) {
  if (!t) return false
  if (filter === "downloading") return t.progress < 1 && t.kind !== "done"
  if (filter === "seeding") return t.progress >= 1 || t.kind === "done"
  if (filter === "active")
    return t.dl > 0 || t.up > 0 || ["error", "downloading", "stalled", "checking", "queued"].indexOf(t.kind) >= 0
  return true
}

function filterRows(list, filter, limit) {
  var out = []
  var cap = limit || MAX_SHOWN
  for (var i = 0; i < (list ? list.length : 0) && out.length < cap; i++)
    if (inFilter(list[i], filter)) out.push(list[i])
  return out
}

// How many torrents the filter covers in all of qBittorrent; -1 when only
// the listed ones are known.
function filterTotal(counts, filter) {
  if (!counts) return -1
  if (filter === "downloading") return counts.incomplete
  if (filter === "seeding") return Math.max(0, counts.total - counts.incomplete)
  if (filter === "all") return counts.total
  return -1
}

function cleanFilter(value) {
  for (var i = 0; i < FILTERS.length; i++) if (FILTERS[i].value === value) return value
  return "active"
}

// ------------------------------------------------------------------ wording

var PROBLEM_LINES = {
  "not-running": "Not running",
  "webui-off": "Web UI is off",
  "auth": "Web UI wants a password",
  "rejected": "Web UI refused",
  "timeout": "Not answering",
  "too-big": "Answer too large",
  "missing": "Too old",
  "error": "Web UI error"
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
  return parts.join(" · ")
}

// What the bar button shows.
function barState(r, showSpeed) {
  if (!r || !r.reachable) return { glyph: GLYPH.magnet, text: "", dimmed: true, alert: false }
  var c = r.counts
  if (c.error > 0) return { glyph: GLYPH.alert, text: "", dimmed: false, alert: true }
  var dl = r.transfer.dl
  if (c.downloading > 0 || dl >= 1000) {
    var moving = dl >= 1000
    return {
      glyph: GLYPH.download,
      text: showSpeed && moving ? compactRate(dl) : "",
      dimmed: !moving,
      alert: false
    }
  }
  if (r.transfer.up >= 1000) return { glyph: GLYPH.upload, text: "", dimmed: false, alert: false }
  if (c.checking > 0) return { glyph: GLYPH.checking, text: "", dimmed: false, alert: false }
  return { glyph: GLYPH.magnet, text: "", dimmed: true, alert: false }
}

var PROBLEM_TIPS = {
  "not-running": "qBittorrent is not running\nRight click starts it",
  "webui-off": "qBittorrent's Web UI is off",
  "auth": "qBittorrent's Web UI wants a password",
  "rejected": "qBittorrent's Web UI turned the plugin away",
  "timeout": "qBittorrent is not answering",
  "error": "qBittorrent's Web UI did not answer properly"
}

function tooltip(r, vpnPort) {
  if (!r || !r.reachable) return "qBittorrent\n" + (PROBLEM_TIPS[r ? r.problem : "error"] || PROBLEM_TIPS.error)
  var lines = ["qBittorrent · " + statusLine(r).toLowerCase()]
  lines.push("Down " + rate(r.transfer.dl) + " · Up " + rate(r.transfer.up))
  var lp = r.prefs.listenPort
  if (lp > 0) {
    var port = "Port " + lp
    if (vpnPort > 0) port += vpnPort === lp ? ", matches the VPN" : ", the VPN forwards " + vpnPort
    lines.push(port)
  }
  return plain(lines.join("\n"), 400, true)
}

// The PORT cell: the listening port and how it sits with the VPN's.
function portInfo(listenPort, vpnPort, follow) {
  var lp = whole(listenPort, 65535)
  var vp = whole(vpnPort, 65535)
  var out = { value: lp > 0 ? String(lp) : "—", sub: "", alert: false, canSync: false }
  if (vp > 0 && lp !== vp) {
    out.sub = "The VPN forwards " + vp + (follow ? "; matching it" : "; click to match")
    out.alert = !follow
    out.canSync = true
  } else if (vp > 0) {
    out.sub = "Matches the VPN's forwarded port"
  } else {
    out.sub = "For incoming connections"
  }
  return out
}

function connectionInfo(connection, dht) {
  var nodes = whole(dht, 1e7)
  var sub = nodes > 0 ? "DHT " + nodes + " nodes" : ""
  if (connection === "connected") return { value: "Open", sub: sub || "Peers can connect in", alert: false }
  if (connection === "firewalled")
    return { value: "Firewalled", sub: "Peers cannot connect in; check the port", alert: true }
  if (connection === "disconnected") return { value: "Offline", sub: "No network for torrents", alert: true }
  return { value: "—", sub: sub, alert: false }
}

// The NETWORK cell: which interface qBittorrent is bound to. "Any" is only
// a warning while a VPN is up, since then torrents could go around it.
function networkInfo(iface, address, vpnUp) {
  var name = plain(iface, 32)
  if (name === "") {
    return vpnUp
      ? { value: "Any", sub: "Torrents can go around the VPN; bind it in Options, Advanced", alert: true, vpn: false }
      : { value: "Any", sub: "Every network interface", alert: false, vpn: false }
  }
  var vpn = VPN_IFACE_RE.test(name)
  return {
    value: name,
    sub: vpn ? "Bound to the VPN: nothing leaks if it drops" : (address ? "Bound to " + address : "Bound to this interface"),
    alert: false,
    vpn: vpn
  }
}

// ------------------------------------------------------------------ choices

// Whether to move qBittorrent's listening port onto the VPN's forwarded one
// now. A port that was just tried waits two minutes before another go.
function shouldSyncPort(s) {
  if (!s || s.follow !== true || s.reachable !== true || s.busy === true) return false
  var vp = whole(s.vpnPort, 65535)
  var lp = whole(s.listenPort, 65535)
  if (vp < 1 || lp < 1 || vp === lp) return false
  return !(s.lastPort === vp && Number(s.now) - Number(s.lastAt) < 120000)
}

// Torrents that finished since the last look. The first look only learns
// what is already done, so a shell restart never repeats old news.
function newlyDone(known, done, primed) {
  var next = known && typeof known.length === "number" ? known.slice(0) : []
  var fresh = []
  for (var i = 0; i < (done ? done.length : 0); i++) {
    var d = done[i]
    if (!d || next.indexOf(d.hash) >= 0) continue
    next.push(d.hash)
    if (primed) fresh.push(d)
  }
  while (next.length > MAX_KNOWN) next.shift()
  return { fresh: fresh, known: next }
}

// How long until the next look. A closed qBittorrent is the common case
// and each look starts a process, so it is asked least often; one that was
// just started from the bar is looked for every two seconds.
function pollInterval(s) {
  if (!s) return 10000
  if (s.watching) return 1500
  if (!s.reachable) {
    if (s.expecting) return 2000
    return s.problem === "not-running" ? 30000 : 15000
  }
  if (s.downloading) return 3000
  return 10000
}

// One line for a notification body: plain, capped, and never something the
// notifier could read as one of its options.
function noticeText(value, limit) {
  return plain(value, limit || 200).replace(/^[\s-]+/, "")
}
