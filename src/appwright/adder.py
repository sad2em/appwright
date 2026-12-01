"""Add anything to the menu: an AppImage, a program file, a script, a .jar, a downloaded folder, an existing
.desktop file, a website, or a typed command. `inspect` works out what it is and fills in a name, description and
icon; `add` writes the launcher. Nothing that is added is ever run."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence
from urllib.parse import urlparse

from . import backends, editor, icons, paths
from .desktopfile import DesktopFile
from .editor import EditError
from .i18n import _

DISCOVERY_DIRS = ("Applications", "Downloads", ".local/bin", "bin", "Desktop")
SCRIPT_EXT = {".sh": "sh", ".py": "python3", ".pl": "perl", ".rb": "ruby", ".js": "node"}


class AddError(EditError):
    pass


@dataclass
class Candidate:
    kind: str                                   # appimage | executable | script | jar | folder | desktop | web | command
    name: str
    exec: str = ""
    icon: str = ""
    icon_source: str = "none"                   # inside | nearby | system | none
    comment: str = ""
    categories: str = ""
    terminal: bool = False
    source: Optional[Path] = None
    needs_chmod: bool = False
    desktop_text: str = ""                      # kind == desktop: the file to install as it is
    notes: List[str] = field(default_factory=list)


# ------------------------------------------------------------------ helpers
def _looks_like_appimage(p: Path) -> bool:
    if p.name.lower().endswith(".appimage"):
        return True
    try:
        with open(p, "rb") as f:
            head = f.read(16)
        return head[:4] == b"\x7fELF" and head[8:10] == b"AI"
    except OSError:
        return False


def _is_elf(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def _shebang(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(2) == b"#!"
    except OSError:
        return False


def _pretty(name: str) -> str:
    base = re.sub(r"[-_.]+", " ", name).strip()
    return base[:1].upper() + base[1:] if base else name


def _exec_for(path: Path, *extra: str) -> str:
    return " ".join([editor.quote_exec_arg(str(path))] + list(extra))


def existing_targets() -> set:
    """Programs that already have a launcher in your own menu folder (so we never add one twice)."""
    out = set()
    d = paths.user_apps_dir()
    if d.is_dir():
        for f in d.glob("*.desktop"):
            try:
                ex = DesktopFile.read(f).get("Exec")
                for tok in shlex.split(re.sub(r"%[a-zA-Z%]", "", ex)):
                    if tok.startswith("/"):
                        out.add(os.path.realpath(tok))
            except (OSError, ValueError):
                continue
    return out


def _finish_icon(c: Candidate, path: Optional[Path], names: Sequence[str],
                 info: Optional[icons.AppImageInfo] = None) -> None:
    res = icons.discover_icon(path, names, c.name, info)
    c.icon, c.icon_source = res.value, res.source


# ------------------------------------------------------------------ inspect
def inspect(raw: object, runner: backends.Runner = backends.default_runner) -> Candidate:
    text = str(raw).strip()
    if not text:
        raise AddError(_("Choose a file, or type a command or a web address."))
    if re.match(r"^https?://", text, re.I):
        return _inspect_web(text)
    if text.startswith("file://"):
        text = urlparse(text).path
    if text.startswith("~"):
        text = os.path.expanduser(text)
    if text.startswith("/"):
        p = Path(text)
        if not p.exists():
            raise AddError(_("That file or folder doesn’t exist."))
        if p.is_dir():
            return _inspect_folder(p, runner)
        return _inspect_file(p, runner)
    return _inspect_command(text)


def _inspect_web(url: str) -> Candidate:
    host = urlparse(url).hostname or url
    if re.search(r"[\x00-\x1f\s\"'`$\\]", url):
        raise AddError(_("That web address has characters that can’t be used."))
    c = Candidate("web", _pretty(re.sub(r"^www\.", "", host).split(".")[0]), exec=f"xdg-open {editor.quote_exec_arg(url)}",
                  categories="Network;", comment=url)
    c.icon = icons.find_system_icon([c.name, "web-browser"]) or "web-browser"
    c.icon_source = "system"
    c.notes.append(_("Opens this address in your web browser."))
    return c


def _inspect_command(text: str) -> Candidate:
    try:
        toks = shlex.split(text)
    except ValueError:
        raise AddError(_("That command has an unclosed quote."))
    if not toks:
        raise AddError(_("Type a command."))
    found = shutil.which(toks[0])
    if not found:
        raise AddError(_("“%s” isn’t a program on this computer.") % toks[0])
    c = Candidate("command", _pretty(Path(toks[0]).name), exec=text)
    _finish_icon(c, None, [Path(toks[0]).name])
    return c


def _inspect_folder(d: Path, runner: backends.Runner) -> Candidate:
    """A downloaded or extracted program folder: find the file that starts it."""
    name = d.name.lower()
    pool: List[Path] = []
    for sub in (d, d / "bin"):
        if sub.is_dir():
            for f in sorted(sub.iterdir()):
                if f.is_file() and os.access(f, os.X_OK) and (_is_elf(f) or _shebang(f)):
                    pool.append(f)
    if not pool:
        raise AddError(_("Couldn’t find a program to start inside that folder."))
    best = next((f for f in pool if f.name.lower() in (name, name.split("-")[0])), pool[0])
    c = _inspect_file(best, runner)
    c.kind = "folder"
    c.name = _pretty(d.name.split("-")[0]) if c.name == _pretty(best.name) else c.name
    if len(pool) > 1:
        c.notes.append(_("Found %d programs in that folder. Using “%s”.") % (len(pool), best.name))
    return c


def _inspect_file(p: Path, runner: backends.Runner) -> Candidate:
    suffix = p.suffix.lower()
    if suffix == ".desktop":
        return _inspect_desktop(p)
    if _looks_like_appimage(p):
        info = icons.read_appimage(p, runner)
        try:
            c = Candidate("appimage", (info.name if info and info.name else editor.guess_name(p.name)),
                          source=p, needs_chmod=not os.access(p, os.X_OK))
            c.exec = _exec_for(p, "%U")
            if info:
                c.comment, c.categories = info.comment, info.categories
            _finish_icon(c, p, [c.name, editor.guess_name(p.name)], info)
        finally:
            if info:
                info.cleanup()
        if c.needs_chmod:
            c.notes.append(_("Appwright will allow this file to run. It isn’t run now."))
        if info is None and shutil.which("unsquashfs") is None and c.icon_source == "none":
            c.notes.append(_("To find icons inside AppImage files automatically, install “squashfs-tools”."))
        return c
    if suffix == ".jar":
        c = Candidate("jar", _pretty(p.stem), source=p, exec=f"java -jar {editor.quote_exec_arg(str(p))}")
        _finish_icon(c, p, [p.stem])
        if not shutil.which("java"):
            c.notes.append(_("Java doesn’t seem to be installed, so this may not start."))
        return c
    if suffix in SCRIPT_EXT or _shebang(p):
        runnable = os.access(p, os.X_OK)
        interp = "" if runnable else SCRIPT_EXT.get(suffix, "sh") + " "
        c = Candidate("script", _pretty(p.stem), source=p, terminal=True,
                      exec=interp + editor.quote_exec_arg(str(p)))
        _finish_icon(c, p, [p.stem])
        c.notes.append(_("Scripts usually print text, so it will open in a terminal window. You can change that."))
        return c
    if _is_elf(p):
        c = Candidate("executable", _pretty(p.name), source=p, needs_chmod=not os.access(p, os.X_OK),
                      exec=_exec_for(p))
        _finish_icon(c, p, [p.name])
        if c.needs_chmod:
            c.notes.append(_("Appwright will allow this file to run. It isn’t run now."))
        return c
    raise AddError(_("Appwright doesn’t know how to start that kind of file."))


def _inspect_desktop(p: Path) -> Candidate:
    try:
        df = DesktopFile.read(p)
    except OSError as e:
        raise AddError(_("Couldn’t read that file: %s") % e)
    if df.get("Type") != "Application" or not df.get("Name") or not df.get("Exec"):
        raise AddError(_("That isn’t a complete menu entry (it needs a Name and a command)."))
    c = Candidate("desktop", df.get_localized("Name", []) or p.stem, exec=df.get("Exec"), icon=df.get("Icon"),
                  icon_source="inside" if df.get("Icon") else "none", comment=df.get_localized("Comment", []),
                  categories=df.get("Categories"), terminal=df.get_bool("Terminal"), source=p,
                  desktop_text=p.read_text(encoding="utf-8", errors="replace"))
    c.notes.append(_("This menu entry will be added as it is."))
    return c


# ------------------------------------------------------------------ add
def add(c: Candidate, *, name: Optional[str] = None, comment: Optional[str] = None, icon: Optional[str] = None,
        terminal: Optional[bool] = None) -> Path:
    name = (name if name is not None else c.name).strip()
    comment = c.comment if comment is None else comment
    icon_value = c.icon if icon is None else icon.strip()
    term = c.terminal if terminal is None else terminal
    if c.source is not None and c.kind != "desktop":
        real = os.path.realpath(c.source)
        if real in existing_targets():
            raise AddError(_("“%s” is already in your menu.") % name)
    if c.needs_chmod and c.source is not None:
        try:
            os.chmod(c.source, c.source.stat().st_mode | stat.S_IXUSR)
        except OSError as e:
            raise AddError(_("Couldn’t allow the file to run: %s") % e)
    if c.kind == "desktop":
        df = DesktopFile(c.desktop_text)
        try:
            df.set_string("Name", name)
            df.drop_localized("Name")
            if icon_value:
                df.set("Icon", icon_value)
        except ValueError as e:
            raise AddError(str(e))
        dst = editor.unique_launcher_path(name)
        editor._atomic_write(dst, df.dumps())
        editor._refresh_db()
        return dst
    return editor.create_launcher(name, c.exec, icon=icon_value, comment=comment, categories=c.categories,
                                  terminal=term)


# ------------------------------------------------------------------ discovery
def discover(limit: int = 12, extra_dirs: Sequence[Path] = ()) -> List[Path]:
    """AppImage files lying around in the usual folders that aren't in the menu yet (newest first)."""
    have = existing_targets()
    seen, found = set(), []
    dirs = [paths.home() / d for d in DISCOVERY_DIRS] + list(extra_dirs)
    for d in dirs:
        try:
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if f.name.lower().endswith(".appimage") and f.is_file():
                    real = os.path.realpath(f)
                    if real not in have and real not in seen:
                        seen.add(real)
                        found.append(f)
        except OSError:
            continue
    found.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return found[:limit]
