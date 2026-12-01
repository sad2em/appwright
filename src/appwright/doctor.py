"""A plain report of what Appwright can and can't do on this computer."""
from __future__ import annotations

import os
import shutil
import sys
from typing import Dict, List, Tuple

from . import __version__, backends, paths


def gtk_status() -> Tuple[bool, str]:
    try:
        import gi  # type: ignore[import-not-found]
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk  # type: ignore[import-not-found]
        return True, f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}"
    except Exception as e:  # noqa: BLE001 - any failure means "no GUI here"
        return False, str(e).splitlines()[0] if str(e) else "not available"


def report() -> List[Tuple[str, bool, str]]:
    rows: List[Tuple[str, bool, str]] = [("Appwright", True, __version__),
                                         ("Python", True, sys.version.split()[0])]
    ok, info = gtk_status()
    rows.append(("GTK 4 (window)", ok, info))
    for key, label in (("deb", "apt / dpkg"), ("rpm", "dnf / rpm"), ("pacman", "pacman"),
                       ("flatpak", "Flatpak"), ("snap", "Snap")):
        b = backends.get(key)
        rows.append((label, bool(b and b.available()), "found" if b and b.available() else "not found"))
    pk = shutil.which("pkexec")
    rows.append(("pkexec (asks for your password)", bool(pk) or os.geteuid() == 0,
                 "running as administrator" if os.geteuid() == 0 else (pk or "not found")))
    rows.append(("Desktop", True, ", ".join(paths.current_desktops()) or "unknown"))
    rows.append(("Your menu entries folder", True, str(paths.user_apps_dir())))
    return rows


def format_report() -> str:
    return "\n".join(f"{'ok ' if ok else '-- '} {name}: {info}" for name, ok, info in report())
