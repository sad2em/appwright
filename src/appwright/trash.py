"""Appwright's own recoverable trash.

Anything the app removes from your home folder goes here first, with a manifest, so a wrong guess can
be put back. Restore is deliberately strict: only to paths inside your home, never over an existing file.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence

from . import paths

MANIFEST = "manifest.json"
VERSION = 1


class TrashError(Exception):
    pass


@dataclass
class TrashItem:
    orig: Path
    stored: str


@dataclass
class TrashEntry:
    path: Path
    label: str
    created: float
    items: List[TrashItem] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def size(self) -> int:
        return sum(_size(self.path / i.stored) for i in self.items)


def _size(p: Path, limit: int = 50000) -> int:
    try:
        if p.is_symlink() or p.is_file():
            return p.lstat().st_size
        total = n = 0
        for f in p.rglob("*"):
            if f.is_file() and not f.is_symlink():
                n += 1
                if n > limit:
                    break
                total += f.stat().st_size
        return total
    except OSError:
        return 0


def _slug(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-")[:40] or "item"


def _safe_orig(p: Path) -> bool:
    return p.is_absolute() and ".." not in p.parts and paths.is_within(p.parent, paths.home())


def move_to_trash(files: Sequence[Path], label: str) -> Optional[TrashEntry]:
    """Move files/folders into a new trash entry. Items outside your home folder are refused."""
    todo = []
    for f in files:
        f = Path(f)
        if not (f.exists() or f.is_symlink()):
            continue
        if not _safe_orig(f):
            raise TrashError(f"refusing to move {f}: it is outside your home folder")
        if f == paths.home() or f.resolve() == paths.home().resolve():
            raise TrashError("refusing to move the home folder")
        todo.append(f)
    if not todo:
        return None
    root = paths.trash_dir()
    root.mkdir(parents=True, exist_ok=True)
    entry_dir = root / f"{int(time.time())}-{_slug(label)}-{secrets.token_hex(2)}"
    entry_dir.mkdir()
    items: List[TrashItem] = []
    try:
        for i, f in enumerate(todo):
            stored = f"{i}-{_slug(f.name)}"
            shutil.move(str(f), str(entry_dir / stored))
            items.append(TrashItem(f, stored))
    finally:
        manifest: dict = {"version": VERSION, "label": label, "created": time.time(),
                    "items": [{"orig": str(i.orig), "stored": i.stored} for i in items]}
        (entry_dir / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return TrashEntry(entry_dir, label, float(manifest["created"]), items)


def _load(entry_dir: Path) -> Optional[TrashEntry]:
    try:
        data = json.loads((entry_dir / MANIFEST).read_text(encoding="utf-8"))
        items = [TrashItem(Path(i["orig"]), str(i["stored"])) for i in data["items"]]
        return TrashEntry(entry_dir, str(data.get("label", entry_dir.name)), float(data.get("created", 0)), items)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def list_entries() -> List[TrashEntry]:
    root = paths.trash_dir()
    if not root.is_dir():
        return []
    entries = [e for e in (_load(d) for d in root.iterdir() if d.is_dir()) if e]
    return sorted(entries, key=lambda e: e.created, reverse=True)


def find_entry(name: str) -> Optional[TrashEntry]:
    for e in list_entries():
        if e.name == name:
            return e
    return None


def restore(entry: TrashEntry) -> List[Path]:
    """Put everything back. All checks run before anything moves, so a refusal changes nothing."""
    if entry.path.parent != paths.trash_dir():
        raise TrashError("not an Appwright trash entry")
    plan = []
    for item in entry.items:
        if "/" in item.stored or item.stored in ("", ".", ".."):
            raise TrashError("damaged trash entry")
        src = entry.path / item.stored
        if not (src.exists() or src.is_symlink()):
            continue
        if not _safe_orig(item.orig):
            raise TrashError(f"refusing to restore to {item.orig}: outside your home folder")
        if item.orig.exists() or item.orig.is_symlink():
            raise TrashError(f"{item.orig} already exists; not overwriting it")
        plan.append((src, item.orig))
    restored = []
    for src, dst in plan:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        restored.append(dst)
    shutil.rmtree(entry.path, ignore_errors=True)
    return restored


def empty(entries: Optional[Sequence[TrashEntry]] = None) -> int:
    """Permanently delete entries (default: all). Returns how many were deleted."""
    n = 0
    for e in (entries if entries is not None else list_entries()):
        if e.path.parent != paths.trash_dir():
            continue
        shutil.rmtree(e.path, ignore_errors=True)
        n += 1
    return n
