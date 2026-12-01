"""Light/dark decision logic, kept free of GTK so it can be tested.

"Follow system" can't be read the same way on every desktop, so several sources are consulted in order:
the freedesktop portal, GNOME's setting, KDE's colour scheme, then the GTK theme name.
"""
from __future__ import annotations

import re
from typing import Optional


def portal_to_dark(value: Optional[int]) -> Optional[bool]:
    """org.freedesktop.appearance color-scheme: 1 = dark, 2 = light, 0 = no preference."""
    return {1: True, 2: False}.get(value) if value is not None else None


def gnome_color_scheme_to_dark(value: Optional[str]) -> Optional[bool]:
    return {"prefer-dark": True, "prefer-light": False}.get(value or "")


def kde_scheme_to_dark(kdeglobals_text: Optional[str]) -> Optional[bool]:
    if not kdeglobals_text:
        return None
    m = re.search(r"^ColorScheme\s*=\s*(.+)$", kdeglobals_text, re.M)
    if not m:
        return None
    return "dark" in m.group(1).lower()


def theme_name_to_dark(name: Optional[str]) -> Optional[bool]:
    if not name:
        return None
    return True if "dark" in name.lower() else None


def system_prefers_dark(portal: Optional[int] = None, gnome: Optional[str] = None,
                        kde_text: Optional[str] = None, theme_name: Optional[str] = None) -> bool:
    for decided in (portal_to_dark(portal), gnome_color_scheme_to_dark(gnome),
                    kde_scheme_to_dark(kde_text), theme_name_to_dark(theme_name)):
        if decided is not None:
            return decided
    return False


def effective_dark(setting: str, system_dark: bool) -> bool:
    if setting == "dark":
        return True
    if setting == "light":
        return False
    return system_dark


def parse_portal_output(text: str) -> Optional[int]:
    """gdbus prints something like "(<<uint32 1>>,)" for the color-scheme setting."""
    m = re.search(r"uint32\s+(\d+)", text or "")
    return int(m.group(1)) if m else None


def detect_system_dark(runner=None, theme_name: Optional[str] = None) -> bool:
    """Ask the desktop what it prefers: portal, then GNOME setting, then KDE file, then the theme's name."""
    from . import backends, paths
    run = runner or backends.default_runner
    portal = None
    r = run(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop", "--object-path",
             "/org/freedesktop/portal/desktop", "--method", "org.freedesktop.portal.Settings.Read",
             "org.freedesktop.appearance", "color-scheme"], timeout=3)
    if r.rc == 0:
        portal = parse_portal_output(r.out)
    gnome = None
    g = run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"], timeout=3)
    if g.rc == 0:
        gnome = g.out.strip().strip("'")
    kde = None
    try:
        kde = (paths.config_home() / "kdeglobals").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return system_prefers_dark(portal, gnome, kde, theme_name)
