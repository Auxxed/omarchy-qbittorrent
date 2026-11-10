// Tests for Torrent.js. Run: node tests/test_torrent.js
const fs = require("fs")
const path = require("path")
const assert = require("assert")

const src = fs.readFileSync(path.join(__dirname, "..", "Torrent.js"), "utf8").replace(/^\.pragma library\s*/, "")
const exported = "return {" + [...src.matchAll(/^(?:function|var) (\w+)/gm)].map(m => m[1]).join(",") + "}"
const T = new Function(src + "\n" + exported)()

let passed = 0
function test(name, fn) {
  try {
    fn()
    passed++
  } catch (e) {
    console.error("FAIL " + name)
    throw e
  }
}

const H1 = "a".repeat(40)
const H2 = "b".repeat(40)
const H3 = "c".repeat(64)

function torrent(over) {
  return Object.assign({
    hash: H1, name: "Ubuntu 26.04", state: "downloading", kind: "downloading", progress: 0.42,
    dl: 3200000, up: 1000, eta: 250, size: 6.1e9, left: 3.5e9, ratio: 0.1, seeds: 12, peers: 3,
    added: 1760000000, completed: 0
  }, over || {})
}

function report(over) {
  return Object.assign({
    ok: true, reachable: true, running: true, problem: "", error: "", version: "v5.2.4", webuiPort: 8080,
    transfer: { dl: 3200000, up: 41000, dlTotal: 9e9, upTotal: 2e8, dlLimit: 0, upLimit: 30720, dht: 312, connection: "connected" },
    prefs: { listenPort: 45406, randomPort: false, upnp: false, iface: "proton0", ifaceAddress: "" },
    free: 1.1e12,
    counts: { total: 3, downloading: 1, seeding: 1, stopped: 1, checking: 0, error: 0, active: 2, incomplete: 1 },
    torrents: [torrent()],
    done: []
  }, over || {})
}

// ------------------------------------------------------------------ text

test("plain strips markup, controls and bidi marks", () => {
  assert.strictEqual(T.plain("<img src=x>&amp;"), "img src=xamp;")
  assert.strictEqual(T.plain("a\u202eb\u0007c\u200bd\u061ce"), "abcde")
  assert.strictEqual(T.plain("x".repeat(500), 10).length, 10)
  assert.strictEqual(T.plain(null), "")
  assert.strictEqual(T.plain("a\nb"), "a b")
  assert.strictEqual(T.plain("a\nb", 10, true), "a\nb")
})

test("noticeText can never read as an option", () => {
  assert.strictEqual(T.noticeText("--exec rm"), "exec rm")
  assert.strictEqual(T.noticeText("  -g x"), "g x")
  assert.strictEqual(T.noticeText("-50% off"), "50% off")
  assert.strictEqual(T.noticeText("Debian <b>"), "Debian b")
})

// --------------------------------------------------------------- numbers

test("bytes, rate and the bar's compact rate", () => {
  assert.strictEqual(T.bytes(0), "0 B")
  assert.strictEqual(T.bytes(1500), "1.5 KB")
  assert.strictEqual(T.bytes(6.1e9), "6.1 GB")
  assert.strictEqual(T.bytes(-1), "0 B")
  assert.strictEqual(T.rate(0), "0 B/s")
  assert.strictEqual(T.rate(30720), "30.7 KB/s")
  assert.strictEqual(T.compactRate(0), "0")
  assert.strictEqual(T.compactRate(512), "512B")
  assert.strictEqual(T.compactRate(850000), "850K")
  assert.strictEqual(T.compactRate(999600), "1.0M")
  assert.strictEqual(T.compactRate(3.42e6), "3.4M")
  assert.strictEqual(T.compactRate(12.4e6), "12M")
  assert.strictEqual(T.compactRate(1.25e9), "1.3G")
  assert.strictEqual(T.compactRate(NaN), "0")
})

test("eta treats qBittorrent's 100 days as never", () => {
  assert.strictEqual(T.eta(250), "4m")
  assert.strictEqual(T.eta(8640000), "")
  assert.strictEqual(T.eta(-1), "")
  assert.strictEqual(T.eta(90061), "1d 1h")
})

