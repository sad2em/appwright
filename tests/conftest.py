import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from appwright import backends  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A fake home with its own XDG folders; nothing touches the real one."""
    home = tmp_path / "home"
    home.mkdir()
    for v in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_DATA_DIRS",
              "XDG_CURRENT_DESKTOP", "LANGUAGE", "LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LANG", "C")
    sysdir = tmp_path / "usr-share"
    (sysdir / "applications").mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_DIRS", str(sysdir))
    (home / ".local/share/applications").mkdir(parents=True)

    class E:
        pass
    e = E()
    e.home, e.sys_apps, e.user_apps = home, sysdir / "applications", home / ".local/share/applications"
    return e


def write_desktop(directory: Path, name: str, **kw) -> Path:
    fields = {"Type": "Application", "Name": name, "Exec": name.lower()}
    fields.update(kw)
    text = "[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in fields.items())
    p = directory / f"{name.lower().replace(' ', '-')}.desktop"
    p.write_text(text)
    return p


class FakeRunner:
    """Records every command and answers from a table; never runs anything."""
    def __init__(self, table=None, default=None):
        self.calls, self.table = [], table or {}
        self.default = default or backends.RunResult(0, "", "")

    def __call__(self, argv, timeout=120, env=None):
        self.calls.append(list(argv))
        for prefix, res in self.table.items():
            if tuple(argv[:len(prefix)]) == prefix:
                return res(argv) if callable(res) else res
        return self.default


@pytest.fixture
def fake_runner():
    return FakeRunner
