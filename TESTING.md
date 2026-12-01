# Manual test checklist

Automated tests cannot open a real GTK window or run Fedora/Arch package managers. Before a release, on each distro/desktop you can reach, tick through this list. Use a virtual machine for removal tests.

## Every distro
- [ ] `appwright doctor` shows GTK 4, your package manager, and pkexec as found
- [ ] Window opens; first-run welcome appears once, and not again
- [ ] All apps lists your programs; search finds one; Ctrl+F focuses search; Esc closes dialogs
- [ ] Follow system / Light / Dark switch live in Settings; colors readable; focus ring visible on every control
- [ ] Narrow the window below ~700 px: the sidebar collapses and nothing is cut off
- [ ] Rename a program, Save, check it in the real menu; Revert restores the original
- [ ] Hide a program → toast with Undo is reachable by keyboard and stays ≥ 10 s; Undo works; it appears under Advanced › Hidden apps
- [ ] Add to menu: an AppImage and a typed command both work; the AppImage is not executed
- [ ] Orca (or another screen reader) reads the sidebar, list rows, fields and buttons sensibly
- [ ] Install a program with your software center while Appwright is open: it appears within a few seconds

## Removal (in a VM)
- [ ] Remove a harmless package: the dialog shows only programs, never libraries; password prompt appears with the explanation; it disappears from the list
- [ ] Try a protected package (e.g. your desktop shell): blocked with an explanation
- [ ] Start another package manager (e.g. Software Updater) and remove: "Another program is installing…" message
- [ ] Cancel the password prompt: friendly message, nothing changed
- [ ] "Also remove settings and data" puts them in Trash (in the sidebar) and Restore brings them back
- [ ] Flatpak and Snap removal (if installed)

## Fedora / Arch (currently unverified)
- [ ] `appwright remove <app>` preview lists the same programs the real `dnf remove` / `pacman -Rs` would
- [ ] Owner lookup labels system apps as System package with the right package name
Please open an issue with the output of `appwright doctor` and what you saw.

## Adding programs (0.3.0) — please try on a real desktop
- [ ] Drag an `.AppImage` onto the window: the Add window opens with its name and an icon (or “No icon found”)
- [ ] With `squashfs-tools` installed, the icon is taken from inside the AppImage; without it, a note says so
- [ ] “Choose icon…” replaces the icon in both the Add window and the detail panel
- [ ] A script opens in a terminal; a `.jar` starts with Java; a website address opens in the browser
- [ ] “Show on my Desktop” puts a launcher on the Desktop that starts when double-clicked (GNOME)
- [ ] “Start when I log in” creates `~/.config/autostart/<id>.desktop`
- [ ] Settings → right-click item on: right-clicking a program in the GNOME app grid shows “Manage in Appwright”, and it opens Appwright on that program (also when Appwright is already open); turning it off removes the item
- [ ] Moving an added AppImage elsewhere shows “File missing” in the list after the next scan
