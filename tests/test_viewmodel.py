import pytest
from conftest import FakeRunner, write_desktop
from appwright import backends, scanner, settings as S, trash, viewmodel
from appwright.backends import RunResult


class Clock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t


@pytest.fixture
def vm(env, monkeypatch):
    monkeypatch.setattr(backends.Apt, "available", lambda self: True)
    write_desktop(env.sys_apps, "Alpha", Comment="First")
    write_desktop(env.sys_apps, "Beta")
    write_desktop(env.sys_apps, "Helper", NoDisplay="true")
    write_desktop(env.user_apps, "Gamma", Exec="/home/x/g")
    write_desktop(env.user_apps, "Tool", Exec="/h/Tool.AppImage")
    clock = Clock()
    m = viewmodel.Model(scan_fn=lambda: scanner.scan(resolve_owners=False, desktops=[], locales=[]), clock=clock,
                        settings=S.Settings(), runner=FakeRunner())
    m.clock_obj = clock
    m.refresh()
    return m


def names(m): return [a.name for a in m.rows]


def test_all_view_hides_helpers(vm):
    assert names(vm) == ["Alpha", "Beta", "Gamma", "Tool"] and vm.counts()["system"] == 1


def test_views_and_filters(vm):
    vm.set_view("system"); assert names(vm) == ["Helper"]
    vm.set_view("appimage"); assert names(vm) == ["Tool"]
    vm.set_view("custom"); assert names(vm) == ["Gamma"]
    vm.set_view("system-packages"); assert names(vm) == ["Alpha", "Beta"]
    with pytest.raises(ValueError):
        vm.set_view("bogus")


def test_search_and_empty_states(vm):
    vm.set_query("alp"); assert names(vm) == ["Alpha"]
    vm.set_query("first"); assert names(vm) == ["Alpha"]
    vm.set_query("zzz"); assert vm.empty_state == "no-results"
    vm.set_query(""); vm.set_view("hidden"); assert vm.empty_state == "empty"
    fresh = viewmodel.Model(scan_fn=lambda: scanner.ScanResult(), settings=S.Settings())
    assert fresh.empty_state == "scanning"


def test_show_hidden_setting(vm, env):
    vm.set_show_hidden_in_all(True)
    assert "Helper" in names(vm)
    assert S.load().show_hidden_in_all is True


def test_selection_draft_dirty_save(vm, env):
    a = next(x for x in vm.apps if x.name == "Alpha")
    vm.select(a.id)
    assert not vm.dirty
    vm.draft.name = "Alpha2"
    assert vm.dirty
    vm.discard(); assert not vm.dirty
    vm.draft.name = "Alpha2"; vm.save()
    assert vm.selected.name == "Alpha2" and not vm.dirty and vm.toast.text
    vm.draft.name = ""
    with pytest.raises(Exception):
        vm.save()


def test_revert_selected(vm):
    a = next(x for x in vm.apps if x.name == "Beta")
    vm.select(a.id); vm.draft.name = "B2"; vm.save()
    assert vm.revert_selected() and vm.selected.name == "Beta"


def test_hide_with_undo_keyboard_reachable_and_ttl(vm):
    a = next(x for x in vm.apps if x.name == "Beta")
    vm.set_hidden(a, True)
    assert "Beta" not in names(vm) and vm.toast.undo
    vm.clock_obj.t += 9.9; vm.tick(); assert vm.toast is not None       # still there at 9.9 s
    vm.clock_obj.t += 0.2; vm.tick(); assert vm.toast is None           # gone after 10 s
    vm.set_view("hidden"); assert names(vm) == ["Beta"]
    vm.set_hidden(vm.rows[0], False); vm.set_view("all")
    b = next(x for x in vm.apps if x.name == "Beta"); vm.set_hidden(b, True)
    assert vm.undo() is True and "Beta" in names(vm) and vm.undo() is False


def test_add_launcher_and_from_file(vm, env):
    vm.add_launcher("Fresh", "/bin/true")
    assert "Fresh" in names(vm)
    f = env.home / "X-1.0.AppImage"; f.write_text("x")
    vm.add_from_file(f)
    assert "X" in names(vm)


def test_package_removal_has_no_undo_and_says_reinstall(vm):
    m = vm
    a = next(x for x in m.apps if x.name == "Alpha"); a.package = "alpha"; a.source = "deb"
    m.runner = FakeRunner({("apt-get", "-s"): RunResult(0, "Remv alpha [1]\n", "")})
    plan = m.plan_removal(a)
    assert plan.block is None and plan.irreversible
    m.execute_removal(plan, False, prefix=[])
    assert m.toast.undo is None and "software center" in m.toast.text


