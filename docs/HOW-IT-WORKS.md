# How What Changed works

What Changed rebuilds each `omarchy update` from `/var/log/pacman.log` and
Omarchy's own state files. This page describes how sessions are found, what is
inferred, and which Omarchy behaviour the plugin depends on. For installation and
everyday use, see the [README](../README.md).

## How a session is found

This is the part worth understanding, because it is what lets the plugin work
with no hook and no capture step.

The keyring package invocation from `omarchy-update-keyring` starts the
session, even when `--needed` skips installing an already current keyring.
Omarchy 4.5 installs its keyrings alongside the database refresh in one
`pacman -Sy` invocation. On the 4.6 platform-keyring path, the database refresh
is a bare `pacman -Sy --noconfirm` and the following `pacman -S` invocation
starts the session. That split install must begin with `archlinux-keyring
omarchy-keyring` in that order. The database refresh does not extend an
earlier session. The system step runs through `systemd-run` and may log
`/usr/bin/pacman`, which is treated as plain `pacman` for all command forms below.

The log order splits sessions at each such invocation. Recognized update
commands are admitted within one hour of the last recognized activity; accepted
commands extend that rolling window. Matching is heuristic: a manual command
with the same shape can be indistinguishable from an update step.

No-op attempts remain in the chronological session history. The bar, viewer's
initial selection and CLI defaults prefer the newest session with package
changes (`counts.total > 0`) or an incomplete transaction. A later attempt
with neither does not replace that session or create an unread notification.
The CLI supplies this selection as `defaultSessionId`; the viewer does not
infer it from package counts. Explicit session IDs still open no-op attempts.
If every session is a no-op, status stays quiet and a manually opened viewer
shows the newest attempt.

| Invocation | Recognition |
|---|---|
| `pacman -Sy [--needed] --noconfirm [--] archlinux-keyring [<other>-keyring …]` | Session start and update-keyring; `--needed` may also follow `--noconfirm` |
| `pacman -S --needed --noconfirm [--] archlinux-keyring omarchy-keyring [<other>-keyring …]` | Session start on the split platform path. `--needed` may also follow `--noconfirm` |
| `pacman -S --noconfirm --needed [--] omarchy-keyring` | First-run keyring install |
| `pacman -Syu … --overwrite /usr/share/omarchy/*` | System package update |
| `pacman -S --needed --noconfirm --ask=4 …`, targeting only `omarchy/mesa-aurora` and/or `omarchy/vulkan-aurora` | Apple Silicon graphics swap |
| `pacman -U … --config /etc/pacman.conf … /.cache/yay/…` or `/.cache/paru/…`, without `--needed` | AUR update |
| `pacman -D … --config /etc/pacman.conf …` | AUR dependency marking only immediately after an owned AUR install or another owned mark in that chain |
| `pacman -Rns …` without `--noconfirm` | Recognized orphan sweep on releases before 4.5 |
| `pacman -Rns --noconfirm …` | Candidate for orphan sweep inference on 4.5 and later |

## Migration inference and nearby changes

Other pacman transactions are candidates regardless of command form, including
pkg-add, pkg-drop, AUR installs with `--needed`, and direct replacements with
`--ask 4` or `--ask=4`. Their fixed window ends at the earlier of the next session
start and the last recognized update activity plus 1800 seconds. Candidate
activity never extends that bound or the rolling recognition window.

A completed candidate starting at or after the final completed system-upgrade
transaction and ending at or before the newest migration completion marker is
`migration-inferred`. Both ends include equal-second timestamps. Markers
establish a migration-phase bracket, not the caller of a command: concurrent
manual commands cannot be ruled out. When the system upgrade has nothing to
do and opens no transaction, its last recorded log line is the lower bound;
a migration completion marker supplies the evidence that the updater proceeded
after that step. Missing markers, an unfinished candidate, or a system
transaction that started without completing cannot establish that inference.

Inferred rows count toward the update and reboot inference. Omarchy and
reboot-related rows stay in their usual groups and carry an `(inferred)` label;
remaining rows appear under **Migration package changes (inferred)**. All other
candidates appear under **Other changes during this window** with separate
counts. They do not change primary totals, that session’s release jump or reboot
inference. AUR provenance comes from the invocation and cache path, independently
of attribution.

