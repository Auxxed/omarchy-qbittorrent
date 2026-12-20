import QtQuick
import Quickshell.Io
import "Torrent.js" as T

// One per shell, shared by the bar widget on every monitor. It reads
// qBittorrent's Web UI through the bridge, runs one action at a time, keeps
// the listening port on the VPN's forwarded port and spots finished
// downloads.
//
// Polled every 1.5 s while a panel is open, every 3 s while something
// downloads and every 10 s otherwise. While qBittorrent is closed it is
// looked for every 30 s (every 2 s for a moment after it was started from
// the bar; every 15 s when its Web UI is the trouble), and the VPN's port is
// not asked for at all: there is nothing to keep it on.
Item {
  id: root

  property var shell: null
  property var manifest: null

  // The bar widget that answers IPC, sends notifications and hands over
  // the two settings below.
  property var owner: null
  property int webuiPort: 8080
  property bool followVpn: true

  readonly property string bridgePath: {
    var url = String(Qt.resolvedUrl("bridge/qbt.py"))
    return url.indexOf("file://") === 0 ? url.slice(7) : url
  }

  // ---------------------------------------------------------------- state

  property bool ready: false
  property var report: T.cleanReport(null)
  property bool watching: false

  property bool busy: false
  property string action: ""
  property string actionTarget: ""
  property string lastError: ""
  property string notice: ""

  // The Proton VPN plugin's forwarded port; 0 while there is none, or no
  // such plugin.
  property int vpnPort: 0
  property int lastSyncPort: 0
  property double lastSyncAt: 0
  property bool autoSync: false

  // Finished torrents already announced (hashes, oldest first).
  property var knownDone: []
  property bool primed: false

  signal completed(var names)
  signal portSynced(int port, bool automatic)
  signal finished(bool ok, string what, string message)

  readonly property int maxReport: 1024 * 1024
  // Outer watchdogs above bridge/qbt.py's 8 s monotonic deadline so a stalled
  // child process can never leave refresh or an action wedged indefinitely.
  readonly property int bridgeTimeoutMs: 12000
  readonly property int killGraceMs: 1500
  readonly property int vpnTimeoutMs: 8000

  function parse(text) {
    var trimmed = String(text || "").replace(/^\s+|\s+$/g, "")
    if (trimmed === "" || trimmed.length > maxReport) return null
    try {
      var msg = JSON.parse(trimmed)
      return msg && typeof msg === "object" && !(msg instanceof Array) ? msg : null
    } catch (e) {
      return null
    }
  }

  function bridge(args) {
    var port = webuiPort >= 1 && webuiPort <= 65535 ? webuiPort : 8080
    return ["/usr/bin/python3", "-I", "-S", root.bridgePath, "--webui-port", String(port)].concat(args)
  }

  // ---------------------------------------------------------------- status

  property string statusBuf: ""
  property bool statusOver: false
  property bool statusAgain: false
  property bool statusTimedOut: false

  function refresh() {
    if (statusProc.running) {
      statusAgain = true
      return
    }
    statusBuf = ""
    statusOver = false
    statusTimedOut = false
    statusProc.command = bridge(["status"])
    statusProc.running = true
    statusWatchdog.restart()
  }

  Timer {
    id: statusWatchdog
    interval: root.bridgeTimeoutMs
    onTriggered: {
      if (!root) return
      if (statusProc.running) {
        root.statusTimedOut = true
        statusProc.signal(15)
        statusKillTimer.restart()
      }
    }
  }

  Timer {
    id: statusKillTimer
    interval: root.killGraceMs
    onTriggered: {
      if (!root) return
      if (statusProc.running) statusProc.signal(9)
    }
  }

  // Set when qBittorrent was just started from the bar, so it is noticed
  // within a couple of seconds instead of at the next slow look.
  property bool expecting: false

  function expectStart() {
    expecting = true
    expectTimer.restart()
    refresh()
  }

  Timer {
    id: expectTimer
    interval: 45000
    onTriggered: if (root) root.expecting = false
  }

  function applyReport(msg) {
    var r = T.cleanReport(msg)
    if (r.reachable) expecting = false
    // The VPN's port is not asked for while qBittorrent is away, so the last
    // answer may be hours old by the time it is back: forget it.
    else vpnPort = 0
    if (r.reachable) {
      var seen = T.newlyDone(knownDone, r.done, primed)
      knownDone = seen.known
      primed = true
      if (seen.fresh.length > 0) {
        var names = []
        for (var i = 0; i < seen.fresh.length; i++) names.push(seen.fresh[i].name)
        completed(names)
      }
    }
    report = r
    ready = true
    maybeSyncPort()
  }

  Process {
    id: statusProc
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) {
        if (!root || root.statusOver) return
        if (root.statusBuf.length + chunk.length > root.maxReport) {
          root.statusOver = true
          root.statusBuf = ""
          statusProc.signal(15)
          statusKillTimer.restart()
          return
        }
        root.statusBuf += chunk
      }
    }
    onExited: function(exitCode) {
      if (!root) return
      statusWatchdog.stop()
      statusKillTimer.stop()
      var timedOut = root.statusTimedOut
      root.statusTimedOut = false
      var msg = timedOut
        ? { ok: true, reachable: false, running: true, problem: "timeout", error: "qBittorrent did not answer in time." }
        : (root.statusOver ? null : root.parse(root.statusBuf))
      root.statusBuf = ""
      root.applyReport(msg)
      var again = root.statusAgain
      root.statusAgain = false
      if (!timedOut && again) root.refresh()
    }
  }

  // --------------------------------------------------------------- actions

  property string actionBuf: ""
  property bool actionTimedOut: false

  function finishAction(ok, kind, text, msg, timedOut) {
    root.actionBuf = ""
    root.busy = false
    root.action = ""
    root.actionTarget = ""
    if (ok) root.notice = text
    else root.lastError = text
    if (ok && kind === "listen-port") root.portSynced(Math.round(Number(msg.port)) || 0, root.autoSync)
    root.finished(ok, kind, text)
    if (!timedOut) root.refresh()
  }

  function start(kind, args, target) {
    if (busy || actionProc.running) return false
    busy = true
    action = kind
    actionTarget = target || ""
    lastError = ""
    notice = ""
    actionBuf = ""
    actionTimedOut = false
    actionProc.command = bridge(args)
    actionProc.running = true
    actionWatchdog.restart()
    return true
  }

  Timer {
    id: actionWatchdog
    interval: root.bridgeTimeoutMs
    onTriggered: {
      if (!root) return
      if (actionProc.running) {
        root.actionTimedOut = true
        actionProc.signal(15)
        actionKillTimer.restart()
      } else if (root.busy) {
        var kind = root.action
        root.actionTimedOut = false
        root.finishAction(false, kind, "qBittorrent did not answer in time.", null, true)
      }
    }
  }

  Timer {
    id: actionKillTimer
    interval: root.killGraceMs
    onTriggered: {
      if (!root) return
      if (actionProc.running) actionProc.signal(9)
    }
  }

  function startTorrent(hash) {
    return T.HASH_RE.test(String(hash)) ? start("start", ["start", String(hash)], String(hash)) : false
  }
  function stopTorrent(hash) {
    return T.HASH_RE.test(String(hash)) ? start("stop", ["stop", String(hash)], String(hash)) : false
  }
  function startAll() { return start("start", ["start", "all"], "all") }
  function stopAll() { return start("stop", ["stop", "all"], "all") }
  function reannounce() { return start("reannounce", ["reannounce"], "") }

  function setListenPort(port, automatic) {
    var p = Math.round(Number(port))
    if (!(p >= 1 && p <= 65535)) return false
    lastSyncPort = p
    lastSyncAt = Date.now()
    autoSync = automatic === true
    return start("listen-port", ["listen-port", String(p)], "")
  }

  function matchVpnPort() { return vpnPort > 0 ? setListenPort(vpnPort, false) : false }

  Process {
    id: actionProc
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) {
        if (root && root.actionBuf.length + chunk.length <= 65536) root.actionBuf += chunk
      }
    }
    onExited: function(exitCode) {
      if (!root) return
      actionWatchdog.stop()
      actionKillTimer.stop()
      var timedOut = root.actionTimedOut
      root.actionTimedOut = false
      var msg = timedOut ? null : root.parse(root.actionBuf)
      var kind = root.action
      var ok = !timedOut && !!msg && msg.ok === true
      var text = timedOut
        ? "qBittorrent did not answer in time."
        : (msg ? T.plain(ok ? msg.message : msg.error, 300) : "The bridge stopped unexpectedly")
      root.finishAction(ok, kind, text, msg, timedOut)
    }
  }

  Timer {
    interval: 5000
    running: root.notice !== ""
    onTriggered: if (root) root.notice = ""
  }

  // ------------------------------------------------------------- VPN port
  //
  // The Proton VPN plugin keeps the forwarded port's lease and answers
  // `omarchy-shell vpn port` with it (nothing while there is none). One
  // plugin cannot read another's service, so it is asked over IPC. Only the
  // answer comes on stdout; "no such target" and the like go to stderr,
  // which is never read. (-q would silence the answer too.)

  property string vpnBuf: ""

  function checkVpn() {
    if (vpnProc.running) return
    vpnBuf = ""
    vpnProc.running = true
    vpnWatchdog.restart()
  }

  Timer {
    id: vpnWatchdog
    interval: root.vpnTimeoutMs
    onTriggered: {
      if (!root) return
      if (vpnProc.running) {
        vpnProc.signal(15)
        vpnKillTimer.restart()
      }
    }
  }

  Timer {
    id: vpnKillTimer
    interval: root.killGraceMs
    onTriggered: {
      if (!root) return
      if (vpnProc.running) vpnProc.signal(9)
    }
  }

  function maybeSyncPort() {
    var go = T.shouldSyncPort({
      follow: followVpn,
      reachable: report.reachable,
      busy: busy,
      listenPort: report.prefs.listenPort,
      vpnPort: vpnPort,
      lastPort: lastSyncPort,
      lastAt: lastSyncAt,
      now: Date.now()
    })
    if (go) setListenPort(vpnPort, true)
  }

  Process {
    id: vpnProc
    command: ["/usr/bin/omarchy-shell", "vpn", "port"]
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) {
        if (!root) return
        if (root.vpnBuf.length + chunk.length <= 64) root.vpnBuf += chunk
        else root.vpnBuf = "x"
      }
    }
    onExited: function(exitCode) {
      if (!root) return
      vpnWatchdog.stop()
      vpnKillTimer.stop()
      var s = root.vpnBuf.replace(/\s+/g, "")
      root.vpnBuf = ""
      var p = /^[1-9][0-9]{0,4}$/.test(s) ? Number(s) : 0
      root.vpnPort = p <= 65535 ? p : 0
      root.maybeSyncPort()
    }
  }

  // Only while qBittorrent answers: each ask starts omarchy-shell, and a
  // closed qBittorrent has no port to move. It fires at once when
  // qBittorrent comes back.
  Timer {
    id: vpnTimer
    interval: 15000
    running: root.report.reachable && (root.followVpn || root.watching)
    repeat: true
    triggeredOnStart: true
    onTriggered: if (root) root.checkVpn()
  }

  // ---------------------------------------------------------------- timers

  readonly property int pollMs: T.pollInterval({
    watching: watching,
    reachable: report.reachable,
    problem: report.problem,
    expecting: expecting,
    downloading: report.counts.downloading > 0 || report.transfer.dl > 0
  })

  Timer {
    id: pollTimer
    interval: root.pollMs
    running: true
    repeat: true
    onTriggered: if (root) root.refresh()
  }

  onWatchingChanged: if (watching) {
    refresh()
    if (report.reachable) checkVpn()
  }
  onWebuiPortChanged: refresh()
  onFollowVpnChanged: if (followVpn && report.reachable) checkVpn()

  Component.onCompleted: refresh()
  Component.onDestruction: {
    expectTimer.stop()
    vpnTimer.stop()
    pollTimer.stop()
    statusWatchdog.stop()
    statusKillTimer.stop()
    actionWatchdog.stop()
    actionKillTimer.stop()
    vpnWatchdog.stop()
    vpnKillTimer.stop()
    if (statusProc.running) statusProc.signal(15)
    if (actionProc.running) actionProc.signal(15)
    if (vpnProc.running) vpnProc.signal(15)
  }
}
