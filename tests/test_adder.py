import os
import struct
from pathlib import Path

import pytest

from appwright import adder, backends, editor, icons, paths
from appwright.model import App

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def make_appimage(path: Path, shnum=2) -> Path:
    """A tiny file that looks like a type-2 AppImage: ELF64 header, section table at 64, 'hsqs' after it."""
    hdr = bytearray(64)
    hdr[:4] = b"\x7fELF"; hdr[4] = 2; hdr[5] = 1
    hdr[8:10] = b"AI"
    struct.pack_into("<Q", hdr, 0x28, 64)
    struct.pack_into("<HH", hdr, 0x3A, 64, shnum)
    path.write_bytes(bytes(hdr) + b"\0" * (64 * shnum) + b"hsqs" + b"\0" * 100)
    return path


def test_appimage_offset(tmp_path):
    f = make_appimage(tmp_path / "A.AppImage")
    assert icons.appimage_offset(f) == 64 + 64 * 2
    (tmp_path / "x").write_bytes(b"not elf")
    assert icons.appimage_offset(tmp_path / "x") is None


def test_image_kind_checks_content(tmp_path):
    (tmp_path / "a.png").write_bytes(PNG)
    (tmp_path / "b.png").write_bytes(b"MZ" + b"\0" * 100)
    (tmp_path / "c.svg").write_text("<?xml version='1.0'?><svg xmlns='x'></svg>")
    assert icons.image_kind(tmp_path / "a.png") == "png"
    assert icons.image_kind(tmp_path / "b.png") is None
    assert icons.image_kind(tmp_path / "c.svg") == "svg"
    (tmp_path / "l.png").symlink_to(tmp_path / "a.png")
    assert icons.image_kind(tmp_path / "l.png") is None


def test_install_icon_copies_and_rejects(env, tmp_path):
    (tmp_path / "a.png").write_bytes(PNG)
    dest = icons.install_icon(tmp_path / "a.png", "My Tool!")
    assert dest.name == "my-tool.png" and dest.read_bytes() == PNG
    (tmp_path / "bad.png").write_bytes(b"hello world, not an image")
    with pytest.raises(ValueError):
        icons.install_icon(tmp_path / "bad.png", "x")


def test_parse_listing_regular_files_only():
    text = ("drwxr-xr-x user/user 0 2024-01-01 10:00 squashfs-root\n"
            "-rw-r--r-- user/user 1234 2024-01-01 10:00 squashfs-root/tool.desktop\n"
            "lrwxrwxrwx user/user 8 2024-01-01 10:00 squashfs-root/.DirIcon -> tool.png\n"
            "-rw-r--r-- user/user 5000 2024-01-01 10:00 squashfs-root/tool.png\n"
            "-rw-r--r-- user/user 9 2024-01-01 10:00 squashfs-root/usr/bin/x\n")
    assert icons.parse_listing(text) == [("tool.desktop", 1234), ("tool.png", 5000)]


def test_read_appimage_with_fake_unsquashfs(env, tmp_path, monkeypatch):
    f = make_appimage(tmp_path / "Tool.AppImage")
    monkeypatch.setattr(icons.shutil, "which", lambda n: "/usr/bin/unsquashfs" if n == "unsquashfs" else None)
    listing = ("-rw-r--r-- u/u 100 2024-01-01 10:00 squashfs-root/tool.desktop\n"
               "-rw-r--r-- u/u 70 2024-01-01 10:00 squashfs-root/tool.png\n")

    def runner(argv, timeout=120, env=None):
        if "-ll" in argv:
            return backends.RunResult(0, listing, "")
        dest = Path(argv[argv.index("-d") + 1])
        dest.mkdir(parents=True)
        (dest / "tool.desktop").write_text("[Desktop Entry]\nName=Cool Tool\nComment=Does things\nIcon=tool\nCategories=Utility;\n")
        (dest / "tool.png").write_bytes(PNG)
        return backends.RunResult(0, "", "")
    info = icons.read_appimage(f, runner)
    assert info and info.name == "Cool Tool" and info.comment == "Does things" and info.icon
    assert info.categories == "Utility;"
    info.cleanup()
    assert not info.workdir.exists()


def test_read_appimage_without_unsquashfs(env, tmp_path, monkeypatch):
    monkeypatch.setattr(icons.shutil, "which", lambda n: None)
    assert icons.read_appimage(make_appimage(tmp_path / "A.AppImage")) is None


def test_inspect_appimage_nearby_icon(env, tmp_path, monkeypatch):
    monkeypatch.setattr(icons.shutil, "which", lambda n: None)
    monkeypatch.setattr(adder.shutil, "which", lambda n: None)
    f = make_appimage(tmp_path / "Cool-Tool-1.2.AppImage")
    (tmp_path / "Cool-Tool-1.2.png").write_bytes(PNG)
    c = adder.inspect(f)
    assert c.kind == "appimage" and c.icon_source == "nearby" and Path(c.icon).exists()
    assert c.needs_chmod and "%U" in c.exec
    p = adder.add(c)
    assert os.access(f, os.X_OK)                               # made runnable, never run
    assert p.read_text().count("Icon=") == 1


