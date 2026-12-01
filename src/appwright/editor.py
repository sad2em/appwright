"""Edit launchers safely.

System-owned entries are never modified: edits go to a copy in the user's applications folder, which the
desktop already prefers. Reverting deletes that copy. Every write is atomic and read back to check it.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import List, Optional

from . import paths
from .desktopfile import MAIN, DesktopFile
from .i18n import _
from .model import App

EDITABLE = ("name", "comment", "exec", "icon", "categories", "terminal", "show_in_menu")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_EXEC_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")
_VERSIONISH = re.compile(r"[-_. ]?(v?\d[\w.+]*|x86[-_]64|amd64|aarch64|arm64|linux|appimage)$", re.I)


class EditError(Exception):
    pass


def _refresh_db() -> None:
    exe = shutil.which("update-desktop-database")
    if exe:
        try:
            subprocess.run([exe, str(paths.user_apps_dir())], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.appwright-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _backup(path: Path) -> Optional[Path]:
    if not path.exists():
        return None
    bdir = paths.backups_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    dest = bdir / f"{time.time_ns()}-{path.name}"
    shutil.copy2(path, dest)
    return dest


def _clean(label: str, value: str, maxlen: int = 300, required: bool = False) -> str:
    value = value.strip()
    if _CTRL.search(value):
        raise EditError(_("%s can’t contain line breaks or control characters.") % label)
    if required and not value:
        raise EditError(_("%s can’t be empty.") % label)
    if len(value) > maxlen:
        raise EditError(_("%s is too long.") % label)
    return value


def quote_exec_arg(arg: str) -> str:
    """Quote one argument for an Exec= line (Desktop Entry spec, including the double-escaping rule)."""
    if arg and not (set(arg) & _EXEC_RESERVED):
        return arg
    q = arg
    for ch in ("\\", '"', "`", "$"):
        q = q.replace(ch, "\\" + ch)
    q = q.replace("\\", "\\\\")  # the string-escape rule is applied on top of the quoting rule
    return f'"{q}"'


ACTION_MARK = "X-Appwright-Action-Only"      # a personal copy made only to add the right-click item


def target_path(app: App) -> Path:
    if "/" in app.id or app.id.startswith(".") or not app.id.endswith(".desktop"):
        raise EditError(_("This entry has an unusual name and can’t be edited safely."))
    return paths.user_apps_dir() / app.id


def apply_changes(app: App, **changes: object) -> Path:
    """Write edits for `app`; returns the file written."""
    bad = set(changes) - set(EDITABLE)
    if bad:
        raise EditError("unknown fields: " + ", ".join(sorted(bad)))
    dst = target_path(app)
    try:
        df = DesktopFile.read(app.path)
    except OSError as e:
        raise EditError(_("Couldn’t read the launcher: %s") % e)

    try:
        df.remove(ACTION_MARK)                     # now it is a real edit, so the copy is yours to keep
        if "name" in changes:
            df.set_string("Name", _clean(_("Name"), str(changes["name"]), 200, True))
            df.drop_localized("Name")
        if "comment" in changes:
            c = _clean(_("Description"), str(changes["comment"]), 400)
            df.set_string("Comment", c) if c else df.remove("Comment")
            df.drop_localized("Comment")
        if "exec" in changes:
            df.set("Exec", _clean(_("Command"), str(changes["exec"]), 2000, True))
            df.remove("TryExec")  # would hide the entry if the old binary is gone
        if "icon" in changes:
            i = _clean(_("Icon"), str(changes["icon"]), 500)
            df.set("Icon", i) if i else df.remove("Icon")
        if "categories" in changes:
            c = _clean(_("Categories"), str(changes["categories"]), 300)
            if c and not c.endswith(";"):
                c += ";"
            df.set("Categories", c) if c else df.remove("Categories")
        if "terminal" in changes:
            df.set("Terminal", "true" if changes["terminal"] else "false")
        if "show_in_menu" in changes:
            if changes["show_in_menu"]:
                df.remove("NoDisplay")
                df.remove("Hidden")
            else:
                df.set("NoDisplay", "true")
                df.remove("Hidden")
    except ValueError as e:
        raise EditError(str(e))

    backup = _backup(dst)
    _atomic_write(dst, df.dumps())
    # read it back: a launcher we can't parse, or one missing its essentials, must not stay behind
    try:
        check = DesktopFile.read(dst)
        ok = bool(check.get("Name")) and bool(check.get("Exec") or check.get("URL"))
    except OSError:
        ok = False
    if not ok:
        if backup:
            shutil.copy2(backup, dst)
        else:
            dst.unlink(missing_ok=True)
        raise EditError(_("The change wasn’t saved because the result wasn’t a valid launcher."))
    _refresh_db()
    return dst


def revert(app: App) -> bool:
    """Drop your personal copy so the original system entry shows again."""
    dst = target_path(app)
    if app.base_path is None or not dst.exists():
        return False
    _backup(dst)
    dst.unlink()
    _refresh_db()
    return True


def unique_launcher_path(name: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"
    base = paths.user_apps_dir()
    dst = base / f"appwright-{slug}.desktop"
    n = 2
    while dst.exists():
        dst = base / f"appwright-{slug}-{n}.desktop"
        n += 1
    return dst


def create_launcher(name: str, exec_line: str, icon: str = "", comment: str = "", categories: str = "",
                    terminal: bool = False) -> Path:
    name = _clean(_("Name"), name, 200, True)
    exec_line = _clean(_("Command"), exec_line, 2000, True)
    dst = unique_launcher_path(name)
    df = DesktopFile("[Desktop Entry]\nType=Application\n")
    try:
        df.set_string("Name", name)
        df.set("Exec", exec_line)
        if icon.strip():
            df.set("Icon", _clean(_("Icon"), icon, 500))
        if comment.strip():
            df.set_string("Comment", _clean(_("Description"), comment, 400))
        if categories.strip():
            df.set("Categories", _clean(_("Categories"), categories, 300).rstrip(";") + ";")
    except ValueError as e:
        raise EditError(str(e))
    df.set("Terminal", "true" if terminal else "false")
    _atomic_write(dst, df.dumps())
    _refresh_db()
    return dst


# ---------------------------------------------------------------- desktop shortcut and start at login
def desktop_dir() -> Path:
    """Your Desktop folder (honours the language-specific name set in user-dirs.dirs)."""
    try:
        text = (paths.config_home() / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace")
        m = re.search(r'^XDG_DESKTOP_DIR="?([^"\n]+)"?', text, re.M)
        if m:
            p = Path(m.group(1).replace("$HOME", str(paths.home())))
            if paths.is_within(p, paths.home()):
                return p
    except OSError:
        pass
    return paths.home() / "Desktop"


def desktop_shortcut_path(app: App) -> Path:
    if "/" in app.id or app.id.startswith(".") or not app.id.endswith(".desktop"):
        raise EditError(_("This entry has an unusual name."))
    return desktop_dir() / app.id


def autostart_path(app: App) -> Path:
    if "/" in app.id or app.id.startswith(".") or not app.id.endswith(".desktop"):
        raise EditError(_("This entry has an unusual name."))
    return paths.config_home() / "autostart" / app.id


def has_desktop_shortcut(app: App) -> bool:
    return desktop_shortcut_path(app).exists()


def has_autostart(app: App) -> bool:
    return autostart_path(app).exists()


def set_desktop_shortcut(app: App, on: bool, runner=None) -> None:
    dst = desktop_shortcut_path(app)
    if not on:
        dst.unlink(missing_ok=True)
        return
    try:
        text = Path(app.path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise EditError(_("Couldn’t read the launcher: %s") % e)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(dst, text)
    os.chmod(dst, 0o755)                        # the desktop only launches shortcuts that are executable
    gio = shutil.which("gio")
    if gio:                                      # GNOME also wants the "Allow Launching" flag
        argv = [gio, "set", str(dst), "metadata::trusted", "true"]
        if runner is None:
            try:
                subprocess.run(argv, capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            runner(argv)


def set_autostart(app: App, on: bool) -> None:
    dst = autostart_path(app)
    if not on:
        dst.unlink(missing_ok=True)
        return
    try:
        df = DesktopFile.read(app.path)
    except OSError as e:
        raise EditError(_("Couldn’t read the launcher: %s") % e)
    df.set("X-GNOME-Autostart-enabled", "true")
    _atomic_write(dst, df.dumps())


def guess_name(filename: str) -> str:
    stem = re.sub(r"\.appimage$", "", Path(filename).name, flags=re.I)
    prev = None
    while prev != stem:
        prev = stem
        stem = _VERSIONISH.sub("", stem) or prev
    return stem.strip(" -_.") or Path(filename).stem


def create_from_file(file: Path, name: Optional[str] = None, icon: str = "", make_executable: bool = True) -> Path:
    """Add a program you already have (for example an AppImage) to the menu. The file is never run."""
    file = Path(file)
    if not file.is_file():
        raise EditError(_("That isn’t a file."))
    file = file.resolve()
    if make_executable and not os.access(file, os.X_OK):
        try:
            os.chmod(file, file.stat().st_mode | 0o100)
        except OSError as e:
            raise EditError(_("Couldn’t allow the file to run: %s") % e)
    if not os.access(file, os.X_OK):
        raise EditError(_("The file isn’t allowed to run. Allow it first, or tick the option to do so."))
    return create_launcher(name or guess_name(file.name), quote_exec_arg(str(file)) + " %U",
                           icon=icon or "application-x-executable")


def locate_icon(name: str) -> Optional[Path]:
    """If `name` is a file path that exists, return it (used for previews)."""
    if name.startswith("/") and Path(name).is_file():
        return Path(name)
    return None


def list_leftover_launchers() -> List[Path]:
    """Launchers made by Appwright whose program has gone (for tidy-up suggestions)."""
    out = []
    d = paths.user_apps_dir()
    if d.is_dir():
        for f in d.glob("appwright-*.desktop"):
            try:
                df = DesktopFile.read(f)
            except OSError:
                continue
            parts = df.get("Exec").split()
            if parts and parts[0].startswith("/") and not Path(parts[0]).exists():
                out.append(f)
    return out


__all__ = ["EditError", "apply_changes", "revert", "create_launcher", "create_from_file", "quote_exec_arg",
           "guess_name", "MAIN"]
