import pytest
from conftest import FakeRunner, write_desktop
from appwright import backends, removal, scanner, trash
from appwright.backends import RunResult
from appwright.model import App
from pathlib import Path


def app(env, name, source="deb", package="", **kw):
    p = write_desktop(env.sys_apps, name)
    a = App(id=p.name, name=name, path=p, origin="system", source=source, package=package or name.lower(), **kw)
    return a


def apt_runner(removed, flags=""):
    out = "".join(f"Remv {p} [1]\n" for p in removed)
    return FakeRunner({("apt-get", "-s"): RunResult(0, out, ""),
                       ("dpkg-query",): RunResult(0, flags, "")})


def test_plain_package_removal_plan(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Inkscape")
    r = apt_runner(["inkscape", "libfoo1", "libbar2"])
    plan = removal.plan_removal(a, [a], runner=r)
    assert plan.block is None and plan.irreversible and plan.needs_root
    assert plan.support_count == 2 and plan.forced == []
    assert plan.commands[0].argv == ["apt-get", "remove", "-y", "inkscape"]
    assert plan.commands_purge[0].argv[1] == "purge"


def test_forced_apps_listed_libraries_never(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    base = app(env, "Libreoffice-core", package="libreoffice-core")
    calc = app(env, "Calc", package="libreoffice-calc")
    r = apt_runner(["libreoffice-core", "libreoffice-calc", "libreoffice-common", "libfoo"])
    plan = removal.plan_removal(base, [base, calc], runner=r)
    assert [f.name for f in plan.forced] == ["Calc"]
    assert plan.support_count == 2
    assert not any("lib" in f.package and "office" not in f.package for f in plan.forced)


def test_optional_suite_members_and_replan(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    w = app(env, "Writer", package="libreoffice-writer", suite="LibreOffice")
    c = app(env, "Calc", package="libreoffice-calc", suite="LibreOffice")
    r = apt_runner(["libreoffice-writer"])
    plan = removal.plan_removal(w, [w, c], runner=r)
    assert [o.name for o in plan.optional] == ["Calc"]
    r2 = apt_runner(["libreoffice-writer", "libreoffice-calc"])
    plan2 = removal.with_extras(plan, [w, c], [c.id], runner=r2)
    assert plan2.commands[0].argv[-2:] == ["libreoffice-calc", "libreoffice-writer"]
    assert plan2.optional == []


@pytest.mark.parametrize("removed", [["vlc", "gnome-shell"], ["x", "network-manager"], ["vlc", "ubuntu-desktop"]])
def test_protected_blocks_before_any_command(env, monkeypatch, removed):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    r = apt_runner(removed)
    plan = removal.plan_removal(a, [a], runner=r)
    assert plan.block and plan.block.kind == "protected"
    with pytest.raises(removal.RemovalError):
        removal.execute(plan, runner=r, prefix=[])
    assert not any(c[0] == "apt-get" and "-s" not in c for c in r.calls)


def test_essential_flag_blocks(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    plan = removal.plan_removal(a, [a], runner=apt_runner(["vlc", "weirdpkg"], "weirdpkg\tyes\t\trequired\n"))
    assert plan.block and plan.block.kind == "protected"


def test_too_many_blocks(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    plan = removal.plan_removal(a, [a], runner=apt_runner(["vlc"] + [f"lib{i}" for i in range(80)]))
    assert plan.block.kind == "too-many"


def test_simulation_failures_block(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    locked = FakeRunner({("apt-get", "-s"): RunResult(100, "", "E: Could not get lock /var/lib/dpkg/lock-frontend")})
    assert removal.plan_removal(a, [a], runner=locked).block.kind == "locked"
    other = FakeRunner({("apt-get", "-s"): RunResult(100, "", "E: weird")})
    assert removal.plan_removal(a, [a], runner=other).block.kind == "failed"


def test_unsafe_package_name_blocked(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Evil", package="x; rm -rf /")
    r = apt_runner(["x"])
    plan = removal.plan_removal(a, [a], runner=r)
    assert plan.block and not any(c[0] == "apt-get" for c in r.calls)


def test_unknown_source_and_missing_manager(env, monkeypatch):
    a = app(env, "Mystery", source="system", package="")
    assert removal.plan_removal(a, [a], runner=FakeRunner()).block
    monkeypatch.setattr(backends.Apt, "available", lambda self: False)
    b = app(env, "Vlc")
    assert removal.plan_removal(b, [b], runner=FakeRunner()).block


def test_execute_runs_via_pkexec_and_classifies(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    plan = removal.plan_removal(a, [a], runner=apt_runner(["vlc"]))
    ok = FakeRunner()
    removal.execute(plan, runner=ok, prefix=["pkexec"])
    assert ok.calls[0][:3] == ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive"]
    for res, kind in [(RunResult(126), "cancelled"), (RunResult(127), "auth"),
                      (RunResult(100, "", "E: Could not get lock"), "locked")]:
        with pytest.raises(removal.RemovalError) as ei:
            removal.execute(plan, runner=FakeRunner(default=res), prefix=["pkexec"])
        assert ei.value.kind == kind
    with pytest.raises(removal.RemovalError) as ei:
        removal.execute(plan, runner=FakeRunner(), prefix=None)
    assert ei.value.kind == "auth"


def test_purge_used_when_removing_data(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    plan = removal.plan_removal(a, [a], runner=apt_runner(["vlc"]))
    r = FakeRunner()
    removal.execute(plan, remove_data=True, runner=r, prefix=[])
    assert "purge" in r.calls[0]


def test_flatpak_and_snap_plans(env, monkeypatch):
    monkeypatch.setattr(backends.Flatpak, "available", lambda self: True)
    monkeypatch.setattr(backends.Snap, "available", lambda self: True)
    f = App(id="org.gimp.GIMP.desktop", name="GIMP", path=env.home / "x", origin="flatpak-system", source="flatpak",
            package="org.gimp.GIMP")
    plan = removal.plan_removal(f, [f], runner=FakeRunner())
    assert plan.commands[0].argv == ["flatpak", "uninstall", "-y", "--system", "--noninteractive", "org.gimp.GIMP"]
    assert not plan.needs_root
    s = App(id="vlc_vlc.desktop", name="VLC", path=env.home / "y", origin="snap", source="snap", package="vlc")
    sp = removal.plan_removal(s, [s], runner=FakeRunner())
    assert sp.commands[0].argv == ["snap", "remove", "vlc"] and sp.needs_root
    run = FakeRunner(default=RunResult(1, "", "snap \"vlc\" has running apps (vlc)"))
    with pytest.raises(removal.RemovalError) as ei:
        removal.execute(sp, runner=run, prefix=[])
    assert ei.value.kind == "running"


def test_flatpak_leftovers_moved_to_trash(env, monkeypatch):
    monkeypatch.setattr(backends.Flatpak, "available", lambda self: True)
    data = env.home / ".var/app/org.gimp.GIMP"; data.mkdir(parents=True); (data / "cfg").write_text("x")
    f = App(id="org.gimp.GIMP.desktop", name="GIMP", path=env.home / "x", origin="flatpak-user", source="flatpak",
            package="org.gimp.GIMP")
    plan = removal.plan_removal(f, [f], runner=FakeRunner())
    assert [l.path for l in plan.leftovers] == [data]
    removal.execute(plan, remove_data=False, runner=FakeRunner(), prefix=[])
    assert data.exists()                       # kept by default
    res = removal.execute(plan, remove_data=True, runner=FakeRunner(), prefix=[])
    assert not data.exists() and res.restorable
    trash.restore(res.trash_entries[0])
    assert (data / "cfg").read_text() == "x"   # recoverable


def test_appimage_removal_moves_file_and_launcher_to_trash_and_undo(env):
    img = env.home / "Apps" / "Tool.AppImage"; img.parent.mkdir(); img.write_text("bin"); img.chmod(0o755)
    d = write_desktop(env.user_apps, "Tool", Exec=f"{img} %U")
    a = App(id="tool.desktop", name="Tool", path=d, origin="user", source="appimage", binary=img)
    plan = removal.plan_removal(a, [a], runner=FakeRunner())
    assert not plan.irreversible and not plan.needs_root and set(plan.files_to_trash) == {img, d}
    res = removal.execute(plan, runner=FakeRunner())
    assert not img.exists() and not d.exists()
    trash.restore(res.trash_entries[0])
    assert img.exists() and d.exists()


def test_manual_launcher_keeps_program(env):
    prog = env.home / "bin" / "mine"; prog.parent.mkdir(); prog.write_text("x")
    d = write_desktop(env.user_apps, "Mine", Exec=str(prog))
    a = App(id="mine.desktop", name="Mine", path=d, origin="user", source="manual", binary=prog)
    plan = removal.plan_removal(a, [a], runner=FakeRunner())
    removal.execute(plan, runner=FakeRunner())
    assert prog.exists() and not d.exists()


def test_appimage_outside_home_not_touched(env, tmp_path):
    img = tmp_path / "opt" / "Big.AppImage"; img.parent.mkdir(); img.write_text("x")
    d = write_desktop(env.user_apps, "Big", Exec=str(img))
    a = App(id="big.desktop", name="Big", path=d, origin="user", source="appimage", binary=img)
    plan = removal.plan_removal(a, [a], runner=FakeRunner())
    removal.execute(plan, runner=FakeRunner())
    assert img.exists() and not d.exists()


def test_override_copy_trashed_for_package_removal(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    a = app(env, "Vlc")
    ov = write_desktop(env.user_apps, "Vlc", Name="My Vlc")
    a.override_path, a.base_path = ov, a.path
    plan = removal.plan_removal(a, [a], runner=apt_runner(["vlc"]))
    res = removal.execute(plan, runner=FakeRunner(), prefix=[])
    assert not ov.exists() and res.restorable


def test_leftovers_exact_names_only_and_inside_home(env):
    (env.home / ".config").mkdir(); (env.home / ".config/inkscape").mkdir(); (env.home / ".config/inkscape-extras").mkdir()
    (env.home / ".config/gtk-3.0").mkdir(); (env.home / ".cache").mkdir(); (env.home / ".cache/inkscape").mkdir()
    a = App(id="inkscape.desktop", name="Inkscape", path=env.home / "p", origin="system", source="deb", package="inkscape")
    found = {l.path.name for l in removal.find_leftovers([a])}
    assert found == {"inkscape"} and len(removal.find_leftovers([a])) == 2
    g = App(id="share.desktop", name="Share", path=env.home / "p", origin="system", source="deb", package="share")
    assert removal.find_leftovers([g]) == []   # generic directory names are never matched
