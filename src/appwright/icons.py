"""Find an icon for a program, without ever running it.

Order tried: inside an AppImage (read with `unsquashfs`, which lists and copies files out but executes nothing),
an image sitting next to the file, then an icon already installed on the system under the program's name.
If none is found the caller keeps a generic icon and the person can pick their own."""
from __future__ import annotations

import os
import re
import shutil
import struct
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence

from . import backends, paths
from .desktopfile import DesktopFile

MAX_ICON_BYTES = 5 * 1024 * 1024
MAX_DESKTOP_BYTES = 64 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
SIZE_DIRS = ("scalable", "512x512", "256x256", "192x192", "128x128", "96x96", "64x64", "48x48", "32x32")


@dataclass
class IconResult:
    value: str = ""            # a file path or a theme icon name; "" when nothing was found
    source: str = "none"       # inside | nearby | system | none
    path: Optional[Path] = None


@dataclass
class AppImageInfo:
    name: str = ""
    comment: str = ""
    categories: str = ""
    icon: Optional[Path] = None     # a private temporary copy, already checked
    workdir: Optional[Path] = None

    def cleanup(self) -> None:
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)


# ------------------------------------------------------------------ image checks
def image_kind(path: Path) -> Optional[str]:
    """'png' or 'svg' when the file really is one (by content, not by name); anything else is refused."""
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_ICON_BYTES or path.stat().st_size < 16:
            return None
        with open(path, "rb") as f:
            head = f.read(2048)
    except OSError:
        return None
    if head.startswith(PNG_MAGIC):
        return "png"
    if b"<svg" in head.lower() and b"\x00" not in head:
        return "svg"
    return None


def install_icon(src: Path, slug: str) -> Path:
    """Copy a checked image into Appwright's own icon folder and return the new path."""
    kind = image_kind(src)
    if kind is None:
        raise ValueError("not a PNG or SVG image")
    safe = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-") or "app"
    dest_dir = paths.appwright_data() / "icons"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{safe}.{kind}"
    for old in dest_dir.glob(f"{safe}.*"):
        if old != dest:
            old.unlink(missing_ok=True)
    shutil.copyfile(src, dest)
    os.chmod(dest, 0o644)
    return dest


# ------------------------------------------------------------------ AppImage (type 2) reading
def appimage_offset(path: Path) -> Optional[int]:
    """Where the embedded SquashFS starts: the end of the ELF section table (that is how AppImages are built)."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if len(head) < 64 or head[:4] != b"\x7fELF" or head[5] != 1:      # little-endian only
                return None
            if head[4] == 2:
                shoff, = struct.unpack_from("<Q", head, 0x28)
                shentsize, shnum = struct.unpack_from("<HH", head, 0x3A)
            elif head[4] == 1:
                shoff, = struct.unpack_from("<I", head, 0x20)
                shentsize, shnum = struct.unpack_from("<HH", head, 0x2E)
            else:
                return None
            offset = shoff + shentsize * shnum
            f.seek(offset)
            return offset if f.read(4) == b"hsqs" else None
    except (OSError, struct.error):
        return None


_LS_LINE = re.compile(r"^\S+\s+\S+\s+(\d+)\s+\S+\s+\S+\s+squashfs-root/([^/]+?)(?: -> .*)?$")


def parse_listing(text: str) -> List[tuple]:
    """(name, size) for the regular top-level files in `unsquashfs -ll` output."""
    out = []
    for line in text.splitlines():
        if not line or line[0] != "-":          # regular files only: symlinks and folders are never followed
            continue
        m = _LS_LINE.match(line)
        if m and not m.group(2).startswith("-"):     # a name like "-x" must never be read as an option
            pass
        else:
            m = None
        if m:
            out.append((m.group(2), int(m.group(1))))
    return out


def read_appimage(path: Path, runner: backends.Runner = backends.default_runner) -> Optional[AppImageInfo]:
    """Name, description, categories and icon from inside an AppImage. None when it can't be read safely
    (not a type-2 AppImage, or `unsquashfs` isn't installed)."""
    exe = shutil.which("unsquashfs")
    off = appimage_offset(path)
    if not exe or off is None:
        return None
    ls = runner([exe, "-o", str(off), "-ll", "-n", str(path)], timeout=30)
    if ls.rc != 0:
        return None
    files = parse_listing(ls.out)
    desktops = [n for n, s in files if n.endswith(".desktop") and s <= MAX_DESKTOP_BYTES][:1]
    images = [(n, s) for n, s in files if n.lower().endswith((".png", ".svg")) and s <= MAX_ICON_BYTES]
    if not desktops and not images:
        return None
    cache = paths.cache_home() / "appwright"
    cache.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="img-", dir=cache))
    info = AppImageInfo(workdir=work)
    wanted = desktops + [n for n, _s in images]
    res = runner([exe, "-o", str(off), "-n", "-f", "-d", str(work / "fs"), str(path)] + wanted[:40], timeout=60)
    root = work / "fs"
    if res.rc != 0 or not root.is_dir():
        info.cleanup()
        return None
    icon_name = ""
    for d in desktops:
        p = root / d
        if p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_DESKTOP_BYTES:
            try:
                df = DesktopFile.read(p)
            except OSError:
                continue
            info.name = df.get_localized("Name", []) or ""
            info.comment = df.get_localized("Comment", []) or ""
            info.categories = df.get("Categories")
            icon_name = df.get("Icon")
    ordered: List[str] = []
    for ext in (".png", ".svg"):
        if icon_name:
            ordered.append(icon_name + ext)
    ordered += [n for n, _s in images]
    for n in ordered:
        p = root / n
        if image_kind(p):
            info.icon = p
            break
    return info


