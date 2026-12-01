import io
import json
import pytest
from conftest import write_desktop
from appwright import cli


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    rc = cli.run(list(argv), out, err)
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture
def cenv(env, monkeypatch):
    write_desktop(env.sys_apps, "Alpha")
    write_desktop(env.sys_apps, "Alphabet")
    write_desktop(env.sys_apps, "Hidden Helper", NoDisplay="true")
    monkeypatch.setattr(cli.scanner, "scan", lambda: _orig(resolve_owners=False, desktops=[], locales=[]))
    return env


from appwright import scanner as _s
_orig = _s.scan


def test_list_and_json(cenv):
    rc, out, _e = run("list")
    assert rc == 0 and "alpha.desktop" in out and "hidden-helper" not in out
    rc, out, _e = run("--json", "list", "--all")
    data = json.loads(out)
    assert {d["id"] for d in data} >= {"alpha.desktop", "hidden-helper.desktop"}


def test_show_find_rules(cenv):
    assert run("show", "alpha.desktop")[0] == 0
    rc, _o, err = run("show", "alpha")          # exact name beats partial
    assert rc == 0
    rc, _o, err = run("show", "alph")           # ambiguous
    assert rc == 1 and "several" in err
    assert run("show", "nothing-here")[0] == 1


def test_set_hide_unhide_revert(cenv):
    assert run("set", "alpha.desktop", "--name", "Renamed", "--terminal", "yes")[0] == 0
    assert "Renamed" in run("list")[1]
    assert run("hide", "alpha.desktop")[0] == 0 and "alpha.desktop" not in run("list")[1]
    assert run("unhide", "alpha.desktop")[0] == 0
    assert run("revert", "alpha.desktop")[0] == 0 and "Alpha\t" in run("list")[1]
    assert run("set", "alpha.desktop")[0] == 2
    rc, _o, err = run("set", "alpha.desktop", "--name", "bad\nname")
    assert rc == 1 and err


def test_add_and_usage_errors(cenv):
    assert run("add", "--name", "Mine", "--command", "/bin/true")[0] == 0
    assert "Mine" in run("list")[1]
    assert run("add")[0] == 2
    assert run("bogus-command")[0] == 2


def test_remove_previews_by_default_and_blocks(cenv, monkeypatch):
    from appwright import backends, removal
    from appwright.backends import RunResult
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    calls = []
    def fake(argv, timeout=120, env=None):
        calls.append(list(argv))
        if argv[:2] == ["apt-get", "-s"]:
            return RunResult(0, "Remv alpha [1]\n", "")
        return RunResult(0)
    monkeypatch.setattr(backends, "default_runner", fake)
    monkeypatch.setattr(removal.backends, "default_runner", fake)
    monkeypatch.setattr(cli.scanner, "scan", lambda: _orig(owner_lookup=lambda fs: {f: ("deb", f.stem) for f in fs},
                                                            size_lookup=lambda d: {}, desktops=[], locales=[]))
    rc, out, _e = run("remove", "alpha.desktop")
    assert rc == 0 and "--yes" in out, (rc, out, _e)
    assert not any(c[0] == "apt-get" and "-s" not in c for c in calls)


def test_trash_commands(cenv, env):
    f = env.home / "z"; f.write_text("1")
    from appwright import trash
    e = trash.move_to_trash([f], "z")
    assert e.name in run("trash", "list")[1]
    assert run("trash", "restore")[0] == 2 and run("trash", "restore", "nope")[0] == 1
    assert run("trash", "restore", e.name)[0] == 0 and f.exists()
    assert run("trash", "empty")[0] == 0


def test_settings_doctor_version(cenv):
    assert run("settings", "--theme", "dark")[0] == 0 and "dark" in run("settings")[1]
    rc, out, _e = run("doctor")
    assert rc == 0 and "apt" in out
    assert run("--version")[0] == 0
