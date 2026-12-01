"""Put “Manage in Appwright” into the right-click menu of programs (GNOME shows it next to New Window / Pin to Dock).

The desktop reads those items from each program’s own menu entry (`[Desktop Action …]`). For programs that
come from the system, Appwright makes a personal copy in your menu folder that only adds that one item
(marked so it is never treated as a change you made, and refreshed from the original each time). Turning the
option off removes the item again, and deletes copies that were made only for it."""
from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

from . import editor, paths
from .desktopfile import DesktopFile
from .i18n import _
from .model import App

ACTION_ID = "AppwrightManage"
SECTION = f"Desktop Action {ACTION_ID}"
_SAFE_ID = re.compile(r"[A-Za-z0-9._+\-]+\.desktop")


@dataclass
class SyncResult:
    changed: int = 0
    skipped: int = 0
    errors: int = 0


def _request_file() -> Path:
    return paths.cache_home() / "appwright" / "select-request"


def request(app_id: str) -> bool:
    """Ask a running (or soon to start) Appwright window to show this program."""
    if not _SAFE_ID.fullmatch(app_id):
        return False
    f = _request_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(app_id, encoding="utf-8")
        return True
    except OSError:
        return False


def take_request(max_age: float = 60.0) -> str:
    """The program asked for, once; "" when there is none (or it is stale)."""
    f = _request_file()
    try:
        age = time.time() - f.stat().st_mtime
        text = f.read_text(encoding="utf-8").strip()
        f.unlink(missing_ok=True)
    except OSError:
        return ""
    return text if age <= max_age and _SAFE_ID.fullmatch(text) else ""


def eligible(app: App) -> bool:
    return bool(_SAFE_ID.fullmatch(app.id)) and not app.system_item and app.path.exists()


def command() -> str:
    """How the menu item starts Appwright: the full path when we can find it (the desktop may not search ~/.local/bin)."""
    exe = shutil.which("appwright")
    if not exe and (paths.home() / ".local/bin/appwright").exists():
        exe = str(paths.home() / ".local/bin/appwright")
    return editor.quote_exec_arg(exe) if exe else "appwright"


def add_action(df: DesktopFile, did: str, cmd: str = "appwright") -> None:
    actions = df.get_list("Actions")
    if ACTION_ID not in actions:
        df.set("Actions", ";".join(actions + [ACTION_ID]) + ";")
    df.remove_section(SECTION)
    df.set_string("Name", _("Manage in Appwright"), SECTION)
    df.set("Exec", f"{cmd} select {did}", SECTION)


def strip_action(df: DesktopFile) -> None:
    actions = [a for a in df.get_list("Actions") if a != ACTION_ID]
    if actions:
        df.set("Actions", ";".join(actions) + ";")
    else:
        df.remove("Actions")
    df.remove_section(SECTION)


def has_action(df: DesktopFile) -> bool:
    return ACTION_ID in df.get_list("Actions")


def _write_if_changed(dst: Path, text: str) -> bool:
    try:
        if dst.read_text(encoding="utf-8", errors="replace") == text:
            return False
    except OSError:
        pass
    editor._atomic_write(dst, text)
    return True


def logout_command() -> List[str]:
    """The command that opens the desktop’s log-out screen, or [] when we don’t know one for this desktop."""
    for argv in (["gnome-session-quit", "--logout"], ["cinnamon-session-quit", "--logout"],
                 ["xfce4-session-logout", "--logout"], ["mate-session-save", "--logout-dialog"],
                 ["qdbus", "org.kde.Shutdown", "/Shutdown", "logout"]):
        if shutil.which(argv[0]):
            return argv
    return []


def count_installed() -> int:
    """How many entries in your menu folder carry the item right now."""
    n = 0
    d = paths.user_apps_dir()
    if d.is_dir():
        for f in d.glob("*.desktop"):
            try:
                if has_action(DesktopFile.read(f)):
                    n += 1
            except OSError:
                continue
    return n


def sync(apps: Iterable[App], on: bool) -> SyncResult:
    """Make every eligible program match the option. Never raises for a single bad file."""
    res = SyncResult()
    user_dir = paths.user_apps_dir()
    cmd = command()
    any_change = False
    for app in apps:
        if not eligible(app):
            res.skipped += 1
            continue
        try:
            in_user_dir = paths.is_within(app.path, user_dir)
            dst = user_dir / app.id
            df = DesktopFile.read(app.path)
            if on:
                if in_user_dir and df.get(editor.ACTION_MARK) and app.base_path is not None:
                    df = DesktopFile.read(app.base_path)          # refresh from the (possibly updated) original
                    add_action(df, app.id, cmd)
                    df.set(editor.ACTION_MARK, "true")
                elif in_user_dir:
                    if has_action(df) and df.get("Exec", "", SECTION) == f"{cmd} select {app.id}":
                        continue
                    add_action(df, app.id, cmd)
                else:
                    add_action(df, app.id, cmd)
                    df.set(editor.ACTION_MARK, "true")
                if _write_if_changed(dst, df.dumps()):
                    res.changed += 1
                    any_change = True
            elif in_user_dir and has_action(df):
                if df.get(editor.ACTION_MARK):
                    dst.unlink(missing_ok=True)
                else:
                    strip_action(df)
                    editor._atomic_write(dst, df.dumps())
                res.changed += 1
                any_change = True
        except (OSError, ValueError):
            res.errors += 1
    if any_change:
        editor._refresh_db()
    return res
