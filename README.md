# What Changed

**What actually changed after my Omarchy update?**

![This machine, showing recorded package changes in the desktop window](preview.png)

The screenshots show the reader floating. Stock Omarchy opens it tiled; see
[window controls and the optional floating rule](#keys).

---

## The problem

`omarchy update` can change Omarchy, the kernel, packages, migrations and more —
but once it finishes, that information is easy to lose.
`/tmp/omarchy-update.log` is gone after a reboot, the stock bar icon only ever
meant "the `omarchy` package is behind", and GitHub's release notes describe the
product, not your computer.

What Changed gives you a clear, per-update summary of what actually changed on
your machine, scoped to one update run. Other plugins show you what an update
*will* do; this is the one for what it actually did.

## The two views

### This machine

Every package, migration and reboot flag from one update session, grouped so a
145-package night is legible. Omarchy's own version move first, then anything
with reboot-related changes, then named applications and inferred package
changes from migrations and the orphan sweep. The long tail is collapsed
behind a count. Other changes during the same window are shown separately and
excluded from update totals.

### Release notes

The official Omarchy notes for **the exact version jump that session made** —
not "latest on GitHub" — parsed into headings, bullets and paragraphs rather
than dumped as raw Markdown.

When a stable release description links to the news post and carries no
detailed notes, the viewer shows its summary and labels any full notes drawn
from the latest release candidate for that version.

![Release notes for the recorded version jump in the desktop window](docs/img/notes.png)

---

## Install

```bash
omarchy plugin add https://github.com/BVisagie/omarchy-what-changed.git --enable
```

Then add a menu entry so it lives under **Update › What changed**. Merge this
into `~/.config/omarchy/extensions/omarchy-menu.jsonc` — create the file if it
does not exist. The dotted id files it under the existing Update submenu on its
own, with no parent declaration:

```jsonc
{
  "update.what-changed": {
    "icon": "󰌱",
    "label": "What changed",
    "action": "omarchy-shell shell summon io.github.bvisagie.what-changed"
  }
}
```

That is the whole install. There is no hook to register and no daemon. Your
update history is already there the first time you open it — the plugin
reconstructs it from `/var/log/pacman.log`, so a fresh install typically has
months of sessions in it immediately.

You can also summon it directly, optionally at a specific session or view:

```bash
omarchy-shell shell summon io.github.bvisagie.what-changed
omarchy-shell shell summon io.github.bvisagie.what-changed \
  '{"session":"20260908T184129Z","tab":"notes"}'
```

## The bar icon

What Changed puts one icon in the bar, and it is **not** an update indicator.

It appears only when an update has landed that you have not read yet, and it
disappears the moment you open the window. It carries no badge and no count. It
never tells you updates are available — that is `omarchy.system-update`'s job,
and this plugin does not duplicate, clone or replace it.

The widget checks recorded sessions on shell startup, when the read marker
changes, and two seconds after the last change to `/var/log/pacman.log`.
Omarchy 4.5 and 4.6 can restart the shell mid-update, before AUR packages
finish. If more package changes land after you open the window, the icon can
reappear for that same session. You can also request a refresh manually.

```bash
omarchy-shell -q io.github.bvisagie.what-changed refresh
```

That handler lives on the bar widget, so it exists only while the widget is in
`bar.layout` — which is the normal installation, and the only one where there is
an icon to re-check in the first place.

A current system reboot request appears in the window only. It never makes the
bar icon appear, even if the request came from an unrelated system action.

### If you would rather not have the icon

Note that `omarchy plugin disable` turns off the **whole plugin**, not just the
bar entry — the menu item stops working too. Omarchy enables a plugin by writing
one entry, and for a plugin that declares `bar-widget` that entry goes into
`bar.layout`, so removing it deregisters the window as well.

Before reaching for that: the icon is not permanent. It occupies zero width
whenever there is nothing unread, which is nearly all of the time.

If you do want the window without ever seeing the icon, move the plugin's entry
in `~/.config/omarchy/shell.json` out of `bar.layout.right` and into the
top-level `plugins` array:

```jsonc
"plugins": [
  { "id": "io.github.bvisagie.what-changed" }
]
```

Then `omarchy-restart-shell`. The window stays summonable from the menu and the
widget is never instantiated — and with it goes both the icon and the `refresh`
handler above, which that configuration no longer has anything to refresh.

## Keys

The viewer is a normal desktop window: Omarchy handles tiling, moving, resizing
and fullscreen. Stock bindings include `Super+W` to close, `Super+T` to toggle
floating/tiling, and `Super+F` for fullscreen. Opening it from the menu or bar
reuses the same viewer. The reading shortcuts below use unmodified keys.
In short windows, the header and shortcut hints scroll with the content so
everything stays reachable.

| Key | Action |
|---|---|
| `Tab` | Switch This machine / Release notes |
| `[` `]` | Older / newer session |
| `j` `k`, arrows, `PgUp` `PgDn`, `Home` `End` | Scroll |
| `e` | Expand the collapsed "other packages" group |
| `o` | Open the GitHub compare for this jump |
| `n` | Open the newest available Omarchy news post from the Release notes tab |
| `Esc` `q` | Close |

There is deliberately no key that starts an update.

### Opening as a floating window

Stock Omarchy opens the reader tiled. To prefer a centered floating window, add
this optional rule to `~/.config/hypr/hyprland.lua` after the Omarchy defaults:

```lua
o.window({ class = "^org.quickshell$", title = "^What Changed$" }, { float = true, center = true })
```

The title is a stable rule target. Include it because other Quickshell windows
share the same class. See the [Hyprland window-rule documentation](https://wiki.hypr.land/Configuring/Basics/Window-Rules/)
for more options. The reader requests a consistent initial size when floating;
browsing sessions preserves the size you choose.

---

## The CLI

The window only ever runs `bin/what-changed` and renders its JSON. It stands
alone in a terminal — it is not on `PATH`, so alias it if you want it there:

```bash
alias what-changed=~/.config/omarchy/plugins/io.github.bvisagie.what-changed/bin/what-changed
```

```console
$ what-changed sessions
9 Sep 10:27  4.0.3             1↻
9 Sep 05:19  4.0.3             1↑ 1↻
8 Sep 20:41  4.0.2 → 4.0.3     135↑ 5+ 4- 1↻         reboot

$ what-changed show 20260908T184129Z
8 Sep 20:41  ·  omarchy 4.0.2 → 4.0.3  ·  current channel: stable  ·  reboot needed
145 packages changed  ·  5 added  ·  4 removed

Omarchy
  omarchy           4.0.2-1 → 4.0.3-1
  omarchy-settings  4.0.2-1 → 4.0.3-1

Reboot-related changes
  linux  7.1.9.arch1-2 → 7.2.3.arch1-3
  mesa   1:26.2.1-1 → 1:26.2.2-1

Migrations
  9 migrations ran
…
```

| Command | Does |
|---|---|
| `what-changed sessions` | One line per session, newest first |
| `what-changed show [id]` | What landed (the default command) |
| `what-changed notes [id]` | Release notes for that session's jump |
| `what-changed compare-url [id]` | The GitHub compare URL for the jump |
| `what-changed status` | The newest session with package changes or an incomplete transaction, and whether it has been read |
| `what-changed mark-read [id]` | Record a session as read (default: the session selected by `status`) |

| Flag | Does |
|---|---|
| `--json` | Machine-readable. `show --json` arrives already grouped |
| `--expand other` | Include the collapsed group's rows |
| `--version` | Reads the version from `manifest.json` |

Session ids, exit codes and the `--json` contracts are in the
[CLI reference](docs/CLI.md).

## How it works

What Changed rebuilds each update session from the keyring command and
subsequent activity in `/var/log/pacman.log`. It can read history from before
you installed the plugin.

A few things are inferred rather than recorded, and the window says so:

- **Packages a migration installed or removed** carry an `(inferred)` label.
  Omarchy's migration completion markers place them inside the update, but a
  manual command run at the same moment cannot be ruled out.
- **Packages removed in the orphan sweep** on Omarchy 4.5 and later carry an
  `(inferred)` label. The sweep shares its command with `omarchy pkg remove`,
  so the plugin uses its position after migrations and before AUR updates.
- **Other pacman activity near an update**, such as an `omarchy pkg add` you ran
  yourself, appears under *Other changes during this window* and is left out of
  the update's totals.
- **Reboot needed** compares the time of a reboot-related change with the
  machine's last boot, so an older session says whether a reboot has since
  followed.

The full rules, their limits and the Omarchy behaviour they depend on are in
[How it works](docs/HOW-IT-WORKS.md).

---

## What it writes

Two paths, both removable, and nothing else anywhere:

| Path | What |
|---|---|
| `~/.local/state/io.github.bvisagie.what-changed/last-read` | One line in the form `<id> <total>:<lastChangeEpoch>`, recording which session you opened and how much of it you read |
| `~/.cache/io.github.bvisagie.what-changed/releases/` | Release notes. Explicit notes requests revalidate cached stable descriptions older than 24 hours and use the cache if revalidation fails |

It never writes to your Omarchy config, never touches `/var/log/pacman.log`, and
never needs sudo.

## Removal

```bash
omarchy plugin remove io.github.bvisagie.what-changed
rm -rf ~/.local/state/io.github.bvisagie.what-changed \
       ~/.cache/io.github.bvisagie.what-changed
```

Then delete the `update.what-changed` entry from
`~/.config/omarchy/extensions/omarchy-menu.jsonc` if you added it.

`omarchy plugin remove` takes the plugin out of the bar and the menu, but it does
not clear XDG state or cache, which is why the second command is listed.

## Requirements

Omarchy 4.x, verified against 4.6.0. The CLI uses `bash`, `jq`, GNU `awk`,
`curl` and coreutils. `jq` is a dependency of the `omarchy` package and the
other tools ship with base.

## More

| Document | For |
|---|---|
| [How it works](docs/HOW-IT-WORKS.md) | How sessions are reconstructed, what is inferred, and the Omarchy behaviour the plugin relies on |
| [CLI reference](docs/CLI.md) | Session ids, exit codes and the `--json` contracts |
| [Development](docs/DEVELOPMENT.md) | Design rules, architecture, tests and the local development loop |

## License

MIT © [BVisagie](https://github.com/BVisagie)