The version known at the start of each session comes from all earlier recorded
`omarchy`/`omarchy-dev` package events, including installer transactions, manual
changes and channel switches outside update windows. Later uncertain or manual
changes can seed the next session without rewriting an earlier session’s jump
or claiming that those packages came from the update.

Package summaries and version transitions use all primary events before the
500-row display budget. Omarchy and reboot-related facts are retained beyond
the bulk budget. A stable/dev replacement uses the removed source version and
final installed destination; removal without replacement makes subsequent
versions unknown. Same-release reinstalls and unsupported development versions
do not produce release-note or compare links.

A rare migration can call `omarchy-update-keyring` mid-update. The same
command also starts a separate update attempt that stops before `-Syu`, so
the parser preserves two reconstructed sessions. The second segment has no system
upgrade bracket and its candidate rows stay uncertain. No event belongs to both
segments, including entries at the same second as the boundary.

Retained pacman history bounds what can be reconstructed; rotated-away log
entries and missing migration markers cannot be recovered by this plugin.

## Orphan sweep inference

On Omarchy 4.5 and later, both the update's orphan sweep and a manual
`omarchy pkg remove` use `pacman -Rns --noconfirm`. The plugin takes the first
completed removal-only transaction of that form after the system upgrade
and before any owned AUR command that follows it. The command must start
within 120 seconds of the latest timestamp from the system step's last log
line, the last migration completion marker, or an earlier primary command's
last log line. This includes post-transaction hooks in the anchor, so a long
kernel or boot hook does not consume the sweep's time allowance. Log order
determines which commands came first within a second.

Migration inference takes precedence. A sweep that starts and completes in
the same second as the last marker is reported as a migration package change.
Otherwise the qualifying sweep is labelled `orphan-inferred` and counts
toward package totals and reboot inference. Omarchy and reboot-related
packages stay in their own groups with an `(inferred)` label. Other inferred
removals appear under **Orphaned packages removed (inferred)**. A manual
removal at that moment is still possible.

The version gate uses the version known from pacman.log when the removal
command ran, including any Omarchy upgrade in that session. An unknown
version after log rotation uses modern rules if the session started with
`archlinux-keyring omarchy-keyring` in the same command. An older
single-keyring start with no known version uses the legacy rules.

## Why not a post-update hook

The inspected 4.6 updater prunes old package archives, takes a snapshot,
starts Stay Awake, runs the dev checkout step and checks for legacy Mac
requirements. It then refreshes keyrings, upgrades system packages and
performs the Apple graphics swap where applicable. If migrations are pending,
it restarts the shell before running them. Migrations are followed by the
orphan sweep, log analysis, clearing the stock update indicator and
`omarchy-update-restart --services-only`, which restarts the shell.

On Omarchy 4.5 and 4.6 the post-update hook runs after the orphan sweep and
services-only phase. The 4.6 updater then runs mise and AUR updates, restarts
the browser, verifies the boot files, releases Stay Awake and runs the
reboot-only phase. Reading pacman.log includes those later package transactions
as they arrive and works for updates from before installation.

## What is derived, and how honestly

| Field | Source |
|---|---|
| Packages and versions | Recorded events in `/var/log/pacman.log`; attribution is recognized or inferred as described above |
| AUR provenance | Inferred from the pacman invocation and yay/paru cache path |
| Omarchy version | All earlier `omarchy`/`omarchy-dev` events seed the known package/version at the session start. Only primary session events define its jump from first source to final destination. Active-package removal clears the known version; today's installed version is never substituted for missing log evidence |
| Migrations | Completion mtimes of `~/.local/state/omarchy/migrations/*.sh` inside the fixed window |
| Reboot needed | Primary reboot-class event timestamps compared with `btime` in `/proc/stat`: pending, rebooted, unknown or not indicated. This establishes whether a reboot followed, not which kernel booted |
| Current system reboot request | The separate `reboot-required` marker compared with boot time; an older marker is stale. `omarchy-update-restart` does not clear it. Omarchy reboot/shutdown clear it; other reboot paths may leave it behind |
| Transaction completeness | `incomplete` means an owned package transaction started without completing. Pacman history cannot establish whole-update success |
| Channel | `omarchy-channel-current`, which reports *now*, not then |
| `mise` | Not recorded per-session anywhere, so not claimed |
| Repo | Not in `pacman.log`, and `pacman -Si` needs a sync, so not claimed |

