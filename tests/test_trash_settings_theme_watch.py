import json
import os
import pytest
from appwright import paths, settings as S, theme, trash, watch
from appwright.trash import TrashError


def test_trash_roundtrip(env):
    f = env.home / "docs" / "a.txt"
    f.parent.mkdir()
    f.write_text("hello")
    e = trash.move_to_trash([f], "A Label!")
    assert not f.exists() and e and trash.list_entries()[0].name == e.name
    assert trash.find_entry(e.name) and trash.find_entry("nope") is None
    assert trash.restore(e) == [f] and f.read_text() == "hello" and trash.list_entries() == []


def test_trash_refuses_outside_home_and_home_itself(env, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    with pytest.raises(TrashError):
        trash.move_to_trash([outside], "x")
    assert outside.exists()
    with pytest.raises(TrashError):
        trash.move_to_trash([env.home], "x")


def test_trash_missing_files_ignored(env):
    assert trash.move_to_trash([env.home / "nope"], "x") is None


def test_restore_never_overwrites_and_is_atomic(env):
    a, b = env.home / "a", env.home / "b"
    a.write_text("1"); b.write_text("2")
    e = trash.move_to_trash([a, b], "x")
    b.write_text("new b")
    with pytest.raises(TrashError):
        trash.restore(e)
    assert not a.exists() and b.read_text() == "new b"  # nothing moved: all-or-nothing


def test_restore_rejects_tampered_manifest(env, tmp_path):
    a = env.home / "a"
    a.write_text("1")
    e = trash.move_to_trash([a], "x")
    m = e.path / "manifest.json"
    data = json.loads(m.read_text())
    data["items"][0]["orig"] = str(tmp_path / "evil")
    m.write_text(json.dumps(data))
    with pytest.raises(TrashError):
        trash.restore(trash.find_entry(e.name))
    data["items"][0]["orig"] = str(a)
    data["items"][0]["stored"] = "../../x"
    m.write_text(json.dumps(data))
    with pytest.raises(TrashError):
        trash.restore(trash.find_entry(e.name))


def test_restore_rejects_foreign_entry(env, tmp_path):
    other = trash.TrashEntry(tmp_path, "x", 0.0, [])
    with pytest.raises(TrashError):
        trash.restore(other)
    assert trash.empty([other]) == 0 and tmp_path.exists()


def test_corrupt_manifest_skipped_and_empty(env):
    d = paths.trash_dir() / "bad"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text("{not json")
    assert trash.list_entries() == []
    f = env.home / "z"; f.write_text("x")
    trash.move_to_trash([f], "z")
    assert trash.empty() == 1 and trash.list_entries() == []


def test_symlink_moved_not_followed(env, tmp_path):
    target = env.home / "real"; target.write_text("keep")
    link = env.home / "link"; link.symlink_to(target)
    e = trash.move_to_trash([link], "l")
    assert target.read_text() == "keep" and not link.is_symlink()
    trash.restore(e)
    assert link.is_symlink()


# --- settings
def test_settings_defaults_save_load(env):
    assert S.load() == S.Settings()
    S.save(S.Settings(theme="dark", show_hidden_in_all=True, first_run_done=True))
    s = S.load()
    assert (s.theme, s.show_hidden_in_all, s.first_run_done) == ("dark", True, True)


@pytest.mark.parametrize("content", ["", "{", "[]", '"x"', "null", '{"theme": 5}', '{"theme": "neon"}'])
def test_settings_corrupt_falls_back(env, content):
    f = paths.settings_file(); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(content)
    assert S.load().theme == "system"


# --- theme
def test_theme_resolution():
    assert theme.portal_to_dark(1) is True and theme.portal_to_dark(2) is False and theme.portal_to_dark(0) is None
    assert theme.portal_to_dark(None) is None
    assert theme.gnome_color_scheme_to_dark("prefer-dark") is True and theme.gnome_color_scheme_to_dark("prefer-light") is False and theme.gnome_color_scheme_to_dark("default") is None
    assert theme.gnome_color_scheme_to_dark(None) is None
    assert theme.kde_scheme_to_dark("[General]\nColorScheme=BreezeDark\n") is True
    assert theme.kde_scheme_to_dark("[General]\nColorScheme=BreezeLight\n") is False
    assert theme.theme_name_to_dark("Adwaita-dark") is True and theme.theme_name_to_dark("Adwaita") is None
    assert theme.theme_name_to_dark(None) is None
    assert theme.effective_dark("dark", False) is True and theme.effective_dark("light", True) is False
    assert theme.effective_dark("system", True) is True and theme.effective_dark("system", False) is False


def test_system_prefers_dark_priority():
    assert theme.system_prefers_dark(portal=1, gnome="default") is True
    assert theme.system_prefers_dark(portal=None, gnome="prefer-dark") is True
    assert theme.system_prefers_dark() in (True, False)


# --- watch
def test_watcher_detects_changes(env):
    w = watch.Watcher()
    assert w.changed() is False and w.changed() is False
    (env.user_apps / "n.desktop").write_text("[Desktop Entry]\n")
    assert w.changed() is True and w.changed() is False
    (env.user_apps / "n.desktop").write_text("[Desktop Entry]\nName=x\n")
    assert w.changed() is True
    (env.user_apps / "n.desktop").unlink()
    assert w.changed() is True
    sub = env.sys_apps / "kde"; sub.mkdir()
    w.reset()
    (sub / "k.desktop").write_text("x")
    assert w.changed() is True


def test_parse_portal_and_detect(env):
    assert theme.parse_portal_output("(<<uint32 1>>,)") == 1 and theme.parse_portal_output("") is None
    from appwright.backends import RunResult
    def run(argv, timeout=0, env=None):
        if argv[0] == "gdbus":
            return RunResult(0, "(<<uint32 2>>,)")
        return RunResult(0, "'prefer-dark'")
    assert theme.detect_system_dark(run) is False       # portal wins over gsettings
    def run2(argv, timeout=0, env=None):
        return RunResult(127, "", "") if argv[0] == "gdbus" else RunResult(0, "'prefer-dark'\n")
    assert theme.detect_system_dark(run2) is True
    kd = paths.config_home() / "kdeglobals"; kd.parent.mkdir(parents=True, exist_ok=True)
    kd.write_text("[General]\nColorScheme=BreezeDark\n")
    assert theme.detect_system_dark(lambda *a, **k: RunResult(127)) is True
    kd.unlink()
    assert theme.detect_system_dark(lambda *a, **k: RunResult(127), theme_name="Yaru-dark") is True
    assert theme.detect_system_dark(lambda *a, **k: RunResult(127)) is False
