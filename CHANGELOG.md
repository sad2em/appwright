# Changelog

## 0.3.0 — 2026-12-01
Adding programs is now smooth, whatever kind they are.
- Right-click item: Settings → “Add ‘Manage in Appwright’ to the right-click menu of programs” puts that entry next to New Window / Pin to Dock in GNOME and opens Appwright on that program. On by default (Settings can turn it off). `appwright integrate [on|off|status]` applies or checks it from the terminal. After the first time, Appwright offers to log you out so your desktop re-reads its menus. System programs get a small personal copy of their menu entry (marked, refreshed at every start, removed when you turn the option off); system files are never modified. Also available as `appwright select <app>`. If the window can’t be built, the error is printed and saved to `~/.cache/appwright/last-error.log` instead of leaving the cursor spinning.
- Automatic icons: looked for inside an AppImage (read with `unsquashfs` when installed; the file is never run), then next to the file, then among installed icons. If none is found you can pick your own PNG/SVG, here or later in the detail panel (“Choose icon…”).
- One Add window for everything: AppImage, program file, script (opens in a terminal), `.jar`, a program folder, an existing `.desktop` file, a web address, or a typed command. Drag a file onto the window to start.
- Suggestions: AppImage files in ~/Applications, ~/Downloads, ~/.local/bin, ~/bin and ~/Desktop that aren’t in the menu yet, one click to add. Adding the same file twice is refused.
- Files are made runnable (never run) when needed; entries whose program file is missing are marked “File missing”.
- “Show on my Desktop” (marked trusted on GNOME) and “Start when I log in” switches in the detail panel.

## 0.2.0 — 2026-11-29
First complete version.
- One list of every program: system packages, Flatpak, Snap, AppImage and custom launchers.
- Rename, re-describe, change icon/command, hide or show programs. System entries are never modified: edits go to a personal copy that can be reverted.
- Safe removal: preview of what goes with a program, protected-package blocking, optional related programs, keep or remove settings and data (moved to a recoverable Trash first).
- Light, dark and follow-system themes. Keyboard shortcuts, accessible labels, narrow-window layout.
- One-file installer `appwright-install.sh`: compares versions, asks before updating (`--yes`, `--force`), user or system install, uninstall.
- Fixes after first real run: columns no longer squeeze in narrow windows (one column + Back button under 760 px); real app icons; Hide is instant with a ✓ confirmation and no longer waits for a full rescan (owner lookups are cached); removal now finishes on the UI thread; Trash view can Restore, Delete and Empty; the removal dialog lists the settings/data it would move.
- Command line (`appwright list|show|set|hide|unhide|revert|add|remove|trash|doctor`) with `--json`.
