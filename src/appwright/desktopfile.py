"""Lossless .desktop reader/writer.

Edits touch only the lines they must. Comments, unknown keys, translated keys, other groups and the
original line endings are preserved.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Sequence, Union

_KEY = re.compile(r"^\s*([A-Za-z0-9-]+(?:\[[^\]]*\])?)\s*=(.*)$")
_SEC = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")

MAIN = "Desktop Entry"
_UNESC = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def unescape(value: str) -> str:
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == "\\" and i + 1 < len(value) and value[i + 1] in _UNESC:
            out.append(_UNESC[value[i + 1]])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def escape(value: str) -> str:
    """Escape for a `string` value. Control characters are refused, never silently dropped."""
    if _CTRL.search(value):
        raise ValueError("control characters are not allowed")
    return value.replace("\\", "\\\\")


def locale_candidates(locale_name: str) -> List[str]:
    """'ar_SY.UTF-8@x' -> ['ar_SY@x', 'ar_SY', 'ar@x', 'ar'] (spec order)."""
    if not locale_name or locale_name in ("C", "POSIX"):
        return []
    name, _at, mod = locale_name.partition("@")
    name = name.split(".")[0]
    mod = "@" + mod if mod else ""
    lang, _, country = name.partition("_")
    out = []
    if country:
        out.append(f"{lang}_{country}{mod}")
        out.append(f"{lang}_{country}")
    if mod:
        out.append(f"{lang}{mod}")
    out.append(lang)
    return [c for i, c in enumerate(out) if c and c not in out[:i]]


class DesktopFile:
    def __init__(self, text: str = "") -> None:
        self._pristine = text
        self.bom = text.startswith("﻿")
        if self.bom:
            text = text[1:]
        self.eol = "\r\n" if "\r\n" in text else "\n"
        lines = re.split(r"\r\n|\n", text)
        if lines and lines[-1] == "":
            lines.pop()
        self.lines: List[str] = lines
        self._snapshot = list(lines)

    @classmethod
    def read(cls, path: Union[Path, str]) -> "DesktopFile":
        return cls(Path(path).read_text(encoding="utf-8", errors="replace"))

    # -- lookup ---------------------------------------------------------
    def _find(self, key: str, section: str = MAIN) -> Optional[int]:
        cur = None
        for i, line in enumerate(self.lines):
            m = _SEC.match(line)
            if m:
                cur = m.group(1)
                continue
            if cur == section:
                k = _KEY.match(line)
                if k and k.group(1) == key:
                    return i
        return None

    def get(self, key: str, default: str = "", section: str = MAIN) -> str:
        i = self._find(key, section)
        if i is None:
            return default
        m = _KEY.match(self.lines[i])
        return m.group(2).strip() if m else default

    def get_string(self, key: str, default: str = "", section: str = MAIN) -> str:
        return unescape(self.get(key, default, section))

    def get_localized(self, key: str, locales: Sequence[str] = (), section: str = MAIN) -> str:
        for loc in locales:
            for cand in locale_candidates(loc):
                i = self._find(f"{key}[{cand}]", section)
                if i is not None:
                    m = _KEY.match(self.lines[i])
                    if m and m.group(2).strip():
                        return unescape(m.group(2).strip())
        return self.get_string(key, "", section)

    def get_bool(self, key: str, section: str = MAIN) -> bool:
        return self.get(key, "", section).lower() == "true"

    def get_list(self, key: str, section: str = MAIN) -> List[str]:
        raw = self.get(key, "", section)
        items, cur, i = [], [], 0
        while i < len(raw):
            c = raw[i]
            if c == "\\" and i + 1 < len(raw) and raw[i + 1] == ";":
                cur.append(";")
                i += 2
                continue
            if c == ";":
                items.append("".join(cur))
                cur = []
            else:
                cur.append(c)
            i += 1
        if cur:
            items.append("".join(cur))
        return [x for x in items if x]

    def has_section(self, section: str) -> bool:
        for line in self.lines:
            m = _SEC.match(line)
            if m and m.group(1) == section:
                return True
        return False

    # -- mutation -------------------------------------------------------
    def set(self, key: str, value: str, section: str = MAIN) -> None:
        if _CTRL.search(value):
            raise ValueError(f"control character in value for {key}")
        if not re.fullmatch(r"[A-Za-z0-9-]+(\[[^\]\n]*\])?", key):
            raise ValueError(f"invalid key {key!r}")
        i = self._find(key, section)
        new = f"{key}={value}"
        if i is not None:
            self.lines[i] = new
            return
        start, end = None, len(self.lines)
        for n, line in enumerate(self.lines):
            m = _SEC.match(line)
            if m:
                if start is not None:
                    end = n
                    break
                if m.group(1) == section:
                    start = n
        if start is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines += [f"[{section}]", new]
            return
        pos = end
        while pos > start + 1 and not self.lines[pos - 1].strip():
            pos -= 1
        self.lines.insert(pos, new)

    def set_string(self, key: str, value: str, section: str = MAIN) -> None:
        self.set(key, escape(value), section)

    def set_bool(self, key: str, value: bool, section: str = MAIN) -> None:
        if value:
            self.set(key, "true", section)
        else:
            self.remove(key, section)

    def remove(self, key: str, section: str = MAIN) -> None:
        i = self._find(key, section)
        if i is not None:
            del self.lines[i]

    def remove_section(self, section: str) -> None:
        keep, cur = [], None
        for line in self.lines:
            m = _SEC.match(line)
            if m:
                cur = m.group(1)
            if cur != section:
                keep.append(line)
        while keep and not keep[-1].strip() and len(keep) < len(self.lines):
            keep.pop()
        self.lines = keep

    def drop_localized(self, key: str, section: str = MAIN) -> None:
        """Remove Name[xx]-style variants so an edited base value is what shows."""
        cur = None
        keep = []
        for line in self.lines:
            m = _SEC.match(line)
            if m:
                cur = m.group(1)
            elif cur == section:
                k = _KEY.match(line)
                if k and k.group(1).startswith(key + "["):
                    continue
            keep.append(line)
        self.lines = keep

    def dumps(self) -> str:
        if self.lines == self._snapshot:
            return self._pristine  # untouched files come back byte for byte
        return ("﻿" if self.bom else "") + "".join(l + self.eol for l in self.lines)
