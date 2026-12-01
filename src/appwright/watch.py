"""Notice when programs are installed or removed elsewhere, so the list updates by itself.

A cheap polling snapshot of the menu folders: portable, no extra libraries, and easy to test."""
from __future__ import annotations

import os
from typing import Callable, Optional, Tuple

from . import paths

Snapshot = Tuple[Tuple[str, int, int], ...]


def snapshot() -> Snapshot:
    out = []
    for root, _origin in paths.application_roots():
        try:
            if not root.is_dir():
                continue
            for dirpath, _dirs, files in os.walk(root):
                out.append((dirpath, os.stat(dirpath).st_mtime_ns, 0))
                for fname in files:
                    if fname.endswith(".desktop"):
                        fp = os.path.join(dirpath, fname)
                        try:
                            s = os.stat(fp)
                        except OSError:
                            continue
                        out.append((fp, s.st_mtime_ns, s.st_size))
        except OSError:
            continue
    return tuple(sorted(out))


class Watcher:
    def __init__(self, snapshot_fn: Callable[[], Snapshot] = snapshot) -> None:
        self._fn = snapshot_fn
        self._last: Optional[Snapshot] = None

    def changed(self) -> bool:
        """True when something changed since the previous call (False on the very first call)."""
        cur = self._fn()
        first = self._last is None
        changed = (not first) and cur != self._last
        self._last = cur
        return changed

    def reset(self) -> None:
        self._last = self._fn()