test("percent rounds down and never claims done early", () => {
  assert.strictEqual(T.percent(0.9996), "99%")
  assert.strictEqual(T.percent(1), "100%")
  assert.strictEqual(T.percent(0.004), "<1%")
  assert.strictEqual(T.percent(0), "0%")
  assert.strictEqual(T.percent(7), "0%")
})

test("limitText shows only a real limit", () => {
  assert.strictEqual(T.limitText(0), "")
  assert.strictEqual(T.limitText(30720), "limit 30.7 KB/s")
})

// ---------------------------------------------------------------- report

test("cleanReport passes a good report through", () => {
  const r = T.cleanReport(report())
  assert.strictEqual(r.reachable, true)
  assert.strictEqual(r.version, "v5.2.4")
  assert.strictEqual(r.prefs.listenPort, 45406)
  assert.strictEqual(r.transfer.connection, "connected")
  assert.strictEqual(r.torrents.length, 1)
  assert.strictEqual(r.torrents[0].name, "Ubuntu 26.04")
  assert.strictEqual(r.counts.total, 3)
})

test("cleanReport reports a bridge failure as not reachable", () => {
  for (const msg of [null, undefined, "x", [], { ok: false, error: "usage" }]) {
    const r = T.cleanReport(msg)
    assert.strictEqual(r.reachable, false)
    assert.strictEqual(r.problem, "error")
  }
  assert.strictEqual(T.cleanReport({ ok: false, error: "<b>no</b>" }).error, "bno/b")
})

test("cleanReport keeps the reason qBittorrent is away", () => {
  const r = T.cleanReport({ ok: true, reachable: false, running: true, problem: "webui-off", error: "Nothing answers" })
  assert.strictEqual(r.reachable, false)
  assert.strictEqual(r.problem, "webui-off")
  assert.strictEqual(T.cleanReport({ ok: true, reachable: false, running: false, problem: "not-running" }).running, false)
  assert.strictEqual(T.cleanReport({ ok: true, reachable: false, problem: "<script>" }).problem, "error")
})

test("cleanReport drops bad torrents and bounds the lists", () => {
  const list = [torrent({ hash: "nothex" }), torrent({ hash: H2, name: "<img src=http://x/>", progress: 5, dl: -4, eta: 1e12 }),
                torrent({ hash: H3, state: "x y", kind: "evil" }), null, 7]
  for (let i = 0; i < 400; i++) list.push(torrent({ hash: (i.toString(16) + "0".repeat(40)).slice(0, 40) }))
  const r = T.cleanReport(report({ torrents: list, done: [{ hash: "zz" }, { hash: H1, name: "a&b", completed: 1 }] }))
  assert.strictEqual(r.torrents.length, T.MAX_LIST)
  assert.strictEqual(r.torrents[0].hash, H2)
  assert.strictEqual(r.torrents[0].name, "img src=http://x/")
  assert.strictEqual(r.torrents[0].progress, 0)
  assert.strictEqual(r.torrents[0].dl, 0)
  assert.strictEqual(r.torrents[0].eta, -1)
  assert.strictEqual(r.torrents[1].state, "unknown")
  assert.strictEqual(r.torrents[1].kind, "other")
  assert.deepStrictEqual(r.done, [{ hash: H1, name: "ab", completed: 1 }])
})

test("cleanReport rejects odd versions, interfaces and connection states", () => {
  const r = T.cleanReport(report({
    version: "<b>5</b>",
    transfer: { connection: "pwned", dl: Infinity },
    prefs: { listenPort: 70000, iface: "proton0\u202e<x>", ifaceAddress: "not an ip" },
    free: NaN
  }))
  assert.strictEqual(r.version, "")
  assert.strictEqual(r.transfer.connection, "")
  assert.strictEqual(r.transfer.dl, 0)
  assert.strictEqual(r.prefs.listenPort, 0)
  assert.strictEqual(r.prefs.iface, "proton0x")
  assert.strictEqual(r.prefs.ifaceAddress, "")
  assert.strictEqual(r.free, -1)
})

