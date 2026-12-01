import shutil
import subprocess
import xml.dom.minidom
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_data_files_are_valid():
    for name in ("io.github.appwright.Appwright.metainfo.xml", "io.github.appwright.Appwright.svg"):
        xml.dom.minidom.parse(str(ROOT / "data" / name))
    desk = (ROOT / "data/io.github.appwright.Appwright.desktop").read_text()
    assert "Exec=appwright gui" in desk and "Icon=io.github.appwright.Appwright" in desk


def test_version_is_consistent():
    import appwright
    text = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{appwright.__version__}"' in text
    for f in ("packaging/PKGBUILD", "packaging/appwright.spec"):
        assert appwright.__version__ in (ROOT / f).read_text()
    assert appwright.__version__ in (ROOT / "data/io.github.appwright.Appwright.metainfo.xml").read_text()
    assert appwright.__version__ in (ROOT / "CHANGELOG.md").read_text()


def test_pot_covers_all_strings(tmp_path):
    subprocess.run(["python3", str(ROOT / "tools/gen_pot.py")], check=True, capture_output=True)
    pot = (ROOT / "po/appwright.pot").read_text()
    assert 'msgid "Add a program to the menu"' in pot and 'msgid "Keep my settings and data"' in pot


@pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="dpkg-deb not available")
def test_deb_builds_and_contains_expected_files(tmp_path):
    r = subprocess.run(["sh", str(ROOT / "packaging/build-deb.sh"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    deb = next(tmp_path.glob("*.deb"))
    listing = subprocess.run(["dpkg-deb", "-c", str(deb)], capture_output=True, text=True).stdout
    for needle in ("usr/bin/appwright", "dist-packages/appwright/cli.py", "applications/io.github.appwright.Appwright.desktop",
                   "metainfo/io.github.appwright.Appwright.metainfo.xml", "scalable/apps/io.github.appwright.Appwright.svg"):
        assert needle in listing, needle
    assert "__pycache__" not in listing
    info = subprocess.run(["dpkg-deb", "-I", str(deb)], capture_output=True, text=True).stdout
    assert "python3-gi" in info and "gir1.2-gtk-4.0" in info


def test_installer_installs_runs_and_uninstalls(tmp_path):
    out = subprocess.run(["sh", str(ROOT / "tools/make-installer.sh")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    inst = ROOT / "dist/appwright-install.sh"
    home = tmp_path / "h"; home.mkdir()
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "XDG_DATA_HOME": ""}
    env.pop("XDG_DATA_HOME")
    r = subprocess.run(["sh", str(inst), "--user"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    wrapper = home / ".local/bin/appwright"
    assert wrapper.exists() and (home / ".local/share/applications/io.github.appwright.Appwright.desktop").exists()
    v = subprocess.run([str(wrapper), "--version"], env=env, capture_output=True, text=True)
    assert v.returncode == 0 and "0.3.0" in v.stdout
    subprocess.run(["sh", str(inst), "--uninstall"], env=env, check=True, capture_output=True)
    assert not wrapper.exists()
    assert subprocess.run(["sh", str(inst), "--bogus"], env=env, capture_output=True).returncode == 2


def _installer(tmp_path):
    out = subprocess.run(["sh", str(ROOT / "tools/make-installer.sh")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    home = tmp_path / "h"; home.mkdir()
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    return ROOT / "dist/appwright-install.sh", home, env


def _run(inst, env, *args, stdin=subprocess.DEVNULL):
    return subprocess.run(["sh", str(inst), "--user", *args], env=env, capture_output=True, text=True, stdin=stdin)


def test_installer_compares_versions_and_asks(tmp_path):
    inst, home, env = _installer(tmp_path)
    first = _run(inst, env)
    assert first.returncode == 0 and "updated" not in first.stdout
    build = home / ".local/share/appwright/BUILD"
    assert build.read_text().strip().isdigit()
    again = _run(inst, env)                                       # same build: nothing to do
    assert "up to date" in again.stdout
    build.write_text("1\n")                                       # pretend the installed one is older
    ask = _run(inst, env)                                         # no terminal, no --yes: asks to rerun, changes nothing
    assert "newer one" in ask.stdout and "--yes" in ask.stdout and build.read_text().strip() == "1"
    upd = _run(inst, env, "--yes")
    assert "updated" in upd.stdout and build.read_text().strip() != "1"
    build.write_text("99999999999999\n")                          # installed one is newer than the installer
    newer = _run(inst, env)
    assert "newer Appwright" in newer.stdout and build.read_text().strip() == "99999999999999"
    assert "updated" in _run(inst, env, "--force").stdout or build.read_text().strip() != "99999999999999"


def test_installer_handles_older_semver_and_missing_build(tmp_path):
    inst, home, env = _installer(tmp_path)
    _run(inst, env)
    init = home / ".local/share/appwright/appwright/__init__.py"
    init.write_text(init.read_text().replace('"0.3.0"', '"0.1.9"'))
    (home / ".local/share/appwright/BUILD").unlink()
    r = _run(inst, env, "--yes")
    assert "0.1.9" in r.stdout and "updated" in r.stdout