def test_inspect_appimage_no_icon_then_user_choice(env, tmp_path, monkeypatch):
    monkeypatch.setattr(icons.shutil, "which", lambda n: None)
    monkeypatch.setattr(adder.shutil, "which", lambda n: None)
    f = make_appimage(tmp_path / "Zed.AppImage")
    c = adder.inspect(f)
    assert c.icon_source == "none" and c.icon == ""
    assert any("squashfs-tools" in n for n in c.notes)
    (tmp_path / "mine.png").write_bytes(PNG)
    p = adder.add(c, icon=str(icons.install_icon(tmp_path / "mine.png", "zed")))
    assert "Icon=" in p.read_text()


def test_add_twice_is_refused(env, tmp_path, monkeypatch):
    monkeypatch.setattr(icons.shutil, "which", lambda n: None)
    f = make_appimage(tmp_path / "Dup.AppImage")
    adder.add(adder.inspect(f))
    with pytest.raises(adder.AddError):
        adder.add(adder.inspect(f))
    assert adder.discover(extra_dirs=[tmp_path]) == []


def test_discover_lists_unadded(env, tmp_path):
    d = env.home / "Applications"; d.mkdir()
    a = make_appimage(d / "One.AppImage"); make_appimage(d / "Two.AppImage")
    (d / "notes.txt").write_text("x")
    assert {p.name for p in adder.discover()} == {"One.AppImage", "Two.AppImage"}
    adder.add(adder.inspect(a))
    assert {p.name for p in adder.discover()} == {"Two.AppImage"}


def test_script_jar_web_command_folder(env, tmp_path, monkeypatch):
    s = tmp_path / "backup.sh"; s.write_text("#!/bin/sh\necho hi\n")
    c = adder.inspect(s)
    assert c.kind == "script" and c.terminal and c.exec.startswith("sh ")
    j = tmp_path / "tool.jar"; j.write_bytes(b"PK\x03\x04")
    assert adder.inspect(j).exec.startswith("java -jar ")
    w = adder.inspect("https://example.com/app")
    assert w.kind == "web" and w.exec.startswith("xdg-open ") and w.name == "Example"
    with pytest.raises(adder.AddError):
        adder.inspect("https://example.com/a b")
    assert adder.inspect("sh -c 'echo hi'").kind == "command"
    with pytest.raises(adder.AddError):
        adder.inspect("definitely-not-a-program-xyz")
    d = tmp_path / "myprog-1.0"; d.mkdir()
    e = d / "myprog"; e.write_bytes(b"\x7fELF" + b"\0" * 60); e.chmod(0o755)
    cf = adder.inspect(d)
    assert cf.kind == "folder" and "myprog" in cf.exec
    with pytest.raises(adder.AddError):
        adder.inspect(tmp_path / "missing")
    (tmp_path / "plain.txt").write_text("hi")
    with pytest.raises(adder.AddError):
        adder.inspect(tmp_path / "plain.txt")


def test_add_desktop_file_as_is(env, tmp_path):
    f = tmp_path / "x.desktop"
    f.write_text("[Desktop Entry]\nType=Application\nName=Xtool\nName[ar]=اكس\nExec=xtool\nIcon=xtool\n")
    c = adder.inspect(f)
    p = adder.add(c)
    t = p.read_text()
    assert "Name=Xtool" in t and "Name[ar]" not in t and "Exec=xtool" in t
    with pytest.raises(adder.AddError):
        (tmp_path / "bad.desktop").write_text("[Desktop Entry]\nName=x\n")
        adder.inspect(tmp_path / "bad.desktop")


def test_system_icon_lookup(env):
    d = env.home / ".local/share/icons/hicolor/256x256/apps"; d.mkdir(parents=True)
    (d / "my-tool.png").write_bytes(PNG)
    assert icons.find_system_icon(["My Tool"]) == "my-tool"
    assert icons.find_system_icon(["../etc/passwd"]) is None


