#!/usr/bin/env python3
"""Run the overlay request code in a separate offscreen Quickshell instance.

No installed plugin or desktop configuration is modified. Timers belong only
in this test harness, to force overlapping CLI requests and observe SIGTERM.
"""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'Overlay.qml').read_text()
methods = source[source.index('  // Each launch owns'):source.index('  // ----------------------------------------------------------------- procs')]
process = source[source.index('  Component {\n    id: requestProcess'):source.index('  // ---------------------------------------------------------------- window')]
with tempfile.TemporaryDirectory(prefix='what-changed-runtime-') as temporary:
    work = Path(temporary)
    shutil.copy(ROOT / 'Model.js', work)
    fake_cli = work / 'fake-cli'
    fake_cli.write_text('''#!/usr/bin/env python3
import json, signal, sys, time
kind = sys.argv[1]
sid = sys.argv[2] if len(sys.argv) > 2 else ''
def terminated(*args):
    print('cancelled stdout', flush=True)
    print('cancelled stderr', file=sys.stderr, flush=True)
    sys.exit(23)
signal.signal(signal.SIGTERM, terminated)
if kind == 'cancel-probe':
    print('ready', flush=True)
    time.sleep(3)
    sys.exit(0)
time.sleep(0.6 if sid in ['A','B'] else 0.05)
if kind == 'show':
    print(json.dumps({'session': {'id': sid, 'omarchy': {}}, 'groups': [{'id': sid, 'items': []}], 'currentRebootRequest': 'pending'}))
elif kind == 'notes':
    print(json.dumps({'status': 'ok', 'releases': [{'tag': sid, 'body': 'Notes for ' + sid}]}))
elif kind == 'compare-url':
    print('https://github.com/omacom/omarchy/compare/v4.0.3...v4.0.4')
''')
    fake_cli.chmod(0o755)
    prefix = '''import Quickshell
import Quickshell.Io
import QtQuick
import "Model.js" as Model
ShellRoot {
  Item {
    id: root
    property bool opened: true
    property string cli: CLI_PATH
    property string tab: "notes"
    property var sessions: [{id: "A", omarchy: {jumped: true}}, {id: "B", omarchy: {jumped: true}}, {id: "C", omarchy: {jumped: true}}]
    property int sessionIndex: 0
    readonly property var currentSession: sessions[sessionIndex] || null
    property var session: null
    property var groups: []
    property string showError: ""
    property bool showLoading: false
    property bool expanded: false
    property bool outputTruncated: false
    property var notes: null
    property bool notesLoading: false
    property bool notesLoaded: false
    property bool sessionsLoading: false
    property bool sessionsUnavailable: false
    property string sessionsError: ""
    property string sessionsStderr: ""
    property string currentRebootRequest: "absent"
    property string requestedSessionId: ""
    property int compared: 0
    property var probeOrder: []
    property bool probeCancellationRequested: false
    Item { id: body; property int contentY: 200; function scrollTo(y) { contentY = y } }
    function check(value, message) {
      if (!value) { console.error("FAIL " + message); Qt.quit() }
      else console.log("PASS " + message)
    }
'''.replace('CLI_PATH', json.dumps(str(fake_cli)))
    # Keep URL validation but intercept opening a browser in the test process.
    methods = methods.replace('Quickshell.execDetached(["xdg-open", url])', 'root.compared++')
    suffix = '''
    Component.onCompleted: { root.loadSession(); root.openCompare(); probe.running = true }
    Timer { interval: 120; running: true; onTriggered: {
      root.step(1); root.openCompare(); root.check(root.session === null, "B clears session")
    } }
    Timer { interval: 240; running: true; onTriggered: {
      root.step(1); root.openCompare(); root.check(body.contentY === 0, "navigation resets scroll")
    } }
    Timer { interval: 1200; running: true; onTriggered: {
      root.check(root.session && root.session.id === "C", "delayed show settles on C")
      root.check(root.notes && root.notes.releases[0].tag === "C", "delayed notes settle on C")
      root.check(root.showError === "", "cancelled exit cannot overwrite C")
      root.check(!root.showLoading && !root.notesLoading, "current requests finish")
      root.check(root.compared === 1, "only C compare action completes")
      root.check(root.currentRebootRequest === "pending", "overlay receives current reboot request")
      root.check(probe.exitDone && probe.stdoutDone && probe.stderrDone, "running false finishes both collectors and exit")
      root.check(probe.exitCode === 23, "running false sends SIGTERM and preserves handler exit code")
      console.log("CANCELLATION_ORDER " + root.probeOrder.join(","))
      console.log("RUNTIME_OK")
      Qt.quit()
    } }
    Process {
      id: probe
      property bool exitDone: false
      property bool stdoutDone: false
      property bool stderrDone: false
      property int exitCode: -1
      command: [root.cli, "cancel-probe"]
      stdout: StdioCollector {
        waitForEnd: false
        onTextChanged: {
          if (!root.probeCancellationRequested && text.indexOf("ready") >= 0) {
            root.probeCancellationRequested = true
            probe.running = false
          }
        }
        onStreamFinished: {
        probe.stdoutDone = true; root.probeOrder.push("stdout")
        root.check(text.indexOf("cancelled stdout") >= 0, "cancelled process flushes stdout")
      } }
      stderr: StdioCollector { onStreamFinished: {
        probe.stderrDone = true; root.probeOrder.push("stderr")
        root.check(text.indexOf("cancelled stderr") >= 0, "cancelled process flushes stderr")
      } }
      onExited: function(code) {
        probe.exitDone = true; probe.exitCode = code
        root.probeOrder.push("exit")
      }
    }
  }
}
'''
    (work / 'shell.qml').write_text(prefix + methods + process + suffix)
    env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QT_QPA_PLATFORMTHEME': '', 'QT_QUICK_BACKEND': 'software', 'XDG_STATE_HOME': str(work / 'state'),
           'XDG_CACHE_HOME': str(work / 'cache'), 'XDG_RUNTIME_DIR': str(work / 'runtime')}
    env.pop('WAYLAND_DISPLAY', None)
    (work / 'runtime').mkdir(mode=0o700)
    result = subprocess.run(['qs', '--no-color', '-p', str(work / 'shell.qml')],
                            env=env, capture_output=True, text=True, timeout=10)
    output = result.stdout + result.stderr
    print(output)
    if result.returncode or 'RUNTIME_OK' not in output or 'FAIL ' in output or re.search(r'\bERROR(?:\s|:)', output):
        raise SystemExit('Quickshell runtime acceptance failed')

    # Load the actual bar widget and change only a temporary log. The label
    # returned by the fixture CLI ties each watcher event to a new status run.
    omarchy_shell = Path(os.environ.get('OMARCHY_PATH') or '/usr/share/omarchy') / 'shell'
    for name in ('Commons', 'Ui'):
        (work / name).symlink_to(omarchy_shell / name, target_is_directory=True)
    (work / 'widget').mkdir()
    for name in ('BarWidget.qml', 'Model.js'):
        shutil.copy(ROOT / name, work / 'widget')
    bin_dir = work / 'widget/bin'
    bin_dir.mkdir()
    status_cli = bin_dir / 'what-changed'
    status_cli.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert sys.argv[1:] == ['status', '--json']
