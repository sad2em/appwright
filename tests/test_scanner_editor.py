import os
import stat
from pathlib import Path
import pytest
from conftest import write_desktop
from appwright import editor, paths, scanner
from appwright.desktopfile import DesktopFile
from appwright.editor import EditError


def scan(env, **kw):
    kw.setdefault("resolve_owners", False)
    kw.setdefault("desktops", [])
    kw.setdefault("locales", [])
    return scanner.scan(**kw)


def by_id(res, i):
    return next(a for a in res.apps if a.id == i)


def test_basic_scan_and_sources(env):
    write_desktop(env.sys_apps, "Vlc")
    write_desktop(env.user_apps, "Mine", Exec="/home/x/bin/mine")
    write_desktop(env.user_apps, "Tool", Exec="/home/x/Apps/Tool-1.2-x86_64.AppImage %U")
    res = scan(env)
    assert by_id(res, "vlc.desktop").source == "system"
    assert by_id(res, "mine.desktop").source == "manual"
    assert by_id(res, "tool.desktop").source == "appimage"
    assert res.warnings == []


def test_flatpak_and_snap_roots(env, monkeypatch):
    fp = env.home / ".local/share/flatpak/exports/share/applications"
    fp.mkdir(parents=True)
    (fp / "org.gimp.GIMP.desktop").write_text("[Desktop Entry]\nType=Application\nName=GIMP\nExec=flatpak run org.gimp.GIMP\n")
    sn = Path("/var/lib/snapd/desktop/applications")
    res = scan(env)
    a = by_id(res, "org.gimp.GIMP.desktop")
    assert a.source == "flatpak" and a.package == "org.gimp.GIMP" and a.flatpak_scope == "--user"


def test_user_override_and_hidden_vs_system(env):
    write_desktop(env.sys_apps, "Foo")
    write_desktop(env.user_apps, "Foo", Name="Foo Edited")
    write_desktop(env.sys_apps, "Bar")
    write_desktop(env.user_apps, "Bar", NoDisplay="true")
    write_desktop(env.sys_apps, "Helper", NoDisplay="true")
    res = scan(env)
    foo, bar, helper = by_id(res, "foo.desktop"), by_id(res, "bar.desktop"), by_id(res, "helper.desktop")
    assert foo.name == "Foo Edited" and foo.overridden and foo.visible
    assert bar.hidden_by_user and not bar.visible and not bar.system_item
    assert helper.system_item and not helper.hidden_by_user and not helper.visible


def test_onlyshowin_tryexec_and_type(env):
    write_desktop(env.sys_apps, "Kdeonly", OnlyShowIn="KDE;")
    write_desktop(env.sys_apps, "Gone", TryExec="/nonexistent/bin/gone")
    write_desktop(env.sys_apps, "Link", Type="Link")
    write_desktop(env.sys_apps, "NotGnome", NotShowIn="GNOME;")
    res = scan(env, desktops=["GNOME"])
    assert by_id(res, "kdeonly.desktop").system_item
    assert by_id(res, "gone.desktop").system_item
    assert by_id(res, "notgnome.desktop").system_item
    assert all(a.id != "link.desktop" for a in res.apps)
    assert not by_id(scan(env, desktops=["KDE"]), "kdeonly.desktop").system_item


def test_localized_name(env):
    (env.sys_apps / "x.desktop").write_text("[Desktop Entry]\nType=Application\nName=Files\nName[ar]=الملفات\nExec=x\n")
    assert by_id(scan(env, locales=["ar_SY.UTF-8"]), "x.desktop").name == "الملفات"
    assert by_id(scan(env, locales=["fr"]), "x.desktop").name == "Files"


def test_subdirectory_ids_and_broken_files(env):
    sub = env.sys_apps / "kde"
    sub.mkdir()
    write_desktop(sub, "Okular")
    (env.sys_apps / "broken.desktop").write_bytes(b"\xff\xfe\x00garbage")
    (env.sys_apps / "dir.desktop").mkdir()
    res = scan(env)
    assert by_id(res, "kde-okular.desktop")
    assert all(a.id != "dir.desktop" for a in res.apps)  # a folder named *.desktop is ignored, not a crash


