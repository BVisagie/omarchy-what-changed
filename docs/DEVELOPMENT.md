# Working on What Changed

For contributors and coding agents. Everyday use is in the
[README](../README.md), how sessions are reconstructed is in
[How it works](HOW-IT-WORKS.md), and the CLI's JSON contracts are in the
[CLI reference](CLI.md).

## Design rules

These are invariants, not v1 scope limits. **Changing any of them changes what
the plugin is**, so treat them as requirements rather than preferences.

1. **Never signals pending updates.** `omarchy.system-update` owns that. No
   badge, no count, no number on the widget — a single glyph or nothing.
2. **Never runs an update.** Read-only, no sudo, no pacman lock, no key that
   starts one.
3. **Not a poller.** No repeating or periodic timers. Every refresh comes
   from a file change, shell startup, or an explicit IPC request. The only
   timer is a single-shot settle delay armed by a pacman.log change, so a
   burst of log writes costs one status check. One status process runs at
   a time and refresh requests during that run queue a single rerun.
4. **QML renders, the CLI knows.** No pacman, git or network calls from QML.
   Every `Process` command is a fixed argv array — never a shell string.
5. **Honest over clever.** `unknown` beats a wrong checkmark. Anything derived
   rather than observed is labelled as derived.
6. **Untrusted input.** Package names come from a log and release bodies from
   GitHub. Everything is `Text.PlainText`; intake rebuilds objects from known
   fields only; every string is control-character flattened and length-capped.

## Out of scope

Not a backlog — these are things the plugin declines to do, and a change that
adds one is a change to what it is:

- **Anything about pending updates**: scanning for them, listing them, an apply
  button, or a badge. That is `omarchy.system-update`'s job.
- **Arch news, `.pacnew` handling, snapper diffs, AI summaries.** Other plugins
  cover these and cover them better.
- **`mise` results.** No available source records them per session, so claiming
  them would mean guessing.

Per-bullet `landed` / `not installed` / `n/a here` annotations on release notes
are wanted, but only once they can be right: a wrong checkmark is worse than an
honest `unknown`.

## Repo map

| File | Role |
|---|---|
| `bin/what-changed` | The whole read model. bash + jq + awk. Parses the log, groups, fetches notes, owns the read marker |
| `Model.js` | Intake and formatting for QML. Sanitises CLI output, parses Markdown into blocks, formats headers and counts |
| `Overlay.qml` | The summoned normal window: tab state, keys, `Process` wiring, session navigation |
| `SessionHeader.qml` | The header line and the prev/next stepper |
| `MachineView.qml` | Grouped package list. Renders what the CLI bucketed; decides nothing itself |
| `NotesView.qml` | Release-note blocks |
| `BarWidget.qml` | Watches the log and read marker and renders unread status |
| `manifest.json` | Plugin manifest. Also the single source of truth for the version |
| `test/sessions.test.sh` | CLI tests against a fixture log. No network |
| `test/model.test.js` | Intake, sanitising and formatting tests |
| `test/accuracy.test.py` | Accuracy acceptance checks, including the minimized real 4.0.4 fixture |
| `test/requests.test.js` | Viewer lifecycle checks with controlled callback ordering |
| `test/runtime.test.py` | Quickshell cancellation, overlapping requests and log watcher events in isolated offscreen shells |
| `test/window.test.py` | Complete viewer: rendered bounds at narrow/wide sizes, larger fonts, scrolling and native close/reopen |
| `test/fixtures/pacman.log` | A synthetic log: one full update, one thin one, plus manual pacman calls that must **not** be attributed |
| `test/fixtures/update-4.5-to-4.6.log`, `test/fixtures/update-4.6-platform-keyring.log` | Synthetic updates modeled on the 4.6.0 scripts and migration commands |
| `test/fixtures/release-*.json`, `test/fixtures/refs-v4.6.0-rc.json` | Upstream release excerpts and synthetic matching refs for offline notes tests |
| `docs/` | How it works, the CLI reference and this page |