# ------------------------------------------------------------------ nearby and system
def find_nearby(path: Path) -> Optional[Path]:
    """An image beside the file with the same base name (Tool.AppImage -> Tool.png)."""
    stem = re.sub(r"\.appimage$", "", path.name, flags=re.I)
    for ext in (".png", ".svg"):
        for cand in (path.with_name(stem + ext), path.with_name(stem.lower() + ext)):
            if image_kind(cand):
                return cand
    return None


def _icon_roots() -> List[Path]:
    roots = [paths.data_home() / "icons", paths.data_home() / "flatpak/exports/share/icons",
             Path("/var/lib/flatpak/exports/share/icons"), Path("/usr/local/share/icons"), Path("/usr/share/icons")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "").split(":"):
        if d:
            roots.append(Path(d) / "icons")
    seen, out = set(), []
    for r in roots:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


def find_system_icon(names: Sequence[str]) -> Optional[str]:
    """The name of an icon that is already installed for one of these program names."""
    wanted = []
    for n in names:
        n = n.strip().lower()
        for variant in (n, n.replace(" ", "-"), n.replace(" ", ""), n.replace("_", "-")):
            if variant and re.fullmatch(r"[a-z0-9][a-z0-9._+\-]{1,60}", variant) and variant not in wanted:
                wanted.append(variant)
    for name in wanted:
        for root in _icon_roots():
            for theme in ("hicolor",):
                for size in SIZE_DIRS:
                    for ext in (".svg", ".png"):
                        if (root / theme / size / "apps" / (name + ext)).is_file():
                            return name
            for ext in (".svg", ".png"):
                if (root.parent / "pixmaps" / (name + ext)).is_file():
                    return name
    return None


def discover_icon(path: Optional[Path], names: Sequence[str], slug: str,
                  info: Optional[AppImageInfo] = None) -> IconResult:
    """Best icon for a program. Never raises: a missing icon is a normal result."""
    try:
        if info and info.icon:
            dest = install_icon(info.icon, slug)
            return IconResult(str(dest), "inside", dest)
        if path is not None:
            near = find_nearby(path)
            if near:
                dest = install_icon(near, slug)
                return IconResult(str(dest), "nearby", dest)
        name = find_system_icon(list(names))
        if name:
            return IconResult(name, "system", None)
    except (OSError, ValueError):
        pass
    return IconResult("", "none", None)