// -------------------------------------------------------------- torrents

test("canStart covers stopped, finished and failed torrents", () => {
  assert.strictEqual(T.canStart(torrent({ kind: "stopped" })), true)
  assert.strictEqual(T.canStart(torrent({ kind: "done" })), true)
  assert.strictEqual(T.canStart(torrent({ kind: "error" })), true)
  assert.strictEqual(T.canStart(torrent({ kind: "seeding" })), false)
  assert.strictEqual(T.canStart(null), false)
})

test("detail says what each kind of torrent is doing", () => {
  assert.strictEqual(T.detail(torrent()), "42% · 3.2 MB/s · 4m left · 12 seeds · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "stalled", state: "stalledDL", dl: 0, seeds: 1 })),
    "42% · waiting for peers · 1 seed · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "downloading", state: "metaDL", dl: 0, eta: 8640000, size: 0 })),
    "42% · getting metadata · 12 seeds")
  assert.strictEqual(T.detail(torrent({ kind: "stopped", state: "stoppedDL", dl: 0 })), "42% · stopped · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "seeding", state: "uploading", progress: 1, up: 120000, ratio: 1.234 })),
    "Sending 120 KB/s · ratio 1.23 · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "seeding", state: "stalledUP", progress: 1, up: 0, ratio: 2 })),
    "Seeding · ratio 2.00 · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "done", state: "stoppedUP", progress: 1, ratio: 0.5 })),
    "Finished · ratio 0.50 · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "error", state: "missingFiles" })), "Files missing · 42% · 6.1 GB")
  assert.strictEqual(T.detail(torrent({ kind: "checking", state: "checkingDL" })), "Checking 42% · 6.1 GB")
})

test("stateLabel knows qBittorrent 4 and 5 names", () => {
  assert.strictEqual(T.stateLabel(torrent({ state: "pausedDL", kind: "stopped" })), "Stopped")
  assert.strictEqual(T.stateLabel(torrent({ state: "stoppedUP", kind: "done" })), "Finished")
  assert.strictEqual(T.stateLabel(torrent({ state: "queuedUP", kind: "seeding" })), "Queued to seed")
  assert.strictEqual(T.stateLabel(torrent({ state: "forcedDL", kind: "downloading" })), "Forced")
})

test("filters split the list the way the buttons say", () => {
  const list = [
    torrent({ hash: H1 }),
    torrent({ hash: H2, kind: "seeding", state: "stalledUP", progress: 1, dl: 0, up: 0 }),
    torrent({ hash: H3, kind: "stopped", state: "stoppedDL", dl: 0, up: 0 }),
    torrent({ hash: "d".repeat(40), kind: "done", state: "stoppedUP", progress: 1, dl: 0, up: 0 }),
    torrent({ hash: "e".repeat(40), kind: "seeding", state: "uploading", progress: 1, dl: 0, up: 5000 })
  ]
  const hashes = f => T.filterRows(list, f).map(t => t.hash[0])
  assert.deepStrictEqual(hashes("active"), ["a", "e"])
  assert.deepStrictEqual(hashes("downloading"), ["a", "c"])
  assert.deepStrictEqual(hashes("seeding"), ["b", "d", "e"])
  assert.deepStrictEqual(hashes("all"), ["a", "b", "c", "d", "e"])
  assert.strictEqual(T.filterRows(list, "all", 2).length, 2)
})

test("filterTotal counts beyond the listed torrents", () => {
  const c = { total: 900, incomplete: 30 }
  assert.strictEqual(T.filterTotal(c, "downloading"), 30)
  assert.strictEqual(T.filterTotal(c, "seeding"), 870)
  assert.strictEqual(T.filterTotal(c, "all"), 900)
  assert.strictEqual(T.filterTotal(c, "active"), -1)
})

test("cleanFilter falls back to active", () => {
  assert.strictEqual(T.cleanFilter("seeding"), "seeding")
  assert.strictEqual(T.cleanFilter("__proto__"), "active")
  assert.strictEqual(T.cleanFilter(undefined), "active")
})

// ---------------------------------------------------------------- wording

test("statusLine", () => {
  assert.strictEqual(T.statusLine(T.cleanReport(report())), "1 downloading · 1 seeding · 1 stopped")
  const all = report({ counts: { total: 4, downloading: 0, seeding: 0, stopped: 4, checking: 0, error: 0, active: 0, incomplete: 2 } })
  assert.strictEqual(T.statusLine(T.cleanReport(all)), "All 4 stopped")
  const none = report({ counts: { total: 0 } })
  assert.strictEqual(T.statusLine(T.cleanReport(none)), "No torrents")
  const err = report({ counts: { total: 2, error: 1, seeding: 1 } })
  assert.strictEqual(T.statusLine(T.cleanReport(err)), "1 error · 1 seeding")
  assert.strictEqual(T.statusLine(T.cleanReport({ ok: true, reachable: false, problem: "webui-off" })), "Web UI is off")
  assert.strictEqual(T.statusLine(T.cleanReport({ ok: true, reachable: false, problem: "not-running" })), "Not running")
})

test("barState follows what qBittorrent is doing", () => {
  const away = T.barState(T.cleanReport(null), true)
  assert.deepStrictEqual([away.glyph, away.text, away.dimmed], [T.GLYPH.magnet, "", true])
  const down = T.barState(T.cleanReport(report()), true)
  assert.deepStrictEqual([down.glyph, down.text, down.dimmed], [T.GLYPH.download, "3.2M", false])
  assert.strictEqual(T.barState(T.cleanReport(report()), false).text, "")
  const stalled = T.barState(T.cleanReport(report({ transfer: { dl: 0, up: 0 } })), true)
  assert.deepStrictEqual([stalled.glyph, stalled.text, stalled.dimmed], [T.GLYPH.download, "", true])
  const seeding = T.barState(T.cleanReport(report({ counts: { total: 1, seeding: 1 }, transfer: { dl: 0, up: 9000 } })), true)
  assert.strictEqual(seeding.glyph, T.GLYPH.upload)
  const idle = T.barState(T.cleanReport(report({ counts: { total: 1, seeding: 1 }, transfer: { dl: 0, up: 0 } })), true)
  assert.deepStrictEqual([idle.glyph, idle.dimmed], [T.GLYPH.magnet, true])
  const broken = T.barState(T.cleanReport(report({ counts: { total: 1, error: 1 } })), true)
  assert.deepStrictEqual([broken.glyph, broken.alert], [T.GLYPH.alert, true])
})

test("tooltip is plain and mentions the VPN port", () => {
  const tip = T.tooltip(T.cleanReport(report()), 45406)
  assert.strictEqual(tip, "qBittorrent · 1 downloading · 1 seeding · 1 stopped\nDown 3.2 MB/s · Up 41.0 KB/s\nPort 45406, matches the VPN")
  assert.ok(T.tooltip(T.cleanReport(report()), 52045).endsWith("Port 45406, the VPN forwards 52045"))
  assert.strictEqual(T.tooltip(T.cleanReport({ ok: true, reachable: false, problem: "webui-off" }), 0), "qBittorrent\nqBittorrent's Web UI is off")
  assert.strictEqual(T.tooltip(T.cleanReport({ ok: true, reachable: false, running: false, problem: "not-running" }), 0),
    "qBittorrent\nqBittorrent is not running\nRight click starts it")
  assert.ok(!/[<>&]/.test(T.tooltip(T.cleanReport(report({ counts: { total: "<b>" } })), 0)))
})

test("portInfo compares the listening port with the VPN's", () => {
  assert.deepStrictEqual(T.portInfo(45406, 45406, true), { value: "45406", sub: "Matches the VPN's forwarded port", alert: false, canSync: false })
  assert.deepStrictEqual(T.portInfo(46611, 45406, false), { value: "46611", sub: "The VPN forwards 45406; click to match", alert: true, canSync: true })
  assert.strictEqual(T.portInfo(46611, 45406, true).alert, false)
  assert.strictEqual(T.portInfo(46611, 0, true).sub, "For incoming connections")
  assert.strictEqual(T.portInfo(0, 0, true).value, "—")
})

test("connectionInfo", () => {
  assert.deepStrictEqual(T.connectionInfo("connected", 312), { value: "Open", sub: "DHT 312 nodes", alert: false })
  assert.strictEqual(T.connectionInfo("firewalled", 0).alert, true)
  assert.strictEqual(T.connectionInfo("disconnected", 0).value, "Offline")
  assert.strictEqual(T.connectionInfo("", 0).value, "—")
})

test("networkInfo warns about any interface only while a VPN is up", () => {
  assert.strictEqual(T.networkInfo("", "", true).alert, true)
  assert.strictEqual(T.networkInfo("", "", false).alert, false)
  const bound = T.networkInfo("proton0", "", true)
  assert.deepStrictEqual([bound.value, bound.vpn, bound.alert], ["proton0", true, false])
  assert.strictEqual(T.networkInfo("wg0", "", false).vpn, true)
  const lan = T.networkInfo("enp4s0", "10.0.0.100", false)
  assert.deepStrictEqual([lan.vpn, lan.sub], [false, "Bound to 10.0.0.100"])
})

// ---------------------------------------------------------------- choices

test("shouldSyncPort moves the port once, then waits before retrying", () => {
  const base = { follow: true, reachable: true, busy: false, listenPort: 46611, vpnPort: 45406, lastPort: 0, lastAt: 0, now: 1e6 }
  assert.strictEqual(T.shouldSyncPort(base), true)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { follow: false })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { reachable: false })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { busy: true })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { listenPort: 45406 })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { vpnPort: 0 })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { vpnPort: 70000 })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { listenPort: 0 })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { lastPort: 45406, lastAt: 1e6 - 60000 })), false)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { lastPort: 45406, lastAt: 1e6 - 130000 })), true)
  assert.strictEqual(T.shouldSyncPort(Object.assign({}, base, { lastPort: 52045, lastAt: 1e6 - 1000 })), true)
  assert.strictEqual(T.shouldSyncPort(null), false)
})