def test_owner_lookup_and_suites(env):
    for n in ("Writer", "Calc", "Draw"):
        write_desktop(env.sys_apps, n)
    write_desktop(env.sys_apps, "Lone")
    owners = {env.sys_apps / "writer.desktop": ("deb", "libreoffice-writer"), env.sys_apps / "calc.desktop": ("deb", "libreoffice-calc"),
              env.sys_apps / "draw.desktop": ("deb", "libreoffice-draw"), env.sys_apps / "lone.desktop": ("deb", "gnome-lone")}
    res = scanner.scan(owner_lookup=lambda fs: owners, size_lookup=lambda d: {("deb", "libreoffice-calc"): 4096},
                       desktops=[], locales=[])
    assert by_id(res, "calc.desktop").suite == "LibreOffice" and by_id(res, "calc.desktop").size_bytes == 4096
    assert by_id(res, "lone.desktop").suite == ""  # generic token never forms a suite


def test_lookup_failure_does_not_hide_apps(env):
    write_desktop(env.sys_apps, "A")
    def boom(fs):
        raise RuntimeError("dpkg exploded")
    res = scanner.scan(owner_lookup=boom, desktops=[], locales=[])
    assert len(res.apps) == 1 and res.warnings


def test_exec_binary():
    assert scanner.exec_binary("/opt/x/app --flag %U") == Path("/opt/x/app")
    assert scanner.exec_binary("env FOO=1 /opt/y %F") == Path("/opt/y")
    assert scanner.exec_binary('"unterminated') is None
    assert scanner.exec_binary("") is None
    assert scanner.exec_binary("sh -c x").name == "sh"


# ------------------------------------------------------------------ editor
def make_app(env, **kw):
    write_desktop(env.sys_apps, "Foo", **kw)
    return by_id(scan(env), "foo.desktop")


def test_edit_system_entry_makes_override_not_touching_original(env):
    app = make_app(env, **{"Name[ar]": "فو"})
    orig = (env.sys_apps / "foo.desktop").read_text()
    editor.apply_changes(app, name="Renamed", comment="hello", terminal=True)
    assert (env.sys_apps / "foo.desktop").read_text() == orig
    df = DesktopFile.read(env.user_apps / "foo.desktop")
    assert df.get("Name") == "Renamed" and df.get("Comment") == "hello" and df.get_bool("Terminal")
    assert "Name[ar]" not in df.dumps()
    new = by_id(scan(env), "foo.desktop")
    assert new.overridden and new.name == "Renamed"


def test_revert(env):
    app = make_app(env)
    editor.apply_changes(app, name="X")
    app = by_id(scan(env), "foo.desktop")
    assert editor.revert(app) is True
    assert not (env.user_apps / "foo.desktop").exists() and by_id(scan(env), "foo.desktop").name == "Foo"
    assert editor.revert(by_id(scan(env), "foo.desktop")) is False


@pytest.mark.parametrize("field,val", [("name", "a\nExec=evil"), ("name", ""), ("name", "   "), ("exec", "x\r\ny"),
                                        ("comment", "a\x00b"), ("icon", "a\nb"), ("categories", "A\nB"), ("name", "x" * 500)])
def test_validation_rejects(env, field, val):
    app = make_app(env)
    with pytest.raises(EditError):
        editor.apply_changes(app, **{field: val})
    assert not (env.user_apps / "foo.desktop").exists()


def test_unknown_field_and_bad_id(env):
    app = make_app(env)
    with pytest.raises(EditError):
        editor.apply_changes(app, hacker="x")
    app.id = "../evil.desktop"
    with pytest.raises(EditError):
        editor.apply_changes(app, name="x")
    app.id = "sub/evil.desktop"
    with pytest.raises(EditError):
        editor.apply_changes(app, name="x")


def test_exec_change_removes_tryexec_and_hide_show(env):
    app = make_app(env, TryExec="/bin/true")
    editor.apply_changes(app, exec="/bin/true --new")
    df = DesktopFile.read(env.user_apps / "foo.desktop")
    assert df.get("Exec") == "/bin/true --new" and df.get("TryExec") == ""
    app = by_id(scan(env), "foo.desktop")
    editor.apply_changes(app, show_in_menu=False)
    assert by_id(scan(env), "foo.desktop").hidden_by_user
    editor.apply_changes(by_id(scan(env), "foo.desktop"), show_in_menu=True)
    assert by_id(scan(env), "foo.desktop").visible


def test_backup_made_on_second_edit(env):
    app = make_app(env)
    editor.apply_changes(app, name="One")
    editor.apply_changes(by_id(scan(env), "foo.desktop"), name="Two")
    assert list(paths.backups_dir().iterdir())


