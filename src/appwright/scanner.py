"""Find every program on the computer, whatever installed it, and say where each came from."""
from __future__ import annotations

import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import backends, paths
from .desktopfile import DesktopFile
from .editor import ACTION_MARK
from .model import NATIVE_SOURCES, App

_FIELD_CODE = re.compile(r"%[a-zA-Z%]")
_LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG")

# first words of package names that group unrelated programs, so they never form a "suite"
GENERIC_SUITE_TOKENS = {"gnome", "kde", "plasma", "xfce4", "xfce", "mate", "lxqt", "cinnamon", "python3", "python",
                        "lib", "org", "com", "gir1.2", "fonts", "ubuntu", "linux", "gtk", "qt", "kio", "k"}
SUITE_NAMES = {"libreoffice": "LibreOffice", "gimp": "GIMP", "calligra": "Calligra", "texlive": "TeX Live",
               "openjdk": "OpenJDK", "qutebrowser": "qutebrowser"}

# Asking the package manager "who owns this file?" is the slow part of a scan, and the answer for an
# unchanged file never changes, so it is remembered for the life of the process.
_sad2em_CACHE: Dict[Tuple[str, int], Tuple[str, str]] = {}
_SIZE_CACHE: Dict[Tuple[str, str], int] = {}


def clear_cache() -> None:
    _sad2em_CACHE.clear()
    _SIZE_CACHE.clear()


def _mtime(p: Path) -> Optional[int]:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return None


OwnerLookup = Callable[[Sequence[Path]], Dict[Path, Tuple[str, str]]]
SizeLookup = Callable[[Dict[str, List[str]]], Dict[Tuple[str, str], int]]


@dataclass
class ScanResult:
    apps: List[App] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def desktop_id(root: Path, file: Path) -> str:
    return str(file.relative_to(root)).replace("/", "-")


def current_locales() -> List[str]:
    for var in _LOCALE_VARS:
        val = os.environ.get(var)
        if val:
            return [v for v in val.split(":") if v]
    return []


def exec_binary(exec_line: str) -> Optional[Path]:
    """Best effort: the real executable behind an Exec= line."""
    try:
        toks = shlex.split(_FIELD_CODE.sub("", exec_line))
    except ValueError:
        return None
    while toks and (toks[0] == "env" or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0])):
        toks.pop(0)
    if not toks:
        return None
    first = toks[0]
    if first.startswith("/"):
        return Path(first)
    found = shutil.which(first)
    return Path(found) if found else None


def shown_in(df: DesktopFile, desktops: Sequence[str]) -> bool:
    if not desktops:
        return True
    low = {d.lower() for d in desktops}
    only = {x.lower() for x in df.get_list("OnlyShowIn")}
    never = {x.lower() for x in df.get_list("NotShowIn")}
    if only and not (low & only):
        return False
    return not (never and (low & never))


def tryexec_ok(df: DesktopFile) -> bool:
    t = df.get("TryExec")
    if not t:
        return True
    return (os.path.isabs(t) and os.access(t, os.X_OK)) or shutil.which(t) is not None


def _flag_hidden(df: DesktopFile) -> bool:
    return df.get_bool("NoDisplay") or df.get_bool("Hidden")


def _is_appimage(exec_line: str, df: DesktopFile) -> bool:
    return "appimage" in exec_line.lower() or bool(df.get("X-AppImage-Version"))