## Architecture

```
/var/log/pacman.log ───────────────────────┐
~/.local/state/omarchy/migrations/ ────────┤
~/.local/state/omarchy/reboot-required ────┤
                                           ├──→ bin/what-changed ──→ JSON
~/.cache/…/releases/  (GitHub, cached) ────┤                          │
~/.local/state/…/last-read ────────────────┘                          │
                                                                      ▼
                        Overlay.qml / BarWidget.qml  ──→  Model.js  ──→  views
```

The CLI is the seam. If Omarchy ever grows a first-party `omarchy update log`,
this plugin becomes a viewer over it by changing one layer.

## Testing

```bash
./test/sessions.test.sh      # CLI: parsing, grouping, marker, failure modes
node test/model.test.js      # intake, sanitising, Markdown blocks, formatting
python3 test/accuracy.test.py # migration bounds, versions, exact counts, boot timing
node test/requests.test.js   # superseded callbacks and both completion orders
python3 test/runtime.test.py # isolated offscreen Quickshell request/cancellation acceptance
python3 test/window.test.py  # rendered viewer against installed Omarchy Commons, using a fixture CLI
omarchy plugin validate .
/usr/lib/qt6/bin/qmllint -I /usr/share/omarchy/shell *.qml
```

None of these suites touches the network. The `curl` shim in
`sessions.test.sh` rejects requests. The shim in `accuracy.test.py` serves
fixture JSON by URL and simulates response codes and ETags. The tests use
plain scripts and Python's standard library. Python and Node are test tools.

The bar uses `FileView` with `watchChanges: true` and `preload: false` for
pacman.log. Quickshell watches the path without reading the file into QML.
Each log change restarts a single-shot, two-second settle timer. The bar
checks CLI status when it fires. Shell startup, read-marker changes, and IPC
requests trigger checks immediately. The offscreen runtime test exercises
appends, rename-over replacement, rename-away followed by recreation, a
burst of writes, and a read-marker change. The bar applies a result after
both the stdout collector and process exit have finished. The two callbacks
may arrive in either order.

Runtime evidence on 1 October 2026: the isolated Quickshell test confirmed
`running = false` sends SIGTERM. The handler exited with code 23, and stdout,
stderr, then exit callbacks arrived in that order. Delayed A→B→C show, notes and
compare requests settled on C; controlled lifecycle tests also cover exit before
collectors. The complete overlay loaded against installed 4.0.4 components and
read the six-event real fixture. QML lint still reports import/type and
unqualified-access warnings; static lint and this load check do not establish
visual layout, menu/bar interaction, dismissal or multi-monitor behavior. Those
checks remain required before publishing.

The manifest's `overlay` entry point is retained for the shell's summon/hide
contract; the actual surface is a standard `FloatingWindow`, managed by the
compositor. Its `closed` signal uses the same host dismissal as Esc/q so closing
the window cancels requests and releases the plugin Loader. Never quit the
shared shell process to close the viewer. Modified keys pass through the reader
without triggering its plain-letter actions.

Tiling is the intended stock default. The window title is a stable rule target;
the README includes an optional centered-floating rule. The preferred initial
size is deliberately consistent rather than content-sized, so browsing thin
and large sessions does not rearrange a window the user has sized.

Minimum-size hints are independent of wrapping and capped to the screen. A
short tile can still ignore them, so the viewer switches from a scrolling body
to a scrolling whole page when the header, reboot line, footer and reading
area no longer fit. Keyboard scrolling, including Page Up/Down, follows the
active viewport. Entering whole-page mode explicitly clears the body's previous
offset. The footer lists the reader's Esc/q keys; desktop close
bindings remain the compositor's responsibility.

