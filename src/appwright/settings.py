"""Small persisted settings. A damaged file never breaks the app; it falls back to defaults."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from . import paths

THEMES = ("system", "light", "dark")


@dataclass
class Settings:
    theme: str = "system"
    show_hidden_in_all: bool = False
    first_run_done: bool = False
    logout_hint_shown: bool = False
    menu_integration: bool = True        # add “Manage in Appwright” to programs’ right-click menus

    def validated(self) -> "Settings":
        if self.theme not in THEMES:
            self.theme = "system"
        self.show_hidden_in_all = bool(self.show_hidden_in_all)
        self.first_run_done = bool(self.first_run_done)
        self.menu_integration = bool(self.menu_integration)
        self.logout_hint_shown = bool(self.logout_hint_shown)
        return self


def load(path: Optional[Path] = None) -> Settings:
    path = path or paths.settings_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return Settings()
    s = Settings()
    for key in ("theme", "show_hidden_in_all", "first_run_done", "menu_integration", "logout_hint_shown"):
        if key in data:
            setattr(s, key, data[key])
    return s.validated()


def save(settings: Settings, path: Optional[Path] = None) -> None:
    path = path or paths.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(settings.validated()), indent=2), encoding="utf-8")
    os.replace(tmp, path)