path = Path(os.environ['WHAT_CHANGED_PACMAN_LOG'])
if path.exists():
    print(json.dumps({'unread': True, 'newest': {'id': 'session', 'label': path.read_text().strip()}}))
else:
    sys.exit(1)
''')
    status_cli.chmod(0o755)
    log = work / 'pacman.log'
    log.write_text('start')
    mutate = work / 'mutate-log.py'
    mutate.write_text('''import sys
from pathlib import Path
path = Path(sys.argv[1])
action = sys.argv[2]
if action == 'append':
    with path.open('a') as log:
        log.write(' appended')
elif action == 'replace':
    replacement = path.with_suffix('.next')
    replacement.write_text('replaced')
    replacement.replace(path)
elif action == 'rotate':
    path.rename(path.with_suffix('.1'))
elif action == 'recreate':
    path.write_text('recreated')
''')
    bar_qml = '''import Quickshell
import Quickshell.Io
import QtQuick
import "widget" as Plugin
ShellRoot {
  id: runner
  readonly property string logPath: Quickshell.env("WHAT_CHANGED_PACMAN_LOG")
  readonly property var stages: [
    {label: "start", next: "append"},
    {label: "start appended", message: "append", next: "replace"},
    {label: "replaced", message: "rename-over", next: "rotate"},
    {label: "", message: "rename-away", next: "recreate"},
    {label: "recreated", message: "log recreation"}
  ]
  property int stage: 0

  Plugin.BarWidget {
    id: widget
  }

  property var logView: null
  Component.onCompleted: {
    for (let i = 0; i < widget.data.length; i++) {
      const child = widget.data[i]
      if (child.path === runner.logPath) {
        runner.logView = child
        break
      }
    }
  }

  Connections {
    target: runner.logView
    function onLoaded() { runner.fail("pacman.log FileView loaded") }
  }

  function fail(message) { console.error("FAIL " + message); Qt.quit(); throw new Error(message) }

  Process {
    id: mutation
    onExited: function(code) {
      if (code !== 0) runner.fail("fixture log mutation failed")
    }
  }

  Timer {
    interval: 50; running: true; repeat: true
    onTriggered: {
      if (!runner.logView || runner.logView.loaded) runner.fail("log watcher must exist without loading")
      const current = runner.stages[runner.stage]
      if (widget.statusActive || mutation.running || widget.sessionLabel !== current.label) return
      if (current.message) console.log("PASS bar FileView refreshes on " + current.message + " without loading")
      if (!current.next) { console.log("BAR_WATCH_OK"); Qt.quit(); return }
      mutation.command = ["python3", MUTATE_PATH, runner.logPath, current.next]
      runner.stage++
      mutation.running = true
    }
  }
}
'''.replace('MUTATE_PATH', json.dumps(str(mutate)))
    (work / 'bar.qml').write_text(bar_qml)
    env['WHAT_CHANGED_PACMAN_LOG'] = str(log)
    result = subprocess.run(['qs', '--no-color', '-p', str(work / 'bar.qml')],
                            env=env, capture_output=True, text=True, timeout=10)
    output = result.stdout + result.stderr
    print(output)
    if result.returncode or 'BAR_WATCH_OK' not in output or re.search(r'FAIL |\bERROR(?:\s|:)', output):
        raise SystemExit('Quickshell bar watcher acceptance failed')