`window.test.py` loads the real components offscreen, checks both views between
360 and 1100 logical pixels, including 360×220 tiles that bypass the backing
window's size-hint enforcement as a tiling compositor can. It checks larger
fonts with and without font-scaled spacing, screen-capped and wrap-independent
minimum hints, long version strings and unbroken release-note text. It also
checks header collisions, access to the footer, scroll/page bounds and native
close/reopen without stopping the host. To repeat with display scaling,
run `QT_SCALE_FACTOR=1.5 python3 test/window.test.py`. These checks use installed
Omarchy Commons and Quickshell; they do not replace testing the real compositor's
window shortcuts or multi-monitor behavior.
`OMARCHY_PATH` selects the installation, defaulting to `/usr/share/omarchy`.
If `qs` or Commons is unavailable, this suite prints `SKIP` and exits
successfully; use an Omarchy host to run the actual acceptance checks.

The CLI honours environment overrides, which is what makes it testable:

| Variable | Overrides |
|---|---|
| `WHAT_CHANGED_PACMAN_LOG` | `/var/log/pacman.log` |
| `WHAT_CHANGED_STATE_DIR` | Omarchy's state dir (migrations, reboot marker) |
| `WHAT_CHANGED_STATE_HOME` | This plugin's own state dir (the read marker) |
| `WHAT_CHANGED_CACHE_DIR` | The release-note cache |
| `WHAT_CHANGED_OWN_WINDOW` | Seconds a session may still claim a recognized command after its last recognized activity (default 3600) |
| `WHAT_CHANGED_PROC_STAT` | Boot-time source (default `/proc/stat`); missing/invalid `btime` means unknown |
| `WHAT_CHANGED_REBOOT_MARKER_EPOCH` | Epoch seconds for an existing reboot marker, replacing its mtime for deterministic tests |

## Local development loop

The plugin runs from `~/.config/omarchy/plugins/<id>/`, so iterate by syncing and
restarting the shell:

```bash
DEST=~/.config/omarchy/plugins/io.github.bvisagie.what-changed
cp *.qml Model.js manifest.json "$DEST/" && cp bin/what-changed "$DEST/bin/"
omarchy-restart-shell

omarchy-shell shell summon io.github.bvisagie.what-changed
journalctl --user --since "1 minute ago" | grep what-changed
```

Two things that will otherwise cost an hour:

- **Quickshell caches compiled QML.** After an edit that changes a type, a plain
  rescan can keep serving the stale compile, so an error you already fixed keeps
  reappearing. `omarchy-restart-shell` is the reliable move.
- **`implicitHeight` is read-only on `Column`.** Assigning it fails the whole
  component with `Type <X> unavailable`, which reads like a missing import.

To exercise the widget without waiting for a real update:

```bash
"$DEST/bin/what-changed" mark-read 20260908T184129Z   # an older id → icon appears
"$DEST/bin/what-changed" mark-read                    # newest → icon clears
```

The icon reacts within a second; the marker `FileView` does not need a restart.

## Updating screenshots

The README uses `preview.png` for This machine and `docs/img/notes.png` for
Release notes. Capture the running viewer from the current checkout, using the
same session, theme and window size for both views. The current pair was captured
on 19 October 2026 with Omarchy 4.0.5 in a 900×620 logical-pixel floating window
on a 1.6× display, including 2 logical pixels of compositor border on each side.
Each PNG is 1446×998.

Temporarily float and size the viewer, select This machine, and wait for its
content to finish loading. Capture the window and its border:

```bash
what_changed_geometry=$(hyprctl clients -j | jq -r 'first(.[] | select(.class == "org.quickshell" and .title == "What Changed")) | "\(.at[0]-2),\(.at[1]-2) \(.size[0]+4)x\(.size[1]+4)"')
grim -g "$what_changed_geometry" preview.png
```

Switch to Release notes, wait for the notes to finish loading, then capture the
same geometry:

```bash
grim -g "$what_changed_geometry" docs/img/notes.png
```

Inspect both images for clipped text, stale loading states and matching session
details. Restore the viewer's original window mode and size when finished.
