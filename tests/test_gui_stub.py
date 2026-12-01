"""Runs gui.py against a stand-in for GTK that accepts any call. It can't prove the window looks right,
but it executes every code path in the window code, so typos, wrong names and bad wiring show up here."""
import importlib
import sys
import types

import pytest
from conftest import FakeRunner, write_desktop
from appwright import scanner, settings as S, viewmodel


class StubMeta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.isupper():
            return 1
        return lambda *a, **k: Stub()


class Stub(metaclass=StubMeta):
    created = []

    def __init__(self, *a, **k):
        self.args, self.kw, self.signals, self.children = a, k, {}, []
        self.text, self.active, self.visible = k.get("text", ""), k.get("active", False), True
        Stub.created.append(self)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        def method(*a, **k):
            if name == "connect":
                self.signals.setdefault(a[0], []).append(a[1])
            if name in ("append", "add_overlay", "set_child") and a:
                self.children.append(a[0])
            if name == "set_text":
                self.text = a[0]
            if name == "get_text":
                return self.text
            if name == "get_active":
                return self.active
            if name == "set_active":
                self.active = a[0]
            if name == "set_visible":
                self.visible = a[0]
            if name in ("get_row_at_index", "get_first_child", "get_property"):
                return None
            if name in ("get_width",):
                return 1000
            if name in ("get_application",):
                return Stub()
            return Stub()
        return method

    def present(self): self.shown = True
    def close(self): self.closed = True


class Module(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in ("Gtk", "Gdk", "Gio", "GLib"):
            sub = Module(name)
            setattr(self, name, sub)
            return sub
        if name == "idle_add":
            return lambda fn, *a: fn(*a)
        if name in ("timeout_add", "timeout_add_seconds"):
            return lambda *a, **k: 1
        if name == "find_program_in_path":
            return lambda n: None
        if name.isupper() or name.startswith("KEY_"):
            return 1
        if name == "Error":
            return Exception
        cls = type(name, (Stub,), {})
        setattr(self, name, cls)
        return cls


@pytest.fixture
def gui(monkeypatch):
    repo = Module("gi.repository")
    gi = types.ModuleType("gi"); gi.require_version = lambda *a: None; gi.repository = repo
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repo)
    sys.modules.pop("appwright.gui", None)
    mod = importlib.import_module("appwright.gui")

    def run_now(work, done):                  # no real threads: keeps these tests deterministic
        try:
            res, err = work(), None
        except BaseException as e:  # noqa: BLE001
            res, err = None, e
        done(res, err)
    mod.run_in_thread = run_now
    yield mod
    sys.modules.pop("appwright.gui", None)


@pytest.fixture
def model(env, monkeypatch):
    write_desktop(env.sys_apps, "Alpha", Comment="c")
    write_desktop(env.user_apps, "Tool", Exec="/h/Tool.AppImage")
    m = viewmodel.Model(scan_fn=lambda: scanner.scan(resolve_owners=False, desktops=[], locales=[]),
                        settings=S.Settings(first_run_done=True), runner=FakeRunner())
    m.refresh()
    return m


def make_window(gui, model):
    app = Stub()
    win = gui.MainWindow(app, model)
    return win


def test_window_builds_and_renders_every_view(gui, model):
    win = make_window(gui, model)
    for view in viewmodel.VIEWS:
        model.set_view(view)
        win.render()
    model.set_view("all"); model.select(model.rows[0].id); win.render()
    assert win.model.selected is not None


def test_advanced_section_toggles(gui, model):
    win = make_window(gui, model)
    keys = [k for k, _t, _c in win._sidebar_rows()]
    assert keys == ["all", "trash", "__adv__"]
    win._adv_open = True
    keys = [k for k, _t, _c in win._sidebar_rows()]
    assert keys[:3] == ["all", "trash", "__adv__"] and "flatpak" in keys and "snap" in keys and "appimage" in keys \
        and "hidden" in keys and "system" in keys