def test_desktop_shortcut_and_autostart(env, tmp_path):
    p = editor.create_launcher("Hello", "hello")
    app = App(id=p.name, name="Hello", path=p, origin="user", source="manual")
    calls = []
    editor.set_desktop_shortcut(app, True, runner=lambda argv, **k: calls.append(argv))
    sc = editor.desktop_shortcut_path(app)
    assert sc.exists() and os.access(sc, os.X_OK) and editor.has_desktop_shortcut(app)
    editor.set_desktop_shortcut(app, False)
    assert not sc.exists()
    editor.set_autostart(app, True)
    assert editor.has_autostart(app) and "X-GNOME-Autostart-enabled=true" in editor.autostart_path(app).read_text()
    editor.set_autostart(app, False)
    assert not editor.has_autostart(app)
    (env.home / ".config").mkdir(exist_ok=True)
    (env.home / ".config/user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/سطح-المكتب"\n')
    assert editor.desktop_dir().name == "سطح-المكتب"
    bad = App(id="../x.desktop", name="x", path=p, origin="user", source="manual")
    with pytest.raises(editor.EditError):
        editor.desktop_shortcut_path(bad)


def test_broken_flag(env):
    from appwright import scanner
    editor.create_launcher("Gone", '"/nonexistent/dir/Gone.AppImage" %U')
    res = scanner.scan()
    g = [a for a in res.apps if a.name == "Gone"][0]
    assert g.broken


def test_listing_skips_option_like_names():
    text = "-rw-r--r-- u/u 5 2024-01-01 10:00 squashfs-root/-evil.png\n-rw-r--r-- u/u 5 2024-01-01 10:00 squashfs-root/ok.png\n"
    assert icons.parse_listing(text) == [("ok.png", 5)]


# ---------------------------------------------------------------- right-click item
def _scan():
    from appwright import scanner
    return scanner.scan(resolve_owners=False, desktops=[], locales=[])


def test_integration_adds_and_removes_item(env):
    from appwright import integration
    from conftest import write_desktop
    sysf = write_desktop(env.sys_apps, "Alpha", Comment="c")
    own = editor.create_launcher("Mine", "/bin/true")
    apps = _scan().apps
    r = integration.sync(apps, True)
    assert r.changed == 2 and r.errors == 0
    copy = env.user_apps / sysf.name
    t = copy.read_text()
    assert "Actions=AppwrightManage;" in t and "[Desktop Action AppwrightManage]" in t
    assert f"select {sysf.name}" in t and "Exec=" in t.split("[Desktop Action")[1] and "X-Appwright-Action-Only=true" in t
    assert "appwright select" in own.read_text() and "Action-Only" not in own.read_text()
    again = _scan().apps
    a = [x for x in again if x.name == "Alpha"][0]
    assert not a.overridden and a.base_path is not None          # not shown as "changed by you"
    assert integration.sync(again, True).changed == 0             # nothing to do the second time
    assert sysf.read_text().count("Actions") == 0                 # system file untouched
    integration.sync(again, False)
    assert not copy.exists() and "appwright select" not in own.read_text() and "Actions" not in own.read_text()


def test_integration_keeps_real_edits_and_refreshes(env):
    from appwright import integration
    from conftest import write_desktop
    sysf = write_desktop(env.sys_apps, "Beta", Comment="old")
    integration.sync(_scan().apps, True)
    sysf.write_text(sysf.read_text().replace("old", "new"))        # a package update changes the original
    integration.sync(_scan().apps, True)
    assert "Comment=new" in (env.user_apps / sysf.name).read_text()
    a = [x for x in _scan().apps if x.name == "Beta"][0]
    editor.apply_changes(a, name="Renamed")                       # a real edit: marker goes away
    t = (env.user_apps / sysf.name).read_text()
    assert "Action-Only" not in t and "AppwrightManage" in t
    integration.sync(_scan().apps, False)
    t = (env.user_apps / sysf.name).read_text()
    assert "Name=Renamed" in t and "AppwrightManage" not in t     # your edit survives turning it off


def test_integration_skips_unsafe_ids_and_keeps_other_actions(env):
    from appwright import integration
    from appwright.desktopfile import DesktopFile
    df = DesktopFile("[Desktop Entry]\nName=X\nExec=x\nActions=New;\n\n[Desktop Action New]\nName=New\nExec=x --new\n")
    integration.add_action(df, "x.desktop")
    assert df.get_list("Actions") == ["New", "AppwrightManage"]
    integration.strip_action(df)
    assert df.get_list("Actions") == ["New"] and "[Desktop Action New]" in df.dumps() and "AppwrightManage" not in df.dumps()
    bad = App(id="we ird;x.desktop", name="x", path=env.home, origin="user")
    assert not integration.eligible(bad)


def test_select_request_and_command_line(env):
    from appwright import viewmodel, scanner, settings as S
    from conftest import write_desktop, FakeRunner
    write_desktop(env.sys_apps, "Gamma")
    m = viewmodel.Model(scan_fn=lambda: scanner.scan(resolve_owners=False, desktops=[], locales=[]),
                        settings=S.Settings(first_run_done=True), runner=FakeRunner())
    m.request_select("gamma.desktop")                 # asked before the first scan
    m.apply_scan(m._scan_fn())
    assert m.selected_id == "gamma.desktop"
    m.set_menu_integration(True)
    assert S.load().menu_integration is True
    res = m.sync_integration()
    m.finish_integration(res)
    assert "right-click" in m.toast.text


def test_integrate_cli_and_default_on(env):
    import io
    from appwright import cli, settings as S
    from conftest import write_desktop
    assert S.Settings().menu_integration is True
    write_desktop(env.sys_apps, "Delta")
    out = io.StringIO()
    assert cli.run(["integrate", "status"], out=out) == 0 and "0 program" in out.getvalue()
    out = io.StringIO()
    assert cli.run(["--json", "integrate", "on"], out=out) == 0 and '"changed": 1' in out.getvalue()
    out = io.StringIO()
    cli.run(["integrate", "status"], out=out)
    assert "1 program" in out.getvalue()
    cli.run(["integrate", "off"], out=io.StringIO())
    assert not (env.user_apps / "delta.desktop").exists()
