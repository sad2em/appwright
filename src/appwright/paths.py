"""XDG path helpers. Everything is resolved at call time so tests can redirect the environment."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or home() / ".local/share")


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config")


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or home() / ".cache")


def state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or home() / ".local/state")


def user_apps_dir() -> Path:
    return data_home() / "applications"


def appwright_data() -> Path:
    return data_home() / "appwright"


def config_dir() -> Path:
    return config_home() / "appwright"


def settings_file() -> Path:
    return config_dir() / "settings.json"


def trash_dir() -> Path:
    return appwright_data() / "trash"


def backups_dir() -> Path:
    return appwright_data() / "backups"


def current_desktops() -> List[str]:
    raw = os.environ.get("XDG_CURRENT_DESKTOP", "")
    return [d for d in raw.split(":") if d]


def _origin_for(d: Path) -> str:
    """Flatpak and Snap folders are often listed inside XDG_DATA_DIRS; label them by where they really are."""
    share = d
    try:
        if share == data_home() / "flatpak/exports/share":
            return "flatpak-user"
        if share == Path("/var/lib/flatpak/exports/share"):
            return "flatpak-system"
        if share == Path("/var/lib/snapd/desktop"):
            return "snap"
    except OSError:
        pass
    return "system"


def application_roots() -> List[Tuple[Path, str]]:
    """(applications dir, origin) in XDG precedence order, the user's own directory first. Folders named in
    XDG_DATA_DIRS keep the order the desktop itself uses."""
    roots: List[Tuple[Path, str]] = [(user_apps_dir(), "user")]
    dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for d in dirs.split(":"):
        if d:
            roots.append((Path(d) / "applications", _origin_for(Path(d))))
    roots += [
        (data_home() / "flatpak/exports/share/applications", "flatpak-user"),
        (Path("/var/lib/flatpak/exports/share/applications"), "flatpak-system"),
        (Path("/var/lib/snapd/desktop/applications"), "snap"),
    ]
    seen, out = set(), []
    for p, o in roots:
        if p not in seen:
            seen.add(p)
            out.append((p, o))
    return out


def is_within(path: Path, parent: Path) -> bool:
    """True if `path` is `parent` or inside it, after resolving symlinks and `..`."""
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError, RuntimeError):
        return False