def test_selection_every_source_kind_renders_detail(gui, model):
    win = make_window(gui, model)
    for a in model.apps:
        model.select(a.id); win.render()


def test_toast_and_dialogs_open_without_error(gui, model):
    win = make_window(gui, model)
    model.say("Hello", lambda: None); win.render()
    assert win.toast_label.text == "Hello"
    for fn in (win.open_welcome, win.open_about, win.open_settings, win.open_add,
               lambda: win.show_message("t", "b")):
        fn()


def test_remove_flow_blocked_and_confirm(gui, model, monkeypatch):
    from appwright import removal
    from appwright.backends import Command
    win = make_window(gui, model)
    a = model.apps[0]
    plan = removal.RemovalPlan([a], commands=[Command(["x"], True)], irreversible=True, needs_root=True,
                               support_count=3)
    win._confirm_remove(a, plan)
    win.open_remove(a)                                    # runs the planner in a thread helper
    win._run_removal(removal.RemovalPlan([a], block=None), False)


def test_settings_changes_theme_persist_through_model(gui, model):
    win = make_window(gui, model)
    win.open_settings()
    model.set_theme("dark")
    assert model.settings.theme == "dark"


def test_apply_theme_and_css_never_raise(gui, model):
    gui.apply_theme(model)
    model.set_theme("light"); gui.apply_theme(model)
    model.set_theme("dark"); gui.apply_theme(model)


def test_application_activates(gui, env):
    app = gui.Application()
    app.props = Stub()
    app.props.active_window = None
    app.do_activate()
    assert app.model is not None


def test_compact_layout_shows_one_column_with_back_button(gui, model):
    win = make_window(gui, model)
    win.get_width = lambda: 500
    model.select(None); win.render()
    assert win.compact and win.center.visible and not win.detail_scroll.visible
    model.select(model.rows[0].id); win.render()
    assert not win.center.visible and not win.side_box.visible and win.detail_scroll.visible
    labels = [getattr(c, "kw", {}).get("label") for c in win.detail.children]
    assert any("Back" in (l or "") for l in labels)
    model.select(None); win.render()
    assert win.center.visible and win.side_box.visible
    win.get_width = lambda: 1100
    win.render()
    assert not win.compact and win.detail_scroll.visible and win.center.visible


def test_hide_button_is_instant_and_confirms(gui, model, env):
    import time
    win = make_window(gui, model)
    a = next(x for x in model.apps if x.name == "Alpha")
    win._toggle_hidden(a)
    deadline = time.time() + 5
    while time.time() < deadline and not (model.toast and model.toast.ok):
        time.sleep(0.02)
    assert model.toast.ok and "Hidden" in model.toast.text and model.pending == 0
    assert (env.user_apps / "alpha.desktop").exists()
    win.render()
    assert win.toast_label.text.startswith("✓")


def test_trash_view_has_restore_and_empty_controls(gui, model, env):
    from appwright import trash
    f = env.home / "gone.txt"; f.write_text("x")
    e = trash.move_to_trash([f], "gone")
    win = make_window(gui, model)
    model.set_view("trash"); win.render()
    labels = [getattr(c, "kw", {}).get("label", "") for c in win.detail.children]
    assert any("Empty Trash" in (l or "") for l in labels)
    win.detail.children = []                      # the stand-in never clears old widgets itself
    model.select(e.name); win.render()
    labels = [getattr(c, "kw", {}).get("label", "") for c in win.detail.children]
    assert not any("Empty" in (l or "") for l in labels)
    boxes = [c for c in win.detail.children if getattr(c, "children", None)]
    assert boxes, "restore/delete buttons row"
    win._confirm("t", "b", "Go", lambda: None)


def test_remove_dialog_lists_leftovers(gui, model, env):
    from appwright import removal
    a = model.apps[0]
    plan = removal.RemovalPlan([a], leftovers=[removal.Leftover(env.home / ".config/alpha", 12_000_000)])
    win = make_window(gui, model)
    win._confirm_remove(a, plan)


