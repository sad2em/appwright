from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .i18n import _

SOURCES = ("deb", "rpm", "pacman", "flatpak", "snap", "appimage", "manual", "system")
NATIVE_SOURCES = ("deb", "rpm", "pacman")

# Sidebar filter keys -> the sources they include
FILTERS = {
    "system-packages": ("deb", "rpm", "pacman", "system"),
    "flatpak": ("flatpak",),
    "snap": ("snap",),
    "appimage": ("appimage",),
    "custom": ("manual",),
}


def source_label(source: str) -> str:
    return {
        "deb": _("System package"), "rpm": _("System package"), "pacman": _("System package"),
        "system": _("System package"), "flatpak": "Flatpak", "snap": "Snap", "appimage": "AppImage",
        "manual": _("Custom launcher"),
    }.get(source, source)


@dataclass
class App:
    id: str
    name: str
    path: Path
    origin: str                      # user | system | flatpak-user | flatpak-system | snap
    source: str = "system"           # one of SOURCES
    package: str = ""                # package name / flatpak id / snap name
    comment: str = ""
    exec: str = ""
    icon: str = ""
    categories: str = ""
    terminal: bool = False
    nodisplay: bool = False          # effective: not shown in the menu
    hidden_by_user: bool = False     # you hid it
    system_item: bool = False        # behind-the-scenes entry, not meant for the menu
    binary: Optional[Path] = None
    base_path: Optional[Path] = None      # the system file this entry overrides, if any
    override_path: Optional[Path] = None  # your personal copy, if any
    suite: str = ""                  # e.g. "LibreOffice"
    size_bytes: Optional[int] = None
    broken: bool = False             # its program file is gone, so the entry can't start anything

    @property
    def overridden(self) -> bool:
        return self.override_path is not None and self.base_path is not None

    @property
    def visible(self) -> bool:
        return not self.nodisplay and not self.system_item

    @property
    def flatpak_scope(self) -> str:
        return "--system" if self.origin == "flatpak-system" else "--user"

    @property
    def filter_key(self) -> str:
        for key, sources in FILTERS.items():
            if self.source in sources:
                return key
        return "system-packages"

    @property
    def command_editable(self) -> bool:
        """The command is shown directly only for things the user made or downloaded."""
        return self.source in ("appimage", "manual")