def test_categories_get_semicolon(env):
    app = make_app(env)
    editor.apply_changes(app, categories="Graphics;Utility")
    assert DesktopFile.read(env.user_apps / "foo.desktop").get("Categories") == "Graphics;Utility;"


def test_create_launcher_unique_names(env):
    a = editor.create_launcher("My Tool", "/bin/true", comment="c", categories="Utility")
    b = editor.create_launcher("My Tool", "/bin/true")
    assert a != b and a.name == "appwright-my-tool.desktop" and b.name == "appwright-my-tool-2.desktop"
    assert editor.create_launcher("!!!", "x").name == "appwright-app.desktop"
    with pytest.raises(EditError):
        editor.create_launcher("a\nb", "x")
    with pytest.raises(EditError):
        editor.create_launcher("ok", "")


@pytest.mark.parametrize("arg,expected", [("simple", "simple"), ("a b", '"a b"'), ("a$b", '"a\\\\$b"'),
                                          ('q"x', '"q\\\\"x"'), ("", '""')])
def test_quote_exec_arg(arg, expected):
    assert editor.quote_exec_arg(arg) == expected


def test_create_from_file_never_runs_it(env):
    marker = env.home / "ran"
    f = env.home / "Apps" / "Cool App-1.4.2-x86_64.AppImage"
    f.parent.mkdir()
    f.write_text(f"#!/bin/sh\ntouch {marker}\n")
    p = editor.create_from_file(f)
    assert not marker.exists()
    assert os.access(f, os.X_OK)
    df = DesktopFile.read(p)
    assert df.get("Name") == "Cool App" and df.get("Exec").startswith('"') and "%U" in df.get("Exec")
    g = env.home / "plain"
    g.write_text("x")
    g.chmod(0o644)
    with pytest.raises(EditError):
        editor.create_from_file(g, make_executable=False)
    with pytest.raises(EditError):
        editor.create_from_file(env.home / "missing")


@pytest.mark.parametrize("fn,name", [("Inkscape-1.3.AppImage", "Inkscape"), ("Cool_App-x86_64.AppImage", "Cool_App"),
                                      ("obsidian-1.5.3.AppImage", "obsidian"), ("a.appimage", "a")])
def test_guess_name(fn, name):
    assert editor.guess_name(fn) == name


def test_owner_lookups_are_cached_between_scans(env):
    write_desktop(env.sys_apps, "A")
    write_desktop(env.sys_apps, "B")
    scanner.clear_cache()
    calls = []
    from appwright import backends
    real = backends.lookup_owners
    backends.lookup_owners = lambda fs, runner=None: (calls.append(list(fs)), {f: ("deb", f.stem) for f in fs})[1]
    try:
        scanner.scan(desktops=[], locales=[], size_lookup=lambda d: {})
        scanner.scan(desktops=[], locales=[], size_lookup=lambda d: {})
        assert len(calls) == 1                                   # second scan asked nobody
        write_desktop(env.sys_apps, "C")
        scanner.scan(desktops=[], locales=[], size_lookup=lambda d: {})
        assert len(calls) == 2 and [p.name for p in calls[1]] == ["c.desktop"]   # only the new file
    finally:
        backends.lookup_owners = real
        scanner.clear_cache()


def test_flatpak_and_snap_folders_inside_xdg_data_dirs_keep_their_origin(env, monkeypatch):
    from appwright import paths
    fx = env.home / ".local/share/flatpak/exports/share"
    (fx / "applications").mkdir(parents=True)
    (fx / "applications/org.gimp.GIMP.desktop").write_text("[Desktop Entry]\nType=Application\nName=GIMP\nExec=flatpak run org.gimp.GIMP\n")
    monkeypatch.setenv("XDG_DATA_DIRS", f"{fx}:/usr/share")
    origins = dict(paths.application_roots())
    assert origins[fx / "applications"] == "flatpak-user"
    assert dict(paths.application_roots())[Path("/usr/share/applications")] == "system"
    a = by_id(scan(env), "org.gimp.GIMP.desktop")
    assert a.source == "flatpak" and a.package == "org.gimp.GIMP"
    monkeypatch.setenv("XDG_DATA_DIRS", "/var/lib/snapd/desktop:/var/lib/flatpak/exports/share")
    o = dict(paths.application_roots())
    assert o[Path("/var/lib/snapd/desktop/applications")] == "snap" and o[Path("/var/lib/flatpak/exports/share/applications")] == "flatpak-system"