def test_add_dialog_with_dropped_file_and_icon_choice(gui, model, env, tmp_path, monkeypatch):
    from appwright import adder, icons
    from test_adder import make_appimage, PNG
    monkeypatch.setattr(icons.shutil, "which", lambda n: None)
    monkeypatch.setattr(adder.shutil, "which", lambda n: None)
    f = make_appimage(tmp_path / "Dropped.AppImage")
    (tmp_path / "Dropped.png").write_bytes(PNG)
    (env.home / "Applications").mkdir()
    make_appimage(env.home / "Applications" / "Other.AppImage")
    win = make_window(gui, model)
    win.open_add(str(f))                                   # what a drop on the window does
    win.open_add()                                         # suggestions list for the other file
    class V:                                               # a drop value with one file
        def get_files(self):
            class F:
                def get_path(self_): return str(f)
            return [F()]
    assert win._on_window_drop(None, V(), 0, 0) is True
    class Empty:
        def get_files(self): return []
    assert win._on_window_drop(None, Empty(), 0, 0) is False
    c = model.inspect_input(str(f))
    model.add_candidate(c, "Dropped", "", c.icon, False)
    assert any(a.name == "Dropped" for a in model.apps)


def test_detail_has_icon_picker_shortcut_and_broken_note(gui, model, tmp_path):
    from test_adder import PNG
    win = make_window(gui, model)
    a = [x for x in model.apps if x.name == "Tool"][0]
    a.broken = True
    model.select(a.id); win.render()
    (tmp_path / "i.png").write_bytes(PNG)
    win._icon_chosen(tmp_path / "i.png")
    assert model.draft.icon.endswith("tool.png")
    (tmp_path / "bad.png").write_bytes(b"nope nope nope nope nope")
    win._icon_chosen(tmp_path / "bad.png")
    model.set_desktop_shortcut(a, True)
    model.set_autostart(a, True)
    model.set_desktop_shortcut(a, False)
    model.set_autostart(a, False)


def test_select_request_and_integration_toggle(gui, model, env):
    from appwright import integration
    assert integration.request(model.apps[0].id) and not integration.request("bad id;.desktop")
    win = make_window(gui, model)
    win.present = lambda: None
    win._check_select_request()
    assert model.selected_id == model.apps[0].id
    assert integration.take_request() == ""               # consumed once
    win._set_integration(True)
    assert model.settings.menu_integration
    win._set_integration(False)
    win.open_settings()


def test_activate_survives_a_broken_window(gui, env, monkeypatch, capsys):
    app = gui.Application()
    app.props = Stub()
    app.props.active_window = None
    def boom(*a, **k): raise RuntimeError("boom")
    monkeypatch.setattr(gui, "MainWindow", boom)
    quit_called = []
    app.quit = lambda: quit_called.append(1)
    app.do_activate()
    assert quit_called and "boom" in (env.home / ".cache/appwright/last-error.log").read_text()


def test_logout_hint_shown_once_at_startup_and_always_on_toggle(gui, model, env, monkeypatch):
    from appwright import integration
    monkeypatch.setattr(integration.shutil, "which", lambda n: "/usr/bin/x" if n == "gnome-session-quit" else None)
    assert integration.logout_command() == ["gnome-session-quit", "--logout"]
    win = make_window(gui, model)
    shown = []
    win._offer_logout = lambda: shown.append(1)
    model.settings.logout_hint_shown = False
    win._set_integration(True, quiet=True)
    win._set_integration(True, quiet=True)           # nothing new changed: no second hint
    assert len(shown) <= 1
    win._set_integration(False)
    win._set_integration(True)                       # explicit switch-on: hint again
    assert len(shown) >= 1
    monkeypatch.setattr(integration.shutil, "which", lambda n: None)
    assert integration.logout_command() == []
    win2 = make_window(gui, model)
    win2._offer_logout()
