import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui
import "Model.js" as Model

// The unread marker.
//
// This is not an update indicator and must never become one: it says "there
// are notes you have not read", never "there are updates to install". That is
// `omarchy.system-update`'s job. Hence no badge, no count, and no presence at
// all once the newest recorded changes have been read. Shell startup,
// read-marker changes and explicit IPC refreshes request a check immediately.
// A pacman.log change restarts a one-shot timer to check after the log settles.
BarWidget {
  id: root
  moduleName: "io.github.bvisagie.what-changed"

  readonly property string pluginId: "io.github.bvisagie.what-changed"

  property bool unread: false
  property string sessionLabel: ""
  property string sessionJump: ""
  property bool statusActive: false
  property bool pending: false
  property bool stdoutDone: false
  property bool exitDone: false
  property int exitCode: 0

  readonly property string cli:
    decodeURIComponent(String(Qt.resolvedUrl("bin/what-changed")).replace(/^file:\/\//, ""))

  readonly property string statePath: {
    var base = Quickshell.env("XDG_STATE_HOME")
    if (!base) base = Quickshell.env("HOME") + "/.local/state"
    return base + "/" + root.pluginId + "/last-read"
  }

  visible: root.unread
  implicitWidth: visible ? button.implicitWidth : 0
  implicitHeight: visible ? button.implicitHeight : 0

  function refresh() {
    if (root.statusActive) root.pending = true
    else root.startStatus()
  }

  function startStatus() {
    root.statusActive = true
    root.pending = false
    root.stdoutDone = false
    root.exitDone = false
    statusProc.running = true
  }

  function finishStatus() {
    if (!root.stdoutDone || !root.exitDone) return
    root.applyStatus(root.exitCode === 0 ? statusOutput.text : "")
    // Let Quickshell finish processing the exit before starting the rerun.
    if (root.pending) Qt.callLater(root.startStatus)
    else root.statusActive = false
  }

  function openOverlay() {
    // In-process where the bar handed us the shell facade; a fixed argv
    // fallback otherwise. Never a shell string.
    if (root.bar && root.bar.shell && typeof root.bar.shell.summon === "function")
      root.bar.shell.summon(root.pluginId, "{}")
    else
      Quickshell.execDetached(["omarchy-shell", "shell", "summon", root.pluginId])
  }

  function applyStatus(out) {
    var status = Model.parseStatus(out)
    root.unread = status.ok && status.unread && status.newest !== null
    root.sessionLabel = status.newest ? status.newest.label : ""
    root.sessionJump = status.newest ? Model.sessionVersion(status.newest) : ""
  }

  Component.onCompleted: root.refresh()

  // An explicit check is also available through IPC.
  //   omarchy-shell -q io.github.bvisagie.what-changed refresh
  IpcHandler {
    target: "io.github.bvisagie.what-changed"

    function refresh(): void {
      root.broadcast("refresh")
    }
  }

  Process {
    id: statusProc
    command: [root.cli, "status", "--json"]
    stdout: StdioCollector {
      id: statusOutput
      waitForEnd: true
      onStreamFinished: {
        root.stdoutDone = true
        root.finishStatus()
      }
    }
    onExited: function (code) {
      root.exitCode = code
      root.exitDone = true
      root.finishStatus()
    }
  }

  // Opening the overlay marks the newest session read.
  FileView {
    path: root.statePath
    watchChanges: true
    printErrors: false
    onFileChanged: root.refresh()
    onLoaded: root.refresh()
  }

  FileView {
    path: Quickshell.env("WHAT_CHANGED_PACMAN_LOG") || "/var/log/pacman.log"
    watchChanges: true
    preload: false
    printErrors: false
    onFileChanged: logSettle.restart()
  }

  Timer {
    id: logSettle
    interval: 2000
    repeat: false
    onTriggered: root.refresh()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰌱"
    slotSize: Style.bar.statusSlot
    fontSize: Style.font.caption
    tooltipText: {
      var parts = ["What changed"]
      if (root.sessionLabel) parts.push(root.sessionLabel)
      if (root.sessionJump) parts.push("omarchy " + root.sessionJump)
      return parts.join("  ·  ")
    }
    onPressed: root.openOverlay()
  }
}
