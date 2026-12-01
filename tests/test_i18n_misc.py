import gettext
import pytest
from pathlib import Path
from appwright import backends, i18n
from appwright.backends import RunResult
from conftest import FakeRunner


def test_i18n_falls_back_to_english_and_loads_catalogs(tmp_path):
    i18n.init("/nonexistent", ["xx"])
    assert i18n._("Hello") == "Hello" and i18n.ngettext("a", "b", 2) == "b"
    i18n.init(None, None)
    assert i18n._("Save") == "Save"
    i18n.init(str(tmp_path), ["zz"])           # a language with no catalogue is fine
    assert i18n._("Save") == "Save"


def test_dnf_and_pacman_owner_parsing(monkeypatch):
    f1, f2, f3 = Path("/usr/share/applications/a.desktop"), Path("/usr/share/applications/b.desktop"), Path("/usr/share/applications/c.desktop")
    r = FakeRunner({("rpm", "-qf"): RunResult(0, "gimp\nfile /usr/share/applications/b.desktop is not owned by any package\nvlc\n")})
    got = backends.Dnf().owners([f1, f2, f3], r)
    assert got == {f1: "gimp", f3: "vlc"}
    p = FakeRunner({("pacman", "-Qo"): RunResult(0, "/usr/share/applications/a.desktop is owned by gimp 2.10-1\n")})
    assert backends.Pacman().owners([f1], p) == {f1: "gimp"}


def test_dnf_and_pacman_commands_and_simulation(monkeypatch):
    monkeypatch.setattr(backends.shutil, "which", lambda n: "/usr/bin/" + n if n in ("dnf", "rpm", "pacman") else None)
    d = backends.Dnf()
    assert d.available()
    sim = d.simulate(["gimp"], FakeRunner({("dnf", "remove", "--assumeno"): RunResult(1,
          "Removing:\n gimp  x86_64  2  @f  1 M\n\nTransaction Summary\n Remove  1 Package\n")}))
    assert sim.ok and sim.removed == ["gimp"]
    assert d.remove_commands(["gimp"])[0].argv == ["dnf", "remove", "-y", "gimp"]
    pm = backends.Pacman()
    assert pm.simulate(["gimp"], FakeRunner({("pacman", "-Rsp"): RunResult(0, "gimp\n")})).removed == ["gimp"]
    assert pm.remove_commands(["gimp"], True)[0].argv == ["pacman", "-Rsn", "--noconfirm", "--", "gimp"]
    with pytest.raises(ValueError):
        pm.remove_commands(["--sysupgrade"])


def test_native_backend_selection_and_helpers(monkeypatch):
    for k in ("deb", "rpm", "pacman"):
        monkeypatch.setattr(backends._ALL[k].__class__, "available", lambda self: self.key == "rpm")
    assert backends.native().key == "rpm"
    assert backends.available_keys() == ["rpm"] or "rpm" in backends.available_keys()
    assert backends.lookup_owners([], FakeRunner()) == {}
    assert backends.get("nope") is None
