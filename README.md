# Appwright

**English** · [العربية](README.ar.md)

[![tests](https://github.com/sad2em/appwright/actions/workflows/tests.yml/badge.svg)](https://github.com/sad2em/appwright/actions)
![status](https://img.shields.io/badge/status-beta-orange) ![license](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)

See, edit and remove the programs on your Linux computer — from one simple list.

> **Beta (0.3).** Works on Ubuntu/Debian-style systems in testing and on Fedora GNOME in first real use. Please read [Support status](#support-status--read-this) before removing system packages.

Programs from your distribution, Flatpak, Snap, AppImage files and hand-made launchers all appear together under **All apps**. Pick one to rename it, change its description or icon, hide it from the menu, or remove it. Installing is left to your software center on purpose.

## What it does

- **Add anything.** Drag a file onto the window, or use **Add to menu**: AppImages, program files, scripts, `.jar` files, folders, `.desktop` files, web addresses or a typed command. Appwright finds the icon by itself (install `squashfs-tools` so it can look inside AppImages; files are never run) and suggests AppImages it finds in your usual folders.
- **Right-click menu (optional).** On by default (switch it off in Settings): a “Manage in Appwright” item appears in GNOME’s app grid and dock menus for every program.
- **One list.** Source filters (System packages, Flatpak, Snap, AppImage, Custom launchers), Hidden apps and System items live under **Advanced** in the sidebar, so beginners never need them.
- **Safe edits.** Programs installed by the system are never modified. Your changes go to a personal copy in `~/.local/share/applications`; **Revert** deletes it.
- **Honest removal.** Before anything is removed you see which other *programs* go with it (libraries are only counted, never listed), can tick related programs (for example other LibreOffice parts), and choose between *Keep my settings and data* and *Also remove its settings and data*. Settings and data are moved to Appwright's Trash first, so they can be restored. Removing a system package can't be undone from Appwright and says so.
- **Guard rails.** Anything that would take your desktop, network, boot or package manager with it is blocked.
- **Light / dark / follow system**, keyboard friendly, screen-reader labels.
- **Command line** for scripts and SSH: `appwright list`, `appwright remove <app>` (preview unless `--yes`), `appwright doctor`, all with `--json`.

## Install

Appwright is a normal native app, not a Flatpak: a sandbox can't run your host's package manager.

| System | How |
|---|---|
| Any distro (easiest) | Download `appwright-install.sh` from the [latest release](https://github.com/sad2em/appwright/releases) and run `sh appwright-install.sh` (installs for you, adds it to the menu; `--system`, `--uninstall` available). Build it yourself with `tools/make-installer.sh` |
| Debian / Ubuntu / Mint | `packaging/build-deb.sh` then `sudo apt install ./dist/appwright_*.deb` |
| Arch | `packaging/PKGBUILD` |
| Fedora / openSUSE | `packaging/appwright.spec` |
| Anything else | `pipx install .` (needs PyGObject and GTK 4 from your distribution) |

Needs Python ≥ 3.9, GTK ≥ 4.6 and PyGObject. No libadwaita, no other dependencies. `pkexec` (polkit) is used to ask for your password when a system package must be removed.

Run `appwright doctor` to see what works on your computer.

## Support status — read this

| Part | Status |
|---|---|
| apt / dpkg removal, owner lookup, dependency preview | **Tested** against a real Ubuntu 24.04 system (simulation only; no real packages were removed in tests) |
| Flatpak, Snap commands | Tested with a fake command runner; not run against a real Flatpak/Snap here |
| dnf / rpm, pacman | **Unverified on real systems.** The dnf reader also copes with wrapped long names and cross-checks its own summary count. Written from the tools' documented output and tested on sample text. If a preview can't be understood, removal is blocked, not guessed. Please report results from Fedora and Arch (see `TESTING.md`) |
| GTK window | Code is tested through a stand-in for GTK (every code path runs, all logic is in a GTK-free view-model), and checked to use only GTK 4.6 API. **First real-world run on Fedora (GNOME)**: the window opens and lists apps; layout and Hide were adjusted from what was seen. Please keep running `TESTING.md` on more desktops |

## Development

```
python3 -m pytest              # 230+ tests
python3 tools/linecov.py       # line coverage report (stdlib only)
python3 -m mypy src/appwright --ignore-missing-imports
python3 tools/gen_pot.py       # translation template (UI is English only today, gettext-ready)
```

Layout: `viewmodel.py` holds every decision, `gui.py` is a thin GTK layer, `scanner/editor/removal/backends` do the work, `protected.py` is the safety list. See `SECURITY.md` for the threat model.

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

Copyright © 2026 Asaad Eido. Released under the GNU GPL, version 3 or later (see `LICENSE`).
