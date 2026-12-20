import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Torrent.js" as T

// qBittorrent in the bar, through its Web UI on 127.0.0.1. The glyph shows
// what the client is doing, with the download speed beside it; left click
// opens the panel, right click brings up qBittorrent. The panel has the
// speeds and limits, the listening port beside the VPN's forwarded one, the
// network it is bound to, and the torrents with stop and start.
Panel {
  id: root
  moduleName: "auxxed.qbittorrent"
  // One IPC handler for all bars, registered by the leader below.
  ipcTarget: ""
  manageIpc: false

  readonly property var service: (bar && bar.shell && typeof bar.shell.serviceFor === "function")
    ? bar.shell.serviceFor(moduleName) : null
  readonly property bool leader: service ? service.owner === root : false

  function claim() {
    if (service && !service.owner) service.owner = root
  }

  readonly property color fg: bar ? bar.foreground : Commons.Color.foreground
  readonly property color dim: Qt.darker(fg, 1.45)
  readonly property color faint: Qt.darker(fg, 2.2)
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // -------------------------------------------------------------- settings

  readonly property bool showSpeed: setting("showSpeed", true) !== false
  readonly property bool notifyDone: setting("notify", true) !== false
  readonly property bool followVpn: setting("followVpn", true) !== false
  readonly property int webuiPort: {
    var p = Math.round(Number(setting("webuiPort", 8080)))
    return p >= 1 && p <= 65535 ? p : 8080
  }
  readonly property string filter: T.cleanFilter(setting("filter", "active"))

  function persist(values) {
    var entry = { id: moduleName }
    var src = settings || {}
    for (var key in src) if (key !== "id") entry[key] = src[key]
    for (var name in values) entry[name] = values[name]
    settings = entry
    if (bar && bar.shell && typeof bar.shell.updateEntryInline === "function")
      bar.shell.updateEntryInline(moduleName, entry)
  }

  // The service runs on the leader's copy of the settings.
  function pushSettings() {
    if (!leader || !service) return
    service.webuiPort = webuiPort
    service.followVpn = followVpn
  }

  onLeaderChanged: pushSettings()
  onWebuiPortChanged: pushSettings()
  onFollowVpnChanged: pushSettings()

  // ----------------------------------------------------------------- state

  readonly property var r: service && service.report ? service.report : T.cleanReport(null)
  readonly property bool ready: service ? service.ready === true : false
  readonly property bool reachable: r.reachable === true
  readonly property bool busy: service ? service.busy === true : false
  readonly property int vpnPort: service ? service.vpnPort : 0

  readonly property var look: T.barState(r, showSpeed)
  readonly property string barText: look.glyph + (look.text !== "" && !(bar && bar.vertical) ? " " + look.text : "")
  readonly property string tooltip: ready ? T.tooltip(r, vpnPort) : "qBittorrent"
  readonly property string statusLine: !ready ? "Starting" : T.statusLine(r)

  readonly property var port: T.portInfo(r.prefs.listenPort, vpnPort, followVpn)
  readonly property var conn: T.connectionInfo(r.transfer.connection, r.transfer.dht)
  readonly property var net: T.networkInfo(r.prefs.iface, r.prefs.ifaceAddress, vpnPort > 0)
  readonly property bool anyRunning: r.counts.total > r.counts.stopped

  readonly property var rows: T.filterRows(r.torrents, filter, T.MAX_SHOWN)
  readonly property int filterTotal: T.filterTotal(r.counts, filter)
  readonly property int hidden: filterTotal > rows.length ? filterTotal - rows.length : 0

  // ---------------------------------------------------------------- actions

  function toggleTorrent(t) {
    if (!service || busy || !t) return
    if (T.canStart(t)) service.startTorrent(t.hash)
    else service.stopTorrent(t.hash)
  }

  function toggleAll() {
    if (!service || busy || !reachable || r.counts.total === 0) return
    if (anyRunning) service.stopAll()
    else service.startAll()
  }

  function reannounce() {
    if (service && !busy && reachable) service.reannounce()
  }

  // A second qbittorrent hands over to the running one, which shows its
  // window; with none running it starts.
  function openApp() {
    Quickshell.execDetached(["/usr/bin/uwsm-app", "--", "qbittorrent"])
    // Starting it: look for it every couple of seconds, not at the next slow poll.
    if (service && !reachable && typeof service.expectStart === "function") service.expectStart()
    close()
  }

  function setFilter(value) {
    var f = T.cleanFilter(value)
    if (f !== filter) persist({ filter: f })
    cursorIndex = -1
  }

  function cycleFilter(step) {
    var at = 0
    for (var i = 0; i < T.FILTERS.length; i++) if (T.FILTERS[i].value === filter) at = i
    setFilter(T.FILTERS[(at + step + T.FILTERS.length) % T.FILTERS.length].value)
  }

  property string toast: ""
  function say(text) {
    toast = T.plain(text, 120)
    toastTimer.restart()
  }

  function copy(text, what) {
    var s = String(text || "")
    if (s === "" || s.length > 64) return
    Quickshell.execDetached(["/usr/bin/wl-copy", "--", s])
    say(what + " copied")
  }

  Timer {
    id: toastTimer
    interval: 2500
    onTriggered: if (root) root.toast = ""
  }

  // --------------------------------------------------------------- keyboard

  property int cursorIndex: -1
  property bool keyboardNav: false
  property bool settingsOpen: false

  function moveCursor(delta) {
    if (rows.length === 0) return
    keyboardNav = true
    if (cursorIndex < 0) cursorIndex = delta > 0 ? 0 : rows.length - 1
    else cursorIndex = Math.max(0, Math.min(rows.length - 1, cursorIndex + delta))
  }

  function scrollIntoView(item) {
    if (!panelFlick || !item) return
    Qt.callLater(function() {
      if (!item || !panelFlick) return
      var margin = Style.space(8)
      var top = item.mapToItem(panelFlick.contentItem, 0, 0).y
      var bottom = top + item.height
      var maxY = Math.max(0, panelFlick.contentHeight - panelFlick.height)
      if (top < panelFlick.contentY + margin) panelFlick.contentY = Math.max(0, top - margin)
      else if (bottom > panelFlick.contentY + panelFlick.height - margin)
        panelFlick.contentY = Math.min(maxY, bottom + margin - panelFlick.height)
    })
  }

  onRowsChanged: if (cursorIndex >= rows.length) cursorIndex = rows.length - 1

  // ------------------------------------------------------ shell plumbing

  // The shell's own summon/hide/toggle pick the focused monitor's copy.
  function viaShell(action) {
    var sh = bar ? bar.shell : null
    if (!sh || typeof sh[action] !== "function") return false
    if (action === "hide") sh.hide(moduleName)
    else sh[action](moduleName, "{}")
    return true
  }

  function sendNotice(headline, body, glyph) {
    Quickshell.execDetached([
      "/usr/bin/omarchy-notification-send",
      "-g", glyph,
      "-u", "normal",
      T.noticeText(headline, 80),
      T.noticeText(body, 240)
    ])
  }

  onServiceChanged: {
    claim()
    pushSettings()
  }
  onOpenedChanged: {
    if (service) service.watching = opened
    if (opened) {
      keyboardNav = false
      cursorIndex = -1
      if (panelFlick) panelFlick.contentY = 0
      Qt.callLater(function() { if (root && root.opened && keyCatcher) keyCatcher.forceActiveFocus() })
    }
  }
  Component.onCompleted: {
    claim()
    pushSettings()
  }
  Component.onDestruction: {
    if (!service) return
    if (opened) service.watching = false
    if (service.owner === root) service.owner = null
  }

  Connections {
    target: root.service
    ignoreUnknownSignals: true
    // Deferred so a leader leaving during shell teardown never builds a new
    // IpcHandler mid-destruction.
    function onOwnerChanged() { Qt.callLater(function() { if (root) root.claim() }) }
    function onCompleted(names) {
      if (!root.leader || !root.notifyDone || !names || names.length === 0) return
      if (names.length === 1) {
        root.sendNotice("Download finished", names[0], T.GLYPH.done)
        return
      }
      var shown = names.slice(0, 3).join(", ")
      root.sendNotice(names.length + " downloads finished", shown + (names.length > 3 ? ", and more" : ""), T.GLYPH.done)
    }
    function onPortSynced(port, automatic) {
      if (root.opened) root.say("Listening on port " + port)
      if (root.leader && automatic && !root.service.watching)
        root.sendNotice("qBittorrent follows the VPN", "Listening on port " + port + ", the port the VPN forwards. The trackers were told.", T.GLYPH.announce)
    }
    // A failed sync in the background would otherwise go unseen.
    function onFinished(ok, what, message) {
      if (!root.leader || ok || root.service.watching || what !== "listen-port") return
      root.sendNotice("qBittorrent kept its port", message, T.GLYPH.alert)
    }
  }

  Loader {
    active: root.leader
    sourceComponent: IpcHandler {
      target: "qbittorrent"

      // The leader answers IPC, but the panel belongs on the monitor you're
      // looking at: the bar knows which copy that is.
      function open(): void { if (!root.viaShell("summon")) root.open() }
      function close(): void { if (!root.viaShell("hide")) root.close() }
      function toggle(): void { if (!root.viaShell("toggle")) root.toggle() }
      function status(): string {
        return JSON.stringify({
          reachable: root.reachable,
          problem: root.r.problem,
          version: root.r.version,
          downloading: root.r.counts.downloading,
          seeding: root.r.counts.seeding,
          stopped: root.r.counts.stopped,
          errors: root.r.counts.error,
          total: root.r.counts.total,
          down: root.r.transfer.dl,
          up: root.r.transfer.up,
          connection: root.r.transfer.connection,
          listenPort: root.r.prefs.listenPort,
          vpnPort: root.vpnPort,
          followVpn: root.followVpn,
          iface: root.r.prefs.iface
        })
      }
    }
  }

  // ------------------------------------------------------------- bar button

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.barText
    tooltipText: root.tooltip
    useActiveColor: true
    active: root.look.alert
    dimmed: root.look.dimmed
    onPressed: function(b) {
      if (b === Qt.RightButton) root.openApp()
      else root.toggle()
    }
  }

  // ------------------------------------------------------------------ panel

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(400))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(660))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      blocked: portField.field.activeFocus
      onMoveRequested: function(dx, dy) {
        if (dy !== 0) root.moveCursor(dy)
        else if (dx !== 0) root.cycleFilter(dx > 0 ? 1 : -1)
      }
      onActivateRequested: if (root.keyboardNav && root.cursorIndex >= 0) root.toggleTorrent(root.rows[root.cursorIndex])
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onTextKey: function(t) {
        var k = t.toLowerCase()
        if (k === "p") root.toggleAll()
        else if (k === "o") root.openApp()
        else if (k === "r") root.reannounce()
        else if (k === "f") root.cycleFilter(1)
        else if (k === "m" && root.port.canSync && root.service && !root.busy) root.service.matchVpnPort()
      }

      Flickable {
        id: panelFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: contentHeight > height
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
          id: column
          width: panelFlick.width
          spacing: Style.space(14)

          // ---------------------------------------------------------- hero
          Item {
            width: parent.width
            implicitHeight: Math.max(heroIcon.implicitHeight, heroLabels.implicitHeight, allSwitch.implicitHeight)

            Text {
              id: heroIcon
              textFormat: Text.PlainText
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              text: root.look.glyph
              color: root.look.alert ? root.urgent : (root.reachable && !root.look.dimmed ? Commons.Color.accent : root.fg)
              opacity: root.reachable ? 1 : 0.45
              font.family: root.fontFamily
              font.pixelSize: Style.font.display + Style.space(4)
              Behavior on color { ColorAnimation { duration: Style.duration(180) } }
            }

            ToggleSwitch {
              id: allSwitch
              visible: root.reachable && root.r.counts.total > 0
              checked: root.anyRunning
              busy: root.busy && root.service && root.service.actionTarget === "all"
              foreground: root.fg
              accent: Commons.Color.accent
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              onToggled: root.toggleAll()

              PanelToolTip {
                visible: allSwitch.containsMouse
                text: root.anyRunning ? "Stop every torrent (P)" : "Start every torrent (P)"
                fontFamily: root.fontFamily
              }
            }

            Column {
              id: heroLabels
              anchors.left: heroIcon.right
              anchors.leftMargin: Style.space(14)
              anchors.right: allSwitch.visible ? allSwitch.left : parent.right
              anchors.rightMargin: Style.space(12)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(3)

              Row {
                width: parent.width
                spacing: Style.space(8)

                Text {
                  textFormat: Text.PlainText
                  text: "qBittorrent"
                  color: root.fg
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.title
                  font.bold: true
                  anchors.verticalCenter: parent.verticalCenter
                }

                Rectangle {
                  id: pill
                  visible: root.reachable && root.r.version !== ""
                  width: pillText.implicitWidth + Style.space(10)
                  height: pillText.implicitHeight + Style.space(4)
                  radius: Style.cornerRadius
                  color: "transparent"
                  border.width: 1
                  border.color: root.faint
                  anchors.verticalCenter: parent.verticalCenter

                  Text {
                    id: pillText
                    textFormat: Text.PlainText
                    anchors.centerIn: parent
                    text: root.r.version
                    color: root.dim
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                  }
                }
              }

              Text {
                textFormat: Text.PlainText
                width: parent.width
                text: root.statusLine.toUpperCase()
                // A closed qBittorrent is not a fault; a Web UI that refuses is.
                color: root.look.alert || (root.ready && !root.reachable && root.r.problem !== "not-running")
                  ? root.urgent : root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                font.letterSpacing: 1.1
                elide: Text.ElideRight
              }
            }
          }

          // ------------------------------------------------ messages
          Text {
            textFormat: Text.PlainText
            readonly property string message: root.service ? String(root.service.lastError || "") : ""
            visible: message !== "" && !root.busy
            width: parent.width
            wrapMode: Text.WordWrap
            text: message
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
          }

          Text {
            textFormat: Text.PlainText
            readonly property string message: root.toast !== "" ? root.toast
              : (root.service && !root.busy ? String(root.service.notice || "") : "")
            visible: message !== ""
            width: parent.width
            wrapMode: Text.WordWrap
            text: message
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
          }

          // qBittorrent away, or its Web UI off: one card with the way forward.
          Rectangle {
            visible: root.ready && !root.reachable
            width: parent.width
            height: setupColumn.implicitHeight + Style.space(24)
            radius: Style.cornerRadius
            color: "transparent"
            border.width: 1
            border.color: root.faint

            Column {
              id: setupColumn
              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.margins: Style.space(12)
              spacing: Style.space(10)

              Text {
                textFormat: Text.PlainText
                width: parent.width
                wrapMode: Text.WordWrap
                text: {
                  var p = root.r.problem
                  if (p === "not-running") return "qBittorrent is not running."
                  if (p === "webui-off")
                    return "qBittorrent runs, but its Web UI is off, and the bar reads qBittorrent through it."
                  if (p === "auth")
                    return root.r.error !== "" ? root.r.error : "qBittorrent's Web UI requires authentication."
                  return root.r.error !== "" ? root.r.error : "qBittorrent's Web UI did not answer."
                }
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }

              Text {
                textFormat: Text.PlainText
                visible: root.r.problem === "webui-off" || root.r.problem === "auth"
                width: parent.width
                wrapMode: Text.WordWrap
                text: root.r.problem === "auth"
                  ? "Save QBT_USERNAME and QBT_PASSWORD in ~/.config/omarchy/qbittorrent.env with mode 0600 (chmod 600), and keep Web UI authentication enabled."
                  : "In qBittorrent: Tools, Options, Web UI. Tick \"Web User Interface\", set the IP address to 127.0.0.1 and the port to "
                    + root.webuiPort + ", set a username and password, and save them in ~/.config/omarchy/qbittorrent.env (chmod 600)."
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }

              Row {
                spacing: Style.space(8)

                Button {
                  text: root.r.problem === "not-running" ? "Start qBittorrent" : "Open qBittorrent"
                  iconText: root.r.problem === "not-running" ? T.GLYPH.power : T.GLYPH.open
                  bordered: true
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  onClicked: root.openApp()
                }

                Button {
                  text: "Try again"
                  bordered: true
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  onClicked: if (root.service) root.service.refresh()
                }
              }
            }
          }

          // ----------------------------------------------- transfer
          Grid {
            id: stats
            visible: root.reachable
            width: parent.width
            columns: 2
            columnSpacing: Style.space(12)
            rowSpacing: Style.space(10)
            readonly property real cell: (width - columnSpacing) / 2

            Stat {
              caption: "DOWN"
              value: T.rate(root.r.transfer.dl)
              sub: [T.limitText(root.r.transfer.dlLimit), T.bytes(root.r.transfer.dlTotal) + " this session"]
                .filter(function(s) { return s !== "" }).join(" · ")
            }
            Stat {
              caption: "UP"
              value: T.rate(root.r.transfer.up)
              sub: [T.limitText(root.r.transfer.upLimit), T.bytes(root.r.transfer.upTotal) + " this session"]
                .filter(function(s) { return s !== "" }).join(" · ")
            }
            Stat {
              caption: "PORT"
              value: root.port.value
              sub: root.port.sub
              alert: root.port.alert
              hint: root.port.canSync ? "Click to listen on the VPN's port (M)" : (root.r.prefs.listenPort > 0 ? "Click to copy" : "")
              onActivated: {
                if (root.port.canSync && root.service && !root.busy) root.service.matchVpnPort()
                else if (root.r.prefs.listenPort > 0) root.copy(String(root.r.prefs.listenPort), "Port")
              }
            }
            Stat {
              caption: "CONNECTION"
              value: root.conn.value
              sub: root.conn.sub
              alert: root.conn.alert
            }
            Stat {
              caption: "NETWORK"
              value: root.net.value
              sub: root.net.sub
              alert: root.net.alert
            }
            Stat {
              caption: "DISK"
              value: root.r.free >= 0 ? T.bytes(root.r.free) + " free" : "—"
              sub: root.r.free >= 0 ? "Where downloads land" : ""
            }
          }

          Row {
            visible: root.reachable
            spacing: Style.space(8)

            Button {
              text: "Reannounce"
              iconText: T.GLYPH.announce
              tooltipText: "Ask every tracker for peers again (R)"
              bordered: true
              foreground: root.fg
              fontFamily: root.fontFamily
              enabled: !root.busy && root.r.counts.total > 0
              onClicked: root.reannounce()
            }

            Button {
              text: "Open qBittorrent"
              iconText: T.GLYPH.open
              tooltipText: "Bring up qBittorrent's window (O)"
              bordered: true
              foreground: root.fg
              fontFamily: root.fontFamily
              onClicked: root.openApp()
            }
          }

          // ------------------------------------------------ torrents
          PanelSeparator {
            visible: root.reachable
            foreground: root.fg
          }

          Column {
            visible: root.reachable
            width: parent.width
            spacing: Style.space(10)

            PanelSectionHeader {
              text: "TORRENTS"
              foreground: root.fg
              fontFamily: root.fontFamily
            }

            ButtonGroup {
              options: T.FILTERS
              value: root.filter
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              focusable: false
              onChanged: function(value) { root.setFilter(value) }
            }

            Text {
              textFormat: Text.PlainText
              visible: root.rows.length === 0
              width: parent.width
              wrapMode: Text.WordWrap
              text: root.r.counts.total === 0 ? "No torrents in qBittorrent."
                : (root.filter === "active" ? "Nothing is moving right now." : "Nothing here.")
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }

            Column {
              width: parent.width
              spacing: Style.space(2)

              Repeater {
                model: root.rows
                TorrentRow {
                  required property var modelData
                  required property int index
                  width: parent.width
                  t: modelData
                  navIndex: index
                }
              }
            }

            Text {
              textFormat: Text.PlainText
              visible: root.hidden > 0
              width: parent.width
              text: root.hidden + " more in qBittorrent"
              color: root.faint
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          // ------------------------------------------------- settings
          PanelSeparator {
            visible: root.ready
            foreground: root.fg
          }

          Column {
            visible: root.ready
            width: parent.width
            spacing: Style.space(10)

            Item {
              width: parent.width
              implicitHeight: settingsHeader.implicitHeight

              PanelSectionHeader {
                id: settingsHeader
                text: "SETTINGS"
                foreground: root.fg
                fontFamily: root.fontFamily
              }

              Text {
                textFormat: Text.PlainText
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: root.settingsOpen ? "\u{F0143}" : "\u{F0140}"
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.icon
              }

              MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                  root.settingsOpen = !root.settingsOpen
                  if (root.settingsOpen) root.scrollIntoView(settingsHeader)
                }
              }
            }

            Column {
              visible: root.settingsOpen
              width: parent.width
              spacing: Style.space(10)

              OptionToggle {
                label: "Follow the VPN's port"
                description: "Keep the listening port on the port the Proton VPN plugin forwards, and tell the trackers"
                checked: root.followVpn
                onClicked: root.persist({ followVpn: !root.followVpn })
              }

              OptionToggle {
                label: "Tell me when downloads finish"
                description: "A notification for each finished torrent"
                checked: root.notifyDone
                onClicked: root.persist({ notify: !root.notifyDone })
              }

              OptionToggle {
                label: "Speed in the bar"
                description: "The download speed beside the glyph while something downloads"
                checked: root.showSpeed
                onClicked: root.persist({ showSpeed: !root.showSpeed })
              }

              NumberField {
                id: portField
                width: parent.width
                label: "Web UI port"
                value: root.webuiPort
                from: 1
                to: 65535
                foreground: root.fg
                accent: Commons.Color.accent
                fontFamily: root.fontFamily
                onModified: function(value) { if (value >= 1 && value <= 65535) root.persist({ webuiPort: value }) }
              }
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              elide: Text.ElideMiddle
              text: "Web UI at 127.0.0.1:" + root.webuiPort + " · auth via ~/.config/omarchy/qbittorrent.env"
              color: root.faint
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }
      }
    }
  }

  // ------------------------------------------------------------- components

  component Stat: Item {
    id: stat
    property string caption: ""
    property string value: ""
    property string sub: ""
    property string hint: ""
    property bool alert: false
    signal activated()

    width: stats.cell
    implicitHeight: statColumn.implicitHeight

    Column {
      id: statColumn
      width: parent.width
      spacing: Style.space(2)

      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: stat.caption
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
        font.letterSpacing: 1.1
      }

      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: stat.value
        color: stat.alert ? root.urgent : root.fg
        font.family: root.fontFamily
        font.pixelSize: Style.font.subtitle
        elide: Text.ElideRight
      }

      Text {
        textFormat: Text.PlainText
        visible: stat.sub !== ""
        width: parent.width
        text: stat.sub
        color: stat.alert ? root.urgent : root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
        maximumLineCount: 3
        elide: Text.ElideRight
      }
    }

    MouseArea {
      id: statMouse
      anchors.fill: parent
      hoverEnabled: stat.hint !== ""
      cursorShape: stat.hint.indexOf("Click") === 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: stat.activated()
    }

    PanelToolTip {
      visible: statMouse.containsMouse && stat.hint !== ""
      text: stat.hint
      fontFamily: root.fontFamily
    }
  }

  component OptionToggle: Toggle {
    width: parent ? parent.width : implicitWidth
    foreground: root.fg
    accent: Commons.Color.accent
    fontFamily: root.fontFamily
    titleSize: Style.font.body
  }

  component TorrentRow: CursorSurface {
    id: rowItem
    property var t: null
    property int navIndex: -1
    readonly property bool pending: root.busy && !!root.service && !!t
      && (root.service.actionTarget === t.hash || root.service.actionTarget === "all")
    readonly property color tone: !t ? root.dim
      : (t.kind === "error" ? root.urgent : (t.kind === "downloading" && t.dl > 0 ? Commons.Color.accent : root.dim))

    hasCursor: root.keyboardNav && root.cursorIndex === navIndex
    foreground: root.fg
    implicitHeight: rowColumn.implicitHeight + Style.space(12)
    opacity: pending ? 0.5 : 1
    onHasCursorChanged: if (hasCursor) root.scrollIntoView(rowItem)

    MouseArea {
      id: rowMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: root.busy ? Qt.ArrowCursor : Qt.PointingHandCursor
      onEntered: {
        root.keyboardNav = true
        root.cursorIndex = rowItem.navIndex
      }
      onClicked: root.toggleTorrent(rowItem.t)
    }

    Text {
      id: rowGlyph
      textFormat: Text.PlainText
      anchors.left: parent.left
      anchors.leftMargin: Style.space(8)
      anchors.top: rowColumn.top
      width: Style.space(20)
      horizontalAlignment: Text.AlignHCenter
      text: rowItem.t ? T.kindGlyph(rowItem.t.kind) : ""
      color: rowItem.tone
      font.family: root.fontFamily
      font.pixelSize: Style.font.icon
    }

    Text {
      id: rowAction
      textFormat: Text.PlainText
      anchors.right: parent.right
      anchors.rightMargin: Style.space(8)
      anchors.verticalCenter: parent.verticalCenter
      visible: rowItem.hasCursor
      text: T.canStart(rowItem.t) ? T.GLYPH.play : T.GLYPH.pause
      color: root.fg
      font.family: root.fontFamily
      font.pixelSize: Style.font.icon
    }

    PanelToolTip {
      visible: rowMouse.containsMouse && rowItem.t !== null
      text: T.canStart(rowItem.t) ? "Click to start" : "Click to stop"
      fontFamily: root.fontFamily
    }

    Column {
      id: rowColumn
      anchors.left: rowGlyph.right
      anchors.leftMargin: Style.space(8)
      anchors.right: parent.right
      anchors.rightMargin: Style.space(34)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(4)

      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: rowItem.t ? rowItem.t.name : ""
        color: root.fg
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
        elide: Text.ElideRight
      }

      // Progress while there is something left to fetch.
      Rectangle {
        visible: !!rowItem.t && rowItem.t.progress < 1
        width: parent.width
        height: Style.space(3)
        radius: height / 2
        color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.12)

        Rectangle {
          width: rowItem.t ? Math.max(height, parent.width * rowItem.t.progress) : 0
          height: parent.height
          radius: parent.radius
          color: rowItem.tone
          Behavior on width { NumberAnimation { duration: Style.duration(260); easing.type: Easing.OutCubic } }
        }
      }

      Text {
        textFormat: Text.PlainText
        width: parent.width
        text: T.detail(rowItem.t)
        color: rowItem.t && rowItem.t.kind === "error" ? root.urgent : root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        elide: Text.ElideRight
      }
    }
  }
}