Reboot-related packages include the supported kernel images (`linux`,
`linux-lts`, `linux-zen`, `linux-hardened`, `linux-rt`, `linux-rt-lts`,
`linux-omarchy`, `linux-t2`, `linux-aurora`, `linux-aarch64`,
`linux-omarchy-aarch64` and `linux-omarchy-n1x`), `linux-omarchy-dtbs`,
`linux-firmware` and its suffixed packages, NVIDIA drivers and prebuilt Omarchy NVIDIA modules,
`mesa`, `mesa-aurora`, `amdgpu` and `hyprland`. Omarchy prompts for a reboot
when the running Hyprland executable has been replaced. Kernel headers,
Vulkan ICDs and out-of-tree DKMS packages are outside this class.

`counts.aur` and the AUR group answer different questions. The count is
provenance — how many packages in that session came from the AUR — while the
group lists only the AUR packages not already shown under Apps or Omarchy. A
session that upgraded `brave-origin-bin` and `ai-usagebar-bin` reports
`counts.aur: 2` and shows one row under AUR, because Brave is a named app.

## Omarchy integration points

The table records update reconstruction checks through **7 December 2026**.

| Omarchy | Evidence and limits |
|---|---|
| Stable 4.0.4 | Six-event real update fixture, migration completion markers, kernel families, command forms and pinned manifest validator |
| `quattro` at `c05d901` | Inspected command forms, including optional `--`, and pinned manifest validator |
| Stable 4.6.0 | Inspected installed scripts and migrations. Synthetic fixtures exercise a 4.5.0 → 4.6.0 update and the split platform keyring and Apple graphics paths. The actual platform commands were inspected, and the host's log contains no real 4.5 → 4.6 jump |

These are inspected snapshots, not a guarantee for future upstream changes.
Session recognition was also checked on **20 October 2026** against the
installed 4.0.6 updater and local pacman history spanning 4.0.5 to 4.0.6,
including the new `--needed` keyring invocation and no-op update attempts.
It was checked again on **12 November 2026** against the installed 4.5.0
updater and local history spanning 4.0.6 to 4.5.0, including the combined
keyring invocation and the `/usr/bin/pacman` system step.
The normal-window viewer was also checked on **19 October 2026** with Omarchy
4.0.5 and Quickshell 0.3.2 on one monitor. Repeat desktop interaction checks
before publishing; multi-monitor placement remains unverified.

The shell loads the viewer through its `overlay` entry point, while the actual
surface is a normal `FloatingWindow`. Native window close and Esc/q all use the
host's hide-and-unload lifecycle. The integration points are:

| Depends on | Where | Used for |
|---|---|---|
| Combined `-Sy` or split `-S` keyring install | `bin/omarchy-update-keyring` | The session start marker |
| 4.5 and 4.6 restart the shell before the AUR step | `bin/omarchy-update-restart` | Shell startup refresh plus log-change events for later package steps |
| 4.5 and later remove orphans via `omarchy-pkg-drop` | `bin/omarchy-update-orphan-pkgs`, `bin/omarchy-pkg-drop` | Orphan sweep inference by position |
| The AUR step runs `yay -Sua`, never `--needed` | `bin/omarchy-update-aur-pkgs` | Telling it apart from `omarchy pkg aur add` |
| The post-update hook fires before AUR/mise | `bin/omarchy-update` | Why there is no hook |
| Migration markers are touched after success | `bin/omarchy-migrate` | Attributing migrations by mtime |
| The menu merges a user JSONC extension | `shell/plugins/menu/Menu.qml` | The `Update › What changed` entry |
| Third-party widgets receive `bar`, `moduleName`, `settings`, and `bar.shell` exposes `summon` | `shell/plugins/bar/Bar.qml`, `shell/Ui/PluginBarApi.qml` | The widget opening the viewer in-process |
| Enabling a bar widget places it in `bar.layout`, using `barWidget.defaultSection` unless a section is supplied | `bin/omarchy-plugin-add`, `shell/services/PluginRegistry.qml` | Default widget placement |
| The panel Loader injects `shell` and `manifest`, and the scoped `shell.hide` accepts the plugin's own id | `shell/shell.qml`, `shell/services/PluginShellApi.qml` | Dismissing the viewer unloads it, so `keepLoaded: false` keeps meaning something |