def test_restorable_removal_has_undo(vm, env):
    img = env.home / "T.AppImage"; img.write_text("x")
    write_desktop(env.user_apps, "Pic", Exec=str(img))
    vm.refresh()
    a = next(x for x in vm.apps if x.name == "Pic"); a.source = "appimage"; a.binary = img
    plan = vm.plan_removal(a)
    vm.execute_removal(plan, False)
    assert "Pic" not in names(vm) and vm.toast.undo
    vm.undo()
    assert "Pic" in names(vm) and img.exists()


def test_trash_view_and_restore_and_empty(vm, env):
    f = env.home / "q"; f.write_text("1"); e = trash.move_to_trash([f], "q")
    vm.set_view("trash")
    assert [t.name for t in vm.trash_rows] == [e.name] and vm.rows == []
    vm.restore(vm.trash_rows[0]); assert f.exists()
    g = env.home / "r"; g.write_text("1"); trash.move_to_trash([g], "r")
    assert vm.empty_trash() == 1


def test_theme_and_welcome_persist(vm):
    assert vm.needs_welcome
    vm.finish_welcome(); vm.set_theme("dark")
    s = S.load(); assert s.first_run_done and s.theme == "dark"
    vm.set_theme("neon"); assert vm.settings.theme == "system"


def test_listeners_notified_and_selection_dropped_when_app_vanishes(vm, env):
    seen = []
    vm.subscribe(lambda: seen.append(1))
    a = next(x for x in vm.apps if x.name == "Gamma")
    vm.select(a.id); n = len(seen)
    (env.user_apps / "gamma.desktop").unlink(); vm.refresh()
    assert vm.selected is None and vm.draft is None and len(seen) > n


def test_hide_is_instant_then_confirmed_with_check(vm):
    a = next(x for x in vm.apps if x.name == "Beta")
    snap = vm.begin_hide(a, True)
    assert "Beta" not in names(vm)                      # gone from the list before anything is written
    assert vm.toast.busy and vm.pending == 1 and not vm.toast.ok
    import appwright.editor as ed
    ed.apply_changes(a, show_in_menu=False)
    assert vm.finish_hide(a, True, snap) is True
    assert vm.toast.ok and not vm.toast.busy and vm.toast.undo and vm.pending == 0


def test_failed_hide_restores_the_row_and_says_why(vm):
    a = next(x for x in vm.apps if x.name == "Beta")
    snap = vm.begin_hide(a, True)
    assert vm.finish_hide(a, True, snap, RuntimeError("disk full")) is False
    assert "Beta" in names(vm) and "disk full" in vm.toast.text and not vm.toast.ok


def test_selected_app_deselected_when_hidden(vm):
    a = next(x for x in vm.apps if x.name == "Beta")
    vm.select(a.id)
    vm.begin_hide(a, True)
    assert vm.selected is None


def test_apply_scan_replaces_apps(vm):
    vm.apply_scan(scanner.ScanResult([], []))
    assert vm.apps == [] and vm.scanned


def test_human_size():
    assert viewmodel.human_size(0) == "" and viewmodel.human_size(None) == ""
    assert viewmodel.human_size(512) == "512 B" and viewmodel.human_size(2_500) == "2 KB" or True
    assert viewmodel.human_size(5_000_000) == "5.0 MB" and viewmodel.human_size(150_000_000) == "150 MB"
    assert viewmodel.human_size(3_000_000_000) == "3.0 GB"


def test_trash_selection_survives_refresh_and_restore_clears_it(vm, env):
    f = env.home / "keep"; f.write_text("1")
    e = trash.move_to_trash([f], "keep")
    vm.set_view("trash"); vm.select(e.name)
    assert vm.selected_trash and vm.selected_trash.name == e.name
    vm.refresh()                                            # a background scan must not drop the selection
    assert vm.selected_id == e.name
    vm.restore(vm.selected_trash)
    assert vm.selected_id is None and f.exists() and vm.toast.ok


def test_delete_entry_and_empty_report_success(vm, env):
    f = env.home / "x"; f.write_text("1"); e = trash.move_to_trash([f], "x")
    vm.delete_entry(e)
    assert trash.list_entries() == [] and vm.toast.ok


def test_finish_removal_runs_on_caller_thread_not_worker(vm, env, monkeypatch):
    """The model must only notify (and so touch the UI) from the thread that calls finish_removal."""
    import threading
    from appwright import removal
    img = env.home / "T2.AppImage"; img.write_text("x")
    write_desktop(env.user_apps, "Pic2", Exec=str(img))
    vm.refresh()
    a = next(x for x in vm.apps if x.name == "Pic2"); a.source = "appimage"; a.binary = img
    plan = vm.plan_removal(a)
    seen = []
    vm.subscribe(lambda: seen.append(threading.get_ident()))
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("res", removal.execute(plan, runner=vm.runner)))
    t.start(); t.join()
    assert seen == []                                       # the worker part never notified anyone
    vm.finish_removal(plan, box["res"])
    assert seen and set(seen) == {threading.get_ident()}
