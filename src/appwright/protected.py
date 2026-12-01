"""Safety net for removals: parts of the system that must never be offered for removal.

This list is intentionally broad. Wrongly blocking a harmless package costs a click in a terminal;
wrongly allowing one can leave a computer that won't start."""
from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import List, Mapping, Optional, Sequence

from .i18n import _

MAX_REMOVAL = 60  # a removal that touches more packages than this is treated as suspicious

PROTECTED_PATTERNS = (
    # desktop environments and their meta packages
    "ubuntu-desktop*", "ubuntu-minimal", "ubuntu-standard", "ubuntu-session", "ubuntu-mate-*", "ubuntu-budgie-*",
    "ubuntu-unity-*", "kubuntu-*", "xubuntu-*", "lubuntu-*", "edubuntu-*", "linuxmint*", "mint-*", "mintsystem",
    "task-*-desktop", "task-desktop", "gnome-core", "gnome", "kde-standard", "kde-full", "kde-plasma-desktop",
    "plasma-desktop*", "plasma-workspace*", "plasma-meta", "kwin*", "gnome-shell*", "gnome-session*", "mutter*",
    "gdm*", "sddm*", "lightdm*", "cinnamon", "cinnamon-session*", "cinnamon-desktop*", "mate-session-manager*",
    "mate-desktop-environment*", "xfce4-session*", "xfwm4*", "xfdesktop4*", "lxqt-session*", "budgie-desktop*",
    "fedora-release*", "fedora-workstation*", "base", "base-devel",
    # display servers
    "xorg*", "xserver-xorg*", "xwayland", "wayland*",
    # network
    "network-manager*", "networkmanager*", "wpasupplicant", "wpa-supplicant", "iwd", "netplan.io", "ifupdown",
    # init, kernel, boot
    "systemd*", "udev", "dbus*", "polkit*", "policykit-1*", "pipewire*", "wireplumber", "pulseaudio*",
    "grub*", "shim*", "efibootmgr", "linux-image-*", "linux-generic*", "linux-modules*", "linux-firmware",
    "kernel", "kernel-core", "kernel-modules*", "linux", "linux-lts", "linux-zen", "initramfs-tools*", "dracut*",
    "mkinitcpio*",
    # core userland
    "libc6*", "libc-bin", "glibc*", "bash", "dash", "coreutils", "util-linux*", "login", "passwd", "sudo",
    "sudo-rs", "base-files", "base-passwd", "filesystem", "ca-certificates", "perl-base", "python3",
    "python3-minimal", "python3.*", "python",
    # the tools that manage programs
    "dpkg", "apt", "apt-utils", "libapt*", "rpm", "rpm-*", "dnf*", "yum", "pacman", "flatpak", "snapd",
    "packagekit*",
    # this application and what it needs
    "appwright*", "python3-gi*", "python-gobject", "python3-gobject", "gir1.2-gtk-4*", "gtk4", "libgtk-4*",
)


@dataclass
class PkgFlags:
    essential: bool = False
    protected: bool = False
    priority: str = ""


@dataclass
class Block:
    kind: str                      # protected | too-many | failed | needed | locked
    message: str
    packages: List[str] = field(default_factory=list)


def normalize(pkg: str) -> str:
    return pkg.split(":", 1)[0].strip().lower()


def is_protected_name(pkg: str) -> bool:
    name = normalize(pkg)
    return any(fnmatchcase(name, pat) for pat in PROTECTED_PATTERNS)


def evaluate(removed: Sequence[str], flags: Optional[Mapping[str, PkgFlags]] = None,
             limit: int = MAX_REMOVAL) -> Optional[Block]:
    """Return a Block if removing this set of packages must not be offered."""
    flags = flags or {}
    hits = []
    for pkg in removed:
        f = flags.get(pkg) or flags.get(normalize(pkg))
        if is_protected_name(pkg) or (f and (f.essential or f.protected or f.priority == "required")):
            hits.append(pkg)
    if hits:
        return Block("protected",
                     _("It’s part of your desktop. Removing it would also remove other parts your computer "
                       "needs to start and connect to the network."), hits)
    if len(removed) > limit:
        return Block("too-many",
                     _("Removing it would take a very large number of other things with it. "
                       "Appwright won’t do that automatically."), [])
    return None
