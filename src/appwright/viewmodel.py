"""Everything the window shows and does, with no GTK in it, so it can be tested without a screen."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import adder, backends, editor, icons, integration, removal, scanner, settings as settings_mod, trash
from .i18n import _
from .model import FILTERS, App

TOAST_SECONDS = 10.0


def human_size(n: Optional[int]) -> str:
    if not n:
        return ""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") or size >= 100 else f"{size:.1f} {unit}"
        size /= 1000
    return ""
VIEWS = ("all", "hidden", "system", "trash") + tuple(FILTERS)
ADVANCED_VIEWS = ("hidden", "system") + tuple(FILTERS)


@dataclass
class Toast:
    text: str
    undo: Optional[Callable[[], None]] = None
    expires: float = 0.0
    busy: bool = False      # work in progress: the window shows a spinner
    ok: bool = False        # finished successfully: the window shows a check mark


@dataclass
class Draft:
    name: str = ""
    comment: str = ""
    exec: str = ""
    icon: str = ""
    categories: str = ""
    terminal: bool = False

    @classmethod
    def of(cls, a: App) -> "Draft":
        return cls(a.name, a.comment, a.exec, a.icon, a.categories, a.terminal)


class Model:
    def __init__(self, *, scan_fn: Callable[[], scanner.ScanResult] = scanner.scan,
                 runner: backends.Runner = backends.default_runner,
                 clock: Callable[[], float] = time.monotonic,
                 settings: Optional[settings_mod.Settings] = None) -> None:
        self._scan_fn, self.runner, self.clock = scan_fn, runner, clock
        self.settings = settings or settings_mod.load()
        self.apps: List[App] = []
        self.warnings: List[str] = []
        self.view = "all"
        self.query = ""
        self.selected_id: Optional[str] = None
        self.draft: Optional[Draft] = None
        self.toast: Optional[Toast] = None
        self.scanned = False
        self.pending_select: Optional[str] = None
        self.pending = 0        # edits being written right now; background scans wait for them
        self._listeners: List[Callable[[], None]] = []

    # ---- observation
    def subscribe(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in list(self._listeners):
            fn()

    # ---- scanning
    def refresh(self) -> None:
        res = self._scan_fn()
        self.apps, self.warnings, self.scanned = res.apps, res.warnings, True
        if self.selected_id and not self.selected and self.view != "trash":
            self.select(None)
        elif self.selected and self.draft is None:
            self.draft = Draft.of(self.selected)
        self._changed()

    @property
    def selected_trash(self) -> Optional[trash.TrashEntry]:
        if self.view != "trash" or not self.selected_id:
            return None
        return trash.find_entry(self.selected_id)

    def refresh_from_current(self) -> None:
        """Re-sync selection and listeners after apps were replaced from outside (background scan)."""
        if self.selected_id and not self.selected and self.view != "trash":
            self.select(None)
        elif self.selected and self.draft is None:
            self.draft = Draft.of(self.selected)
        self._changed()

    # ---- listing
    def _in_view(self, a: App) -> bool:
        v = self.view
        show_extra = self.settings.show_hidden_in_all
        if v == "all":
            return a.visible or (show_extra and (a.hidden_by_user or a.system_item))
        if v == "hidden":
            return a.hidden_by_user
        if v == "system":
            return a.system_item
        return v in FILTERS and a.visible and a.filter_key == v

    @property
    def rows(self) -> List[App]:
        if self.view == "trash":
            return []
        q = self.query.strip().casefold()
        out = [a for a in self.apps if self._in_view(a)]
        if q:
            out = [a for a in out if q in a.name.casefold() or q in a.comment.casefold() or q in a.package.casefold()]
        return out

    @property
    def trash_rows(self) -> List[trash.TrashEntry]:
        return trash.list_entries() if self.view == "trash" else []

    def counts(self) -> Dict[str, int]:
        c = {"all": sum(1 for a in self.apps if a.visible), "hidden": sum(1 for a in self.apps if a.hidden_by_user),
             "system": sum(1 for a in self.apps if a.system_item), "trash": len(trash.list_entries())}
        for key in FILTERS:
            c[key] = sum(1 for a in self.apps if a.visible and a.filter_key == key)
        return c

    def set_view(self, view: str) -> None:
        if view not in VIEWS:
            raise ValueError(view)
        self.view, self.selected_id, self.draft = view, None, None
        self._changed()

    def set_query(self, q: str) -> None:
        self.query = q
        self._changed()

    @property
    def empty_state(self) -> str:
        if not self.scanned:
            return "scanning"
        if self.rows or self.view == "trash":
            return ""
        return "no-results" if self.query.strip() else "empty"

    # ---- selection and editing
    @property
    def selected(self) -> Optional[App]:
        return next((a for a in self.apps if a.id == self.selected_id), None)

    def select(self, app_id: Optional[str]) -> None:
        self.selected_id = app_id
        self.draft = Draft.of(self.selected) if self.selected else None
        self._changed()

    @property
    def dirty(self) -> bool:
        a = self.selected
        return bool(a and self.draft and self.draft != Draft.of(a))

    def save(self) -> None:
        a, d = self.selected, self.draft
        if not (a and d):
            return
        orig = Draft.of(a)
        changes = {k: getattr(d, k) for k in ("name", "comment", "exec", "icon", "categories", "terminal")
                   if getattr(d, k) != getattr(orig, k)}
        if not changes:
            return
        keep = a.id
        editor.apply_changes(a, **changes)
        self.refresh()
        self.select(keep)
        self.say(_("Saved"))

    def discard(self) -> None:
        if self.selected:
            self.draft = Draft.of(self.selected)
            self._changed()

    def revert_selected(self) -> bool:
        a = self.selected
        if not a:
            return False
        ok = editor.revert(a)
        keep = a.id
        self.refresh()
        self.select(keep)
        if ok:
            self.say(_("Back to the original"))
        return ok

    # ---- hide / show
    # Hiding is split in two so the window never waits: begin_hide changes the list at once (so the
    # program disappears immediately), the file is written in the background, finish_hide confirms it
    # or puts everything back and says why.
    def begin_hide(self, app: App, hidden: bool):
        snap = (app.nodisplay, app.hidden_by_user)
        app.nodisplay = hidden
        app.hidden_by_user = hidden
        self.pending += 1
        self.toast = Toast((_("Hiding %s…") if hidden else _("Showing %s…")) % app.name, None, float("inf"), busy=True)
        if self.selected_id == app.id and not self._in_view(app):
            self.select(None)
        else:
            self._changed()
        return snap

    def finish_hide(self, app: App, hidden: bool, snap, error: Optional[BaseException] = None) -> bool:
        self.pending = max(0, self.pending - 1)
        if error is not None:
            app.nodisplay, app.hidden_by_user = snap
            self.say(_("Couldn’t change %s: %s") % (app.name, error))
            return False
        keep = app.id

        def undo() -> None:
            cur = next((x for x in self.apps if x.id == keep), None)
            if cur:
                self.set_hidden(cur, not hidden)
        text = (_("Hidden: %s") if hidden else _("Shown: %s")) % app.name
        self.say(text, undo if hidden else None, ok=True)
        return True

    def set_hidden(self, app: App, hidden: bool) -> None:
        """Blocking version (used by Undo and by tests)."""
        snap = self.begin_hide(app, hidden)
        err: Optional[BaseException] = None
        try:
            editor.apply_changes(app, show_in_menu=not hidden)
        except Exception as e:  # noqa: BLE001
            err = e
        ok = self.finish_hide(app, hidden, snap, err)
        if err is not None:
            raise err
        if ok:
            self.refresh()

    def apply_scan(self, res: scanner.ScanResult) -> None:
        self.apps, self.warnings, self.scanned = res.apps, res.warnings, True
        self.refresh_from_current()
        self._try_pending_select()

    def request_select(self, app_id: str) -> None:
        """Show this program (used by the right-click item). Waits for the first scan if it hasn't finished."""
        self.pending_select = app_id
        if self.scanned:
            self._try_pending_select()

    def _try_pending_select(self) -> None:
        want, self.pending_select = self.pending_select, None
        if not want:
            return
        a = next((x for x in self.apps if x.id == want), None)
        if a is None:
            return
        self.set_view("hidden" if a.hidden_by_user else "system" if a.system_item else "all")
        self.query = ""
        self.select(a.id)

    # ---- right-click menu item
    def set_menu_integration(self, on: bool) -> None:
        self.settings.menu_integration = on
        settings_mod.save(self.settings)
        self._changed()

    def sync_integration(self) -> integration.SyncResult:
        """File work only (safe in a worker thread); call `finish_integration` afterwards on the main thread."""
        return integration.sync(list(self.apps), self.settings.menu_integration)

    def finish_integration(self, res: integration.SyncResult, quiet: bool = False) -> None:
        if quiet and not res.changed:
            return
        on = self.settings.menu_integration
        if res.errors:
            self.say(_("Done, but %d program(s) couldn’t be updated.") % res.errors)
        else:
            self.say(_("“Manage in Appwright” added to right-click menus") if on
                     else _("“Manage in Appwright” removed from right-click menus"))

    # ---- adding
    def add_launcher(self, name: str, exec_line: str, icon: str = "", comment: str = "") -> Path:
        p = editor.create_launcher(name, exec_line, icon=icon, comment=comment)
        self.refresh()
        self.say(_("Added to the menu: %s") % name)
        return p

    def inspect_input(self, text: str) -> adder.Candidate:
        return adder.inspect(text, runner=self.runner)

    def discover_apps(self) -> List[Path]:
        return adder.discover()

    def add_candidate(self, c: adder.Candidate, name: str, comment: str, icon: str, terminal: bool) -> Path:
        p = adder.add(c, name=name, comment=comment, icon=icon, terminal=terminal)
        self.refresh()
        self.say(_("Added to the menu: %s") % (name.strip() or c.name))
        return p

    def use_icon_file(self, file: Path, slug: str) -> str:
        """Copy a picture you chose into Appwright's own folder and return the path to use as the icon."""
        try:
            return str(icons.install_icon(file, slug))
        except (ValueError, OSError):
            raise editor.EditError(_("That isn’t a PNG or SVG picture."))

    def set_selected_icon(self, file: Path) -> None:
        a = self.selected
        if a is not None and self.draft is not None:
            self.draft.icon = self.use_icon_file(file, a.name)

    def set_desktop_shortcut(self, a: App, on: bool) -> None:
        editor.set_desktop_shortcut(a, on)
        self.say(_("Shortcut added to your Desktop") if on else _("Shortcut removed from your Desktop"))

    def set_autostart(self, a: App, on: bool) -> None:
        editor.set_autostart(a, on)
        self.say(_("It will start when you log in") if on else _("It won’t start when you log in"))

    def add_from_file(self, file: Path, name: Optional[str] = None) -> Path:
        p = editor.create_from_file(file, name)
        self.refresh()
        self.say(_("Added to the menu"))
        return p

    # ---- removal
    def plan_removal(self, app: App) -> removal.RemovalPlan:
        return removal.plan_removal(app, self.apps, runner=self.runner)

    def replan(self, plan: removal.RemovalPlan, extra_ids: Sequence[str]) -> removal.RemovalPlan:
        return removal.with_extras(plan, self.apps, extra_ids, runner=self.runner)

    def execute_removal(self, plan: removal.RemovalPlan, remove_data: bool,
                        prefix: Any = removal._AUTO) -> removal.ExecResult:
        """Run and finish in one go (tests, scripts). The window runs `removal.execute` in a worker thread
        and calls `finish_removal` back on the main thread, because only the main thread may touch the UI."""
        res = removal.execute(plan, remove_data=remove_data, runner=self.runner, prefix=prefix)
        self.finish_removal(plan, res)
        return res

    def finish_removal(self, plan: removal.RemovalPlan, res: removal.ExecResult) -> None:
        names = ", ".join(a.name for a in plan.targets)
        self.refresh()
        entries = list(res.trash_entries)
        if plan.irreversible:
            self.say(_("Removed: %s. To get it back, install it again from your software center.") % names, ok=True)
        elif entries:
            def undo() -> None:
                for e in reversed(entries):
                    trash.restore(e)
                self.refresh()
            self.say(_("Removed: %s") % names, undo, ok=True)
        else:
            self.say(_("Removed: %s") % names, ok=True)

    # ---- trash
    def restore(self, entry: trash.TrashEntry) -> None:
        trash.restore(entry)
        self.selected_id = None
        self.refresh()
        self.say(_("Restored"), ok=True)

    def delete_entry(self, entry: trash.TrashEntry) -> None:
        trash.empty([entry])
        self.selected_id = None
        self.say(_("Deleted for good"), ok=True)

    def empty_trash(self) -> int:
        n = trash.empty()
        self.selected_id = None
        self.say(_("Trash emptied"), ok=True)
        return n

    # ---- settings
    def set_theme(self, theme: str) -> None:
        self.settings.theme = theme
        self.settings.validated()
        settings_mod.save(self.settings)
        self._changed()

    def set_show_hidden_in_all(self, value: bool) -> None:
        self.settings.show_hidden_in_all = value
        settings_mod.save(self.settings)
        self._changed()

    @property
    def needs_welcome(self) -> bool:
        return not self.settings.first_run_done

    def finish_welcome(self) -> None:
        self.settings.first_run_done = True
        settings_mod.save(self.settings)
        self._changed()

    # ---- toasts
    def say(self, text: str, undo: Optional[Callable[[], None]] = None, ok: bool = False) -> None:
        self.toast = Toast(text, undo, self.clock() + TOAST_SECONDS, ok=ok)
        self._changed()

    def tick(self) -> None:
        if self.toast and self.clock() >= self.toast.expires:
            self.toast = None
            self._changed()

    def undo(self) -> bool:
        t = self.toast
        if t and t.undo:
            fn, self.toast = t.undo, None
            fn()
            self._changed()
            return True
        return False