def scan(*, resolve_owners: bool = True, owner_lookup: Optional[OwnerLookup] = None,
         size_lookup: Optional[SizeLookup] = None, desktops: Optional[Sequence[str]] = None,
         locales: Optional[Sequence[str]] = None, runner: backends.Runner = backends.default_runner) -> ScanResult:
    desktops = paths.current_desktops() if desktops is None else list(desktops)
    locales = current_locales() if locales is None else list(locales)
    result = ScanResult()
    roots = paths.application_roots()

    found: Dict[str, List[Tuple[Path, str]]] = {}
    ids_in_order: List[str] = []
    for root, origin in roots:
        if not root.is_dir():
            continue
        try:
            files = sorted(root.rglob("*.desktop"))
        except OSError as e:
            result.warnings.append(f"{root}: {e}")
            continue
        for f in files:
            try:
                if not f.is_file():
                    continue
                did = desktop_id(root, f)
            except (OSError, ValueError):
                continue
            if did not in found:
                found[did] = []
                ids_in_order.append(did)
            found[did].append((f, origin))

    apps: List[App] = []
    for did in ids_in_order:
        entries = found[did]
        eff_path, eff_origin = entries[0]
        base_path: Optional[Path] = None
        base_origin = ""
        if eff_origin == "user":
            for p, o in entries[1:]:
                base_path, base_origin = p, o
                break
        try:
            df = DesktopFile.read(eff_path)
            dfb = DesktopFile.read(base_path) if base_path else None
        except OSError as e:
            result.warnings.append(f"{eff_path}: {e}")
            continue
        if df.get("Type", "Application") != "Application":
            continue

        ex = df.get("Exec")
        app = App(
            id=did,
            name=df.get_localized("Name", locales) or did.removesuffix(".desktop"),
            path=eff_path, origin=eff_origin,
            comment=df.get_localized("Comment", locales), exec=ex, icon=df.get("Icon"),
            categories=df.get("Categories"), terminal=df.get_bool("Terminal"),
            binary=exec_binary(ex) if ex else None,
        )
        app.nodisplay = _flag_hidden(df)
        env_ok = shown_in(df, desktops) and tryexec_ok(df)

        if base_path is not None and dfb is not None:
            app.base_path, app.override_path = base_path, eff_path
            if df.get(ACTION_MARK):
                app.override_path = None                 # only carries the right-click item: not a change you made
            origin = base_origin
            base_hidden = _flag_hidden(dfb) or not shown_in(dfb, desktops)
            if app.nodisplay and not base_hidden:
                app.hidden_by_user = True
            elif app.nodisplay and base_hidden:
                app.system_item = True
            elif not env_ok:
                app.system_item = True
        else:
            origin = eff_origin
            if app.nodisplay:
                if eff_origin == "user":
                    app.hidden_by_user = True
                else:
                    app.system_item = True
            elif not env_ok:
                app.system_item = True

        if origin.startswith("flatpak"):
            app.origin = origin
            app.source, app.package = "flatpak", did.removesuffix(".desktop")
        elif origin == "snap":
            app.origin = origin
            app.source, app.package = "snap", did.removesuffix(".desktop").split("_")[0]
        elif origin == "user":
            app.source = "appimage" if _is_appimage(ex, df) else "manual"
            if app.binary and app.binary.is_absolute() and not app.binary.exists():
                app.broken = True                      # the program file was moved or deleted
            if app.source == "appimage" and app.binary:
                try:
                    app.size_bytes = app.binary.stat().st_size
                except OSError:
                    pass
        else:
            app.source = "system"
        apps.append(app)

    if resolve_owners:
        pending = [a for a in apps if a.source == "system"]
        files = [a.base_path or a.path for a in pending]
        def cached_lookup(fs: Sequence[Path]) -> Dict[Path, Tuple[str, str]]:
            out: Dict[Path, Tuple[str, str]] = {}
            todo: List[Path] = []
            for f in fs:
                m = _mtime(f)
                hit = _sad2em_CACHE.get((str(f), m)) if m is not None else None
                if hit is not None:
                    if hit[1]:
                        out[f] = hit
                else:
                    todo.append(f)
            if todo:
                got = backends.lookup_owners(todo, runner)
                for f in todo:
                    m = _mtime(f)
                    if m is not None:
                        _sad2em_CACHE[(str(f), m)] = got.get(f, ("", ""))
                out.update(got)
            return out
        lookup = owner_lookup or cached_lookup
        try:
            owners = lookup(files)
        except Exception as e:  # a broken package tool must not hide the whole list
            result.warnings.append(f"package owner lookup failed: {e}")
            owners = {}
        for a in pending:
            hit = owners.get(a.base_path or a.path)
            if hit:
                a.source, a.package = hit
        by_source: Dict[str, List[str]] = {}
        for a in apps:
            if a.source in NATIVE_SOURCES and a.package:
                by_source.setdefault(a.source, []).append(a.package)
        try:
            if size_lookup:
                sizes = size_lookup(by_source)
            else:
                missing = {src: [n for n in names if (src, n) not in _SIZE_CACHE] for src, names in by_source.items()}
                _SIZE_CACHE.update(backends.lookup_sizes({k: v for k, v in missing.items() if v}, runner))
                sizes = {(src, n): _SIZE_CACHE[(src, n)] for src, names in by_source.items() for n in names
                         if (src, n) in _SIZE_CACHE}
        except Exception as e:
            result.warnings.append(f"size lookup failed: {e}")
            sizes = {}
        for a in apps:
            if (a.source, a.package) in sizes:
                a.size_bytes = sizes[(a.source, a.package)]

    compute_suites(apps)
    result.apps = sorted(apps, key=lambda a: a.name.casefold())
    return result


def compute_suites(apps: Sequence[App]) -> None:
    """Label programs that come from one family of packages (e.g. LibreOffice Writer, Calc, Draw)."""
    groups: Dict[str, List[App]] = {}
    for a in apps:
        a.suite = ""
        if a.source in NATIVE_SOURCES and a.package and a.visible:
            token = a.package.split("-")[0].lower()
            if token and token not in GENERIC_SUITE_TOKENS and len(token) >= 3:
                groups.setdefault(token, []).append(a)
    for token, members in groups.items():
        if len({m.package for m in members}) >= 2:
            name = SUITE_NAMES.get(token, token.capitalize())
            for m in members:
                m.suite = name
