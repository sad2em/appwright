# Appwright

**English** · [العربية](README.ar.md)

[![tests](https://github.com/sad2em/appwright/actions/workflows/tests.yml/badge.svg)](https://github.com/sad2em/appwright/actions)
![status](https://img.shields.io/badge/status-beta-orange) ![license](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)

**One simple list of every program on your Linux computer.** Rename them, change their icons, hide them, add new ones, or remove them cleanly. It works the same for system packages, Flatpak, Snap and AppImage.

<p align="center">
  <img src="docs/main.png" alt="Appwright main window" width="720">
</p>

> **Beta (0.3).** Tested on Ubuntu/Debian-style systems and on Fedora (GNOME). Read [Support status](#support-status) before removing system packages.

## Why

Your menu is a mix: some programs come from your distribution, some from Flatpak or Snap, some are AppImage files you downloaded, and some have no icon at all. Fixing or removing them means a different tool for each. Appwright puts them all in one place, and shows what a removal would take with it before it happens.

## Install

```
curl -LO https://github.com/sad2em/appwright/releases/latest/download/appwright-install.sh
sh appwright-install.sh
```

It installs for you and adds Appwright to your applications menu. Run it again later to update, or `sh appwright-install.sh --uninstall` to remove it.

Needs Python 3.9+, GTK 4.6+ and PyGObject (already there on Fedora and Ubuntu desktops). No other dependencies. Run `appwright doctor` to see what works on your computer.

<details>
<summary>Other ways to install (Debian/Ubuntu, Arch, Fedora, pipx)</summary>

| System | How |
|---|---|
| Debian / Ubuntu / Mint | `packaging/build-deb.sh`, then `sudo apt install ./dist/appwright_*.deb` |
| Arch | `packaging/PKGBUILD` |
| Fedora / openSUSE | `packaging/appwright.spec` |
| Anything else | `pipx install .` (needs PyGObject and GTK 4 from your distribution) |

Appwright is a normal native app, not a Flatpak: a sandbox can't run your host's package manager. `pkexec` (polkit) is used to ask for your password when a system package must be removed.
</details>

## What it does

- **Add anything.** Drag a file onto the window: AppImage, script, `.jar`, program folder, `.desktop` file, web address or a typed command. It finds the icon by itself and suggests AppImages it finds in your usual folders. Files are never run. (Install `squashfs-tools` so it can look for icons inside AppImages.)
- **Safe edits.** Rename, re-describe, change the icon or hide any program. System files are never touched: your changes go to a personal copy, and **Revert** deletes it.
- **Honest removal.** See what goes with a program before it goes, choose to keep or remove its settings (they go to a Trash first, so you can restore them), and get blocked from removing anything that would break your desktop, network or boot.
- **Right-click menu.** A “Manage in Appwright” item next to New Window / Pin to Dock in GNOME. Switch it off in Settings if you don't want it.
- **Comfortable.** Light, dark or follow-system, keyboard friendly, screen-reader labels, and a command line for scripts: `appwright list`, `appwright remove <app>`, `appwright doctor` (all with `--json`).

<p align="center">
  <img src="docs/add.png" alt="Adding a program" width="560">
</p>

## Support status

| Part | Status |
|---|---|
| apt / dpkg | **Tested** against a real Ubuntu 24.04 system (simulation only; no real packages were removed in tests) |
| Flatpak, Snap | Tested with a fake command runner; not run on a real Flatpak/Snap system yet |
| dnf, pacman | **Unverified on real systems.** If a preview can't be understood, removal is blocked, not guessed |
| GTK window | Run for real on Fedora (GNOME); the rest is covered by tests that run every code path |

Tried it on another system? Follow [TESTING.md](TESTING.md) and [open a test report](https://github.com/sad2em/appwright/issues/new/choose).

## Development

```
python3 -m pytest
python3 -m mypy src/appwright --ignore-missing-imports
```

All decisions live in `viewmodel.py`; `gui.py` is a thin GTK layer. See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md).

## License

Copyright © 2026 Asaad Eido. Released under the GNU GPL, version 3 or later (see [LICENSE](LICENSE)).