test("newlyDone learns quietly first, then announces each torrent once", () => {
  const first = T.newlyDone([], [{ hash: H1, name: "old" }], false)
  assert.deepStrictEqual(first, { fresh: [], known: [H1] })
  const second = T.newlyDone(first.known, [{ hash: H2, name: "new" }, { hash: H1, name: "old" }], true)
  assert.deepStrictEqual(second.fresh.map(d => d.name), ["new"])
  assert.deepStrictEqual(second.known, [H1, H2])
  assert.deepStrictEqual(T.newlyDone(second.known, [{ hash: H2, name: "new" }], true).fresh, [])
  let known = []
  for (let i = 0; i < T.MAX_KNOWN + 50; i++) known = T.newlyDone(known, [{ hash: String(i) }], true).known
  assert.strictEqual(known.length, T.MAX_KNOWN)
  assert.strictEqual(known[0], "50")
})

test("pollInterval", () => {
  assert.strictEqual(T.pollInterval({ watching: true, reachable: false }), 1500)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: false }), 15000)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: false, problem: "webui-off" }), 15000)
  // Closed is the common case: asked half as often, unless it was just started from the bar.
  assert.strictEqual(T.pollInterval({ watching: false, reachable: false, problem: "not-running" }), 30000)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: false, problem: "not-running", expecting: true }), 2000)
  assert.strictEqual(T.pollInterval({ watching: true, reachable: false, problem: "not-running", expecting: true }), 1500)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: true, downloading: false, expecting: true }), 10000)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: true, downloading: true }), 3000)
  assert.strictEqual(T.pollInterval({ watching: false, reachable: true, downloading: false }), 10000)
})

test("every glyph is a private-use code point", () => {
  for (const key in T.GLYPH) {
    const cp = T.GLYPH[key].codePointAt(0)
    assert.ok(cp >= 0xF0000 && cp <= 0xFFFFF, key)
  }
})

console.log(passed + " tests passed")
