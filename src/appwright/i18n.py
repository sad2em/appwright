"""Translation helpers. All user-visible strings go through `_()` so a language can be added
later with a .po file and no code changes (v0.2 ships English only)."""
from __future__ import annotations

import gettext
from typing import Optional, Sequence

DOMAIN = "appwright"
_translation: gettext.NullTranslations = gettext.NullTranslations()


def init(localedir: Optional[str] = None, languages: Optional[Sequence[str]] = None) -> None:
    global _translation
    try:
        _translation = gettext.translation(DOMAIN, localedir=localedir,
                                           languages=list(languages) if languages else None, fallback=True)
    except Exception:  # a broken catalogue must never stop the app
        _translation = gettext.NullTranslations()


def _(message: str) -> str:
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    return _translation.ngettext(singular, plural, n)
