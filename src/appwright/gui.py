"""The window. A thin GTK 4 layer over viewmodel.Model: no decisions are made here.

Only API available in GTK 4.6 is used."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import gi  # type: ignore[import-not-found]

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # type: ignore[import-not-found]  # noqa: E402

from . import APP_ID, __version__, backends, editor, i18n, integration, paths, removal, theme, trash, viewmodel, watch  # noqa: E402
from . import settings as settings_mod  # noqa: E402
from .i18n import _  # noqa: E402
from .model import FILTERS, App, source_label  # noqa: E402

CSS = """
.aw-sidebar { background: @sidebar_bg_color; }
.aw-title { font-weight: 700; font-size: 1.15em; }
.aw-dim { opacity: 0.72; }
.aw-info { padding: 10px 12px; border-radius: 8px; background: alpha(@accent_bg_color, 0.14); }
.aw-warn { padding: 10px 12px; border-radius: 8px; background: alpha(@warning_bg_color, 0.2); }
.aw-footer { padding: 8px 12px; border-top: 1px solid alpha(currentColor, 0.15); }
.aw-tile { border-radius: 8px; background: alpha(currentColor, 0.1); min-width: 36px; min-height: 36px; font-weight: 700; }
"""

SOURCE_HELP = {
    "system-packages": _("Programs installed with your distribution’s package manager (apt, dnf, pacman)."),
    "flatpak": _("Programs from Flatpak, which run in their own sandbox."),
    "snap": _("Programs from the Snap store."),
    "appimage": _("Single files you downloaded and run directly."),
    "custom": _("Menu entries made by you or by a script."),
}
FILTER_NAMES = {"system-packages": _("System packages"), "flatpak": "Flatpak", "snap": "Snap",
                "appimage": "AppImage", "custom": _("Custom launchers")}


def _label(text: str, css: Optional[str] = None, wrap: bool = False, xalign: float = 0.0) -> Gtk.Label:
    l = Gtk.Label(label=text, xalign=xalign, wrap=wrap)
    if css:
        l.add_css_class(css)
    return l


def app_icon(a: App, size: int = 32) -> Gtk.Widget:
    """The program's real icon (theme name or file path); a letter tile only when none can be found."""
    icon = (a.icon or "").strip()
    img = None
    try:
        if icon.startswith("/") and Path(icon).is_file():
            img = Gtk.Image.new_from_file(icon)
        elif icon:
            display = Gdk.Display.get_default()
            theme = Gtk.IconTheme.get_for_display(display) if display is not None else None
            name = icon
            if theme is not None and not theme.has_icon(name):
                stem = icon.rsplit(".", 1)[0] if icon.lower().endswith((".png", ".svg", ".xpm", ".svgz")) else icon
                name = stem if theme.has_icon(stem) else ""
            if name:
                img = Gtk.Image.new_from_icon_name(name)
    except Exception:  # noqa: BLE001 - a broken icon must never break the list
        img = None
    if img is None:
        tile = _label(a.name[:1].upper() or "?", "aw-tile", xalign=0.5)
        tile.set_size_request(size, size)
        return tile
    img.set_pixel_size(size)
    img.set_size_request(size + 4, size + 4)
    img.set_valign(Gtk.Align.CENTER)
    return img


def _install_css(dark: bool) -> None:
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", dark)
    css = CSS
    fallbacks = ["@define-color sidebar_bg_color alpha(currentColor, 0.04); "]
    provider = Gtk.CssProvider()
    for prefix in ("", fallbacks[0]):
        try:
            provider.load_from_data((prefix + css).encode())
            break
        except Exception:  # noqa: BLE001 - unknown color names on some themes
            continue
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def run_in_thread(work: Callable[[], object], done: Callable[[object, Optional[BaseException]], None]) -> None:
    def target() -> None:
        try:
            res, err = work(), None
        except BaseException as e:  # noqa: BLE001 - reported to the UI
            res, err = None, e
        def finish() -> bool:
            done(res, err)
            return False
        GLib.idle_add(finish)
    threading.Thread(target=target, daemon=True).start()


class Dialog(Gtk.Window):
    def __init__(self, parent: Gtk.Window, title: str, width: int = 460) -> None:
        super().__init__(title=title, transient_for=parent, modal=True, resizable=False, default_width=width)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18,
                           margin_start=18, margin_end=18)
        self.set_child(self.box)
        self.buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        key = Gtk.EventControllerKey()
        key.connect("key-pressed", lambda c, kv, kc, st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False)
        self.add_controller(key)

    def finish(self) -> "Dialog":
        self.box.append(self.buttons)
        return self

    def button(self, label: str, cb: Callable[[], None], style: Optional[str] = None, default: bool = False) -> Gtk.Button:
        b = Gtk.Button(label=label)
        if style:
            b.add_css_class(style)
        b.connect("clicked", lambda *_a: cb())
        self.buttons.append(b)
        if default:
            self.set_default_widget(b)
        return b


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, model: viewmodel.Model) -> None:
        super().__init__(application=app, title="Appwright", default_width=1020, default_height=680)
        self.model = model
        self.set_icon_name(APP_ID)
        self.watcher = watch.Watcher()
        self._build()
        model.subscribe(self.render)
        GLib.timeout_add_seconds(2, self._poll)
        GLib.timeout_add(500, self._tick)
        self._start_scan()

    # ---------------- construction
    def _build(self) -> None:
        header = Gtk.HeaderBar()
        self.search = Gtk.SearchEntry(placeholder_text=_("Search programs"), width_chars=28)
        self.search.update_property([Gtk.AccessibleProperty.LABEL], [_("Search programs")])
        self.search.connect("search-changed", lambda e: self.model.set_query(e.get_text()))
        header.set_title_widget(self.search)
        add = Gtk.Button(label=_("Add to menu"))
        add.set_tooltip_text(_("Add a program to the menu"))
        add.connect("clicked", lambda *_a: self.open_add())
        header.pack_start(add)
        try:
            drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
            drop.connect("drop", self._on_window_drop)
            self.add_controller(drop)
        except Exception:  # noqa: BLE001 - dragging files in is a convenience; never block the window for it
            pass
        menu = Gio.Menu()
        menu.append(_("Settings"), "win.settings")
        menu.append(_("About Appwright"), "win.about")
        mb = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        mb.update_property([Gtk.AccessibleProperty.LABEL], [_("Main menu")])
        header.pack_end(mb)
        self.set_titlebar(header)
        for name, fn in (("settings", self.open_settings), ("about", self.open_about), ("search", lambda *_a: self.search.grab_focus()),
                         ("add", lambda *_a: self.open_add()), ("undo", lambda *_a: self.model.undo())):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda a, p, f=fn: f())
            self.add_action(act)
        gapp = self.get_application()
        gapp.set_accels_for_action("win.search", ["<Primary>f"])
        gapp.set_accels_for_action("win.add", ["<Primary>n"])
        gapp.set_accels_for_action("win.undo", ["<Primary>z"])

        self.overlay = Gtk.Overlay()
        self.set_child(self.overlay)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.overlay.set_child(outer)
        self.columns = Gtk.Box(vexpand=True)
        outer.append(self.columns)

        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.connect("row-selected", self._on_sidebar)
        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side_box.add_css_class("aw-sidebar")
        side_box.append(self.sidebar)
        side_box.set_size_request(200, -1)
        side_box.set_hexpand(False)
        self.columns.append(side_box)

        self.center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.center.set_size_request(280, -1)
        self.info = _label("", "aw-info", wrap=True)
        self.info.set_margin_start(12); self.info.set_margin_end(12); self.info.set_margin_top(10)
        self.center.append(self.info)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.connect("row-selected", self._on_row)
        sc = Gtk.ScrolledWindow(vexpand=True, child=self.list)
        self.status = _label("", "aw-dim", wrap=True, xalign=0.5)
        self.status.set_margin_top(40)
        self.center.append(self.status)
        self.center.append(sc)
        foot = Gtk.Box(spacing=12)
        foot.add_css_class("aw-footer")
        foot.append(_label(_("Want to install new programs? Use your software center."), "aw-dim"))
        sw = Gtk.Button(label=_("Open Software"))
        sw.connect("clicked", lambda *_a: self._open_software())
        foot.append(sw)
        self.center.append(foot)

        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=14,
                              margin_start=14, margin_end=14)
        self.columns.append(self.center)
        self.detail_scroll = Gtk.ScrolledWindow(child=self.detail, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.detail_scroll.set_size_request(340, -1)
        self.columns.append(self.detail_scroll)
        self.side_box = side_box
        self.compact = False

        self.toast_box = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=56)
        self.toast_box.add_css_class("app-notification")
        self.toast_spinner = Gtk.Spinner()
        self.toast_box.append(self.toast_spinner)
        self.toast_label = Gtk.Label()
        self.toast_box.append(self.toast_label)
        self.toast_undo = Gtk.Button(label=_("Undo"))
        self.toast_undo.connect("clicked", lambda *_a: self.model.undo())
        self.toast_box.append(self.toast_undo)
        self.toast_box.set_visible(False)
        self.overlay.add_overlay(self.toast_box)
        self._layout()

    def _layout(self) -> None:
        """Wide: three columns. Narrow (< 760 px): one column at a time; picking a program shows its
        details full width with a Back button, so nothing is ever squeezed or cut off."""
        w = self.get_width()
        self.compact = 0 < w < 760
        selected = self.model.selected is not None
        self.side_box.set_visible(not (self.compact and selected))
        self.center.set_visible(not (self.compact and selected))
        self.detail_scroll.set_visible(not self.compact or selected)
        self.detail_scroll.set_hexpand(self.compact)
        self.detail_scroll.set_size_request(-1 if self.compact else 340, -1)

    # ---------------- sidebar
    def _sidebar_rows(self) -> List[tuple]:
        c = self.model.counts()
        rows = [("all", _("All apps"), c["all"]), ("trash", _("Trash"), c["trash"]), ("__adv__", _("Advanced"), None)]
        if getattr(self, "_adv_open", False):
            rows += [(k, FILTER_NAMES[k], c[k]) for k in FILTERS] + [("hidden", _("Hidden apps"), c["hidden"]),
                                                                      ("system", _("System items"), c["system"])]
        return rows

    def _focus_in(self, widget: Gtk.Widget) -> bool:
        f = self.get_focus()
        return f is not None and (f is widget or f.is_ancestor(widget))

    def _fill_sidebar(self) -> None:
        had_focus = self._focus_in(self.sidebar)
        self._side_rows: dict = {}
        self._filling = True
        while (r := self.sidebar.get_row_at_index(0)) is not None:
            self.sidebar.remove(r)
        for key, text, count in self._sidebar_rows():
            row = Gtk.ListBoxRow()
            row.key = key  # type: ignore[attr-defined]
            box = Gtk.Box(spacing=8, margin_top=6, margin_bottom=6, margin_start=10, margin_end=10)
            if key == "__adv__":
                box.append(Gtk.Image.new_from_icon_name("pan-down-symbolic" if self._adv_open else "pan-end-symbolic"))
                box.append(_label(text, "aw-dim"))
                row.update_property([Gtk.AccessibleProperty.LABEL], [text])
            else:
                lab = _label(text)
                lab.set_hexpand(True)
                box.append(lab)
                if count:
                    box.append(_label(str(count), "aw-dim"))
                if key in FILTERS or key in ("hidden", "system"):
                    box.set_margin_start(26)
            row.set_child(box)
            self.sidebar.append(row)
            self._side_rows[key] = row
            if key == self.model.view:
                self.sidebar.select_row(row)
        self._filling = False
        if had_focus:                                  # rebuilding must not throw the keyboard out of the sidebar
            target = self._side_rows.get(getattr(self, "_side_focus_key", None)) or self._side_rows.get(self.model.view)
            if target is not None:
                target.grab_focus()

    _adv_open = False
    _filling = False

    def _on_sidebar(self, box: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None or self._filling:
            return
        key = row.key  # type: ignore[attr-defined]
        if key == "__adv__":
            self._adv_open = not self._adv_open
            self._side_focus_key = "__adv__"
            self._fill_sidebar()
            return
        self._side_focus_key = key
        if key != self.model.view:
            self.model.set_view(key)

    # ---------------- list
    def _on_row(self, box: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if getattr(self, "_filling_list", False) or row is None:
            return
        self.model.select(getattr(row, "app_id", None) or getattr(row, "trash_name", None))

    def _fill_list(self) -> None:
        had_focus = self._focus_in(self.list)
        focus_row = None
        self._filling_list = True
        while (r := self.list.get_row_at_index(0)) is not None:
            self.list.remove(r)
        if self.model.view == "trash":
            for e in self.model.trash_rows:
                row = Gtk.ListBoxRow(); row.trash_name = e.name  # type: ignore[attr-defined]
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
                box.append(_label(e.label, "aw-title"))
                box.append(_label(f"{viewmodel.human_size(e.size)} · {len(e.items)} " + _("item(s)"), "aw-dim"))
                row.set_child(box)
                row.update_property([Gtk.AccessibleProperty.LABEL], [e.label])
                self.list.append(row)
                if e.name == self.model.selected_id:
                    self.list.select_row(row)
                    focus_row = row
        else:
            for a in self.model.rows:
                row = Gtk.ListBoxRow(); row.app_id = a.id  # type: ignore[attr-defined]
                box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
                box.append(app_icon(a, 36))
                col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
                col.append(_label(a.name, "aw-title"))
                sub = source_label(a.source) + (f" · {a.comment}" if a.comment else "")
                if a.broken:
                    sub = _("File missing") + " · " + sub
                col.append(_label(sub, "aw-warn" if a.broken else "aw-dim"))
                box.append(col)
                row.set_child(box)
                row.update_property([Gtk.AccessibleProperty.LABEL],
                                    [f"{a.name}, {source_label(a.source)}" + (", " + _("file missing") if a.broken else "")])
                self.list.append(row)
                if a.id == self.model.selected_id:
                    self.list.select_row(row)
                    focus_row = row
        self._filling_list = False
        if had_focus:
            focus_row = focus_row or self.list.get_row_at_index(0)
            if focus_row is not None:
                focus_row.grab_focus()

    # ---------------- detail
    def _fill_detail(self) -> None:
        while (c := self.detail.get_first_child()) is not None:
            self.detail.remove(c)
        if self.model.view == "trash":
            self._fill_trash_detail()
            return
        a = self.model.selected
        if not a:
            self.detail.append(_label(_("Pick a program to see its details."), "aw-dim", wrap=True))
            return
        d = self.model.draft
        if d is None:
            return
        if self.compact:
            back = Gtk.Button(label=_("← Back"), halign=Gtk.Align.START)
            back.update_property([Gtk.AccessibleProperty.LABEL], [_("Back to the list")])
            back.connect("clicked", lambda *_a: self.model.select(None))
            self.detail.append(back)
        head = Gtk.Box(spacing=12)
        head.append(app_icon(a, 48))
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        titles.append(_label(a.name, "aw-title"))
        head.append(titles)
        self.detail.append(head)
        self.detail.append(_label(source_label(a.source) + (f" · {a.package}" if a.package else ""), "aw-dim"))
        if a.overridden:
            self.detail.append(_label(_("You’ve changed this entry. The original is kept and can be restored."), "aw-info", wrap=True))

        def field(label: str, attr: str) -> None:
            self.detail.append(_label(label))
            e = Gtk.Entry(text=getattr(d, attr))
            e.update_property([Gtk.AccessibleProperty.LABEL], [label])
            e.connect("changed", lambda w, at=attr: self._edit(at, w.get_text()))
            self.detail.append(e)
        if a.broken:
            self.detail.append(_label(_("The program file for this entry is missing, so it can’t start. "
                                        "It may have been moved or deleted. You can remove this entry."), "aw-warn", wrap=True))
        field(_("Name"), "name"); field(_("Description"), "comment"); field(_("Icon"), "icon")
        pick = Gtk.Button(label=_("Choose icon…"), halign=Gtk.Align.START)
        pick.connect("clicked", lambda *_a: self._choose_icon(lambda f: self._icon_chosen(f)))
        self.detail.append(pick)
        if a.command_editable:
            field(_("Command"), "exec")
        else:
            exp = Gtk.Expander(label=_("Advanced"))
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            inner.append(_label(_("Changing the command can stop this program from starting. Use Revert to go back."),
                                "aw-warn", wrap=True))
            inner.append(_label(_("Command")))
            e = Gtk.Entry(text=d.exec)
            e.update_property([Gtk.AccessibleProperty.LABEL], [_("Command")])
            e.connect("changed", lambda w: self._edit("exec", w.get_text()))
            inner.append(e)
            exp.set_child(inner)
            self.detail.append(exp)
        term = Gtk.CheckButton(label=_("Run in a terminal window"), active=d.terminal)
        term.connect("toggled", lambda w: self._edit("terminal", w.get_active()))
        self.detail.append(term)
        if a.id.endswith(".desktop") and "/" not in a.id:
            for label, has, setter in ((_("Show on my Desktop"), editor.has_desktop_shortcut, self.model.set_desktop_shortcut),
                                       (_("Start when I log in"), editor.has_autostart, self.model.set_autostart)):
                cb = Gtk.CheckButton(label=label, active=has(a))
                cb.connect("toggled", lambda w, st=setter: self._guard(lambda: st(a, w.get_active())))
                self.detail.append(cb)
        row = Gtk.Box(spacing=8)
        self.save_btn = Gtk.Button(label=_("Save"))
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", lambda *_a: self._guard(self.model.save))
        row.append(self.save_btn)
        if a.overridden:
            rv = Gtk.Button(label=_("Revert"))
            rv.connect("clicked", lambda *_a: self._guard(self.model.revert_selected))
            row.append(rv)
        self.detail.append(row)
        self._update_save()
        hide = Gtk.Button(label=_("Show in menu") if a.hidden_by_user else _("Hide from menu"))
        hide.connect("clicked", lambda *_a: self._toggle_hidden(a))
        rem = Gtk.Button(label=_("Remove…"))
        rem.add_css_class("destructive-action")
        rem.connect("clicked", lambda *_a: self.open_remove(a))
        brow = Gtk.Box(spacing=8, margin_top=10)
        brow.append(hide); brow.append(rem)
        self.detail.append(brow)

    def _on_window_drop(self, _t: Gtk.DropTarget, value: Gdk.FileList, _x: float, _y: float) -> bool:
        files = value.get_files()
        if files and files[0].get_path():
            self.open_add(files[0].get_path())
            return True
        return False

    def _choose_icon(self, got: Callable[[Path], None]) -> None:
        fc = Gtk.FileChooserNative.new(_("Choose an icon"), self, Gtk.FileChooserAction.OPEN, None, None)
        flt = Gtk.FileFilter()
        flt.set_name(_("Pictures (PNG, SVG)"))
        flt.add_mime_type("image/png")
        flt.add_mime_type("image/svg+xml")
        fc.add_filter(flt)

        def resp(dlg: Gtk.FileChooserNative, r: int) -> None:
            if r == Gtk.ResponseType.ACCEPT:
                f = dlg.get_file()
                if f and f.get_path():
                    got(Path(f.get_path()))
        fc.connect("response", resp)
        self._icon_fc = fc
        fc.show()

    def _icon_chosen(self, f: Path) -> None:
        try:
            self.model.set_selected_icon(f)
        except Exception as e:  # noqa: BLE001
            self.show_message(_("Couldn’t use that picture"), str(e))
            return
        self._fill_detail()

    def _edit(self, attr: str, value: object) -> None:
        if self.model.draft is not None:
            setattr(self.model.draft, attr, value)
        self._update_save()

    def _fill_trash_detail(self) -> None:
        m = self.model
        e = m.selected_trash
        self.detail.append(_label(_("Restore puts files back where they were. Programs removed through your system, "
                                    "Flatpak or Snap aren’t kept here — reinstall those from your software center."),
                                  "aw-info", wrap=True))
        if e is None:
            n = len(m.trash_rows)
            self.detail.append(_label(_("Pick an item to restore it.") if n else _("The Trash is empty."), "aw-dim", wrap=True))
            if n:
                b = Gtk.Button(label=_("Empty Trash…"))
                b.add_css_class("destructive-action")
                b.connect("clicked", lambda *_a: self._confirm(_("Empty the Trash?"), _("These items will be deleted for good."),
                                                                _("Empty Trash"), m.empty_trash))
                self.detail.append(b)
            return
        self.detail.append(_label(e.label, "aw-title"))
        self.detail.append(_label(viewmodel.human_size(e.size), "aw-dim"))
        for it in e.items[:6]:
            self.detail.append(_label("• " + str(it.orig), wrap=True))
        row = Gtk.Box(spacing=8, margin_top=8)
        rb = Gtk.Button(label=_("Restore"))
        rb.add_css_class("suggested-action")
        rb.connect("clicked", lambda *_a: self._guard(lambda: m.restore(e)))
        db = Gtk.Button(label=_("Delete for good…"))
        db.add_css_class("destructive-action")
        db.connect("clicked", lambda *_a: self._confirm(_("Delete this for good?"), _("It can’t be restored afterwards."),
                                                        _("Delete"), lambda: m.delete_entry(e)))
        row.append(rb); row.append(db)
        self.detail.append(row)

    def _confirm(self, title: str, body: str, action: str, fn: Callable[[], object]) -> None:
        d = Dialog(self, title)
        d.box.append(_label(title, "aw-title"))
        d.box.append(_label(body, wrap=True))
        d.button(_("Cancel"), d.close, default=True)

        def go() -> None:
            d.close()
            self._guard(fn)
        d.button(action, go, "destructive-action")
        d.finish().present()

    def _toggle_hidden(self, a: App) -> None:
        """Instant on screen, written in the background, confirmed with a check mark when it's saved."""
        hide = not a.hidden_by_user
        snap = self.model.begin_hide(a, hide)

        def work() -> None:
            editor.apply_changes(a, show_in_menu=not hide)

        def done(_res: object, err: Optional[BaseException]) -> None:
            if not self.model.finish_hide(a, hide, snap, err) and err is not None:
                self.show_message(_("Couldn’t do that"), str(err))
            self._start_scan(silent=True)
        run_in_thread(work, done)

    def _update_save(self) -> None:
        if getattr(self, "save_btn", None):
            self.save_btn.set_sensitive(self.model.dirty)

    def _guard(self, fn: Callable[[], object]) -> None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            self.show_message(_("Couldn’t do that"), str(e))

    # ---------------- rendering
    def _signature(self) -> tuple:
        m = self.model
        sel = m.selected
        return (m.view, m.query, m.selected_id, self.compact, m.settings.show_hidden_in_all, m.scanned,
                tuple((a.id, a.name, a.hidden_by_user, a.nodisplay, a.icon, a.broken) for a in m.rows),
                (sel.name, sel.comment, sel.exec, sel.icon, sel.overridden, sel.hidden_by_user) if sel else None,
                tuple(sorted(m.counts().items())),
                tuple(e.name for e in m.trash_rows))

    def render(self) -> None:
        """Rebuild the lists only when something they show has changed; toasts update on their own."""
        self._layout()
        sig = self._signature()
        if sig != getattr(self, "_sig", None):
            self._sig = sig
            self._fill_sidebar()
            self._fill_list()
            self._fill_detail()
            m = self.model
            text = SOURCE_HELP.get(m.view, "")
            self.info.set_visible(bool(text))
            self.info.set_text(text)
            st = {"scanning": _("Looking for your programs…"), "empty": _("Nothing here yet."),
                  "no-results": _("No programs match your search.")}.get(m.empty_state, "")
            self.status.set_visible(bool(st))
            self.status.set_text(st)
        t = self.model.toast
        self.toast_box.set_visible(bool(t))
        if t:
            self.toast_label.set_text(("✓ " if t.ok else "") + t.text)
            self.toast_undo.set_visible(t.undo is not None)
            self.toast_spinner.set_visible(t.busy)
            self.toast_spinner.set_spinning(t.busy)

    def _tick(self) -> bool:
        if (0 < self.get_width() < 760) != self.compact:
            self.render()
        self.model.tick()
        self._check_select_request()
        return True

    def _check_select_request(self) -> None:
        """The right-click item asks a running Appwright to show one program (see integration.request)."""
        want = integration.take_request()
        if want:
            self.model.request_select(want)
            self.present()

    def _poll(self) -> bool:
        if self.model.scanned and self.model.pending == 0 and self.watcher.changed():
            self._start_scan(silent=True)
        return True

    def _start_scan(self, silent: bool = False) -> None:
        def done(res, err):
            self.watcher.reset()
            if err is None and res is not None and self.model.pending == 0:
                self.model.apply_scan(res)       # skipped while an edit is being written; a new scan follows it
            if not self.model.scanned and err is not None:
                self.model.scanned = True
                self.model._changed()
            if self.model.needs_welcome:
                self.open_welcome()
            if not getattr(self, "_synced", False) and self.model.scanned:
                self._synced = True
                if self.model.settings.menu_integration:
                    self._set_integration(True, quiet=True)
        run_in_thread(self.model._scan_fn, done)

    def _open_software(self) -> None:
        for cand in ("gnome-software", "plasma-discover", "discover", "pamac-manager", "io.elementary.appcenter",
                     "gnome-software.desktop"):
            try:
                if GLib.find_program_in_path(cand):
                    Gio.Subprocess.new([cand], Gio.SubprocessFlags.NONE)
                    return
            except GLib.Error:
                continue
        self.show_message(_("Open Software"), _("Couldn’t find a software center. Open it from your applications menu."))

    # ---------------- dialogs
    def show_message(self, title: str, body: str) -> None:
        d = Dialog(self, title)
        d.box.append(_label(title, "aw-title"))
        d.box.append(_label(body, wrap=True))
        d.button(_("OK"), d.close, "suggested-action", True)
        d.finish().present()

    def open_welcome(self) -> None:
        d = Dialog(self, _("Welcome to Appwright"))
        d.box.append(_label(_("Welcome to Appwright"), "aw-title"))
        d.box.append(_label(_("Here you can rename, hide, change or remove the programs in your menu. "
                              "Nothing is changed until you press a button, and your personal changes can always be undone."),
                            wrap=True))
        def start() -> None:
            self.model.finish_welcome()
            d.close()
        d.button(_("Get started"), start, "suggested-action", True)
        d.finish().present()

    def open_about(self) -> None:
        self.show_message("Appwright " + __version__, _("Manage the programs in your menu. Free software (GPL-3.0-or-later)."))

    def open_settings(self) -> None:
        d = Dialog(self, _("Settings"))
        d.box.append(_label(_("Settings"), "aw-title"))
        d.box.append(_label(_("Appearance")))
        group = None
        for key, text in (("system", _("Follow system")), ("light", _("Light")), ("dark", _("Dark"))):
            rb = Gtk.CheckButton(label=text)
            if group is None:
                group = rb
            else:
                rb.set_group(group)
            rb.set_active(self.model.settings.theme == key)
            rb.connect("toggled", lambda w, k=key: self._pick_theme(k) if w.get_active() else None)
            d.box.append(rb)
        sw = Gtk.CheckButton(label=_("Show hidden apps and system items in All apps"),
                             active=self.model.settings.show_hidden_in_all)
        sw.connect("toggled", lambda w: self.model.set_show_hidden_in_all(w.get_active()))
        d.box.append(sw)
        mi = Gtk.CheckButton(label=_("Add “Manage in Appwright” to the right-click menu of programs"),
                             active=self.model.settings.menu_integration)
        mi.connect("toggled", lambda w: self._set_integration(w.get_active()))
        d.box.append(mi)
        d.box.append(_label(_("Works in GNOME’s app grid and dock. For programs from your system it keeps a small personal "
                              "copy of their menu entry, refreshed each time Appwright starts. Turning this off removes it again."),
                            "aw-dim", wrap=True))
        d.button(_("Close"), d.close, "suggested-action", True)
        d.finish().present()

    def _set_integration(self, on: bool, quiet: bool = False) -> None:
        if not quiet:
            self.model.set_menu_integration(on)
        if not quiet:
            self.model.say(_("Updating right-click menus…"))

        def done(res, err):
            if err is not None or res is None:
                self.show_message(_("Couldn’t update right-click menus"), str(err))
                return
            self.model.finish_integration(res, quiet=quiet)
            if res.changed:
                self._start_scan()
                st = self.model.settings
                if self.model.settings.menu_integration and (not quiet or not st.logout_hint_shown):
                    st.logout_hint_shown = True
                    settings_mod.save(st)
                    self._offer_logout()
        run_in_thread(self.model.sync_integration, done)

    def _offer_logout(self) -> None:
        d = Dialog(self, _("Log out to finish"))
        d.box.append(_label(_("Log out to finish"), "aw-title"))
        d.box.append(_label(_("Your desktop reads its menus when you log in, so “Manage in Appwright” may only appear in the "
                              "right-click menu after you log out and back in. Save your work first. You can also do this later."),
                            wrap=True))
        cmd = integration.logout_command()

        def go() -> None:
            d.close()
            try:
                Gio.Subprocess.new(cmd, Gio.SubprocessFlags.NONE)
            except GLib.Error:
                self.show_message(_("Couldn’t open the log-out screen"), _("Please log out from your desktop’s menu."))
        d.button(_("Later"), d.close)
        if cmd:
            d.button(_("Log out now"), go, "suggested-action", True)
        d.finish().present()

    def _pick_theme(self, key: str) -> None:
        self.model.set_theme(key)
        apply_theme(self.model)

    def open_add(self, prefill: str = "") -> None:
        d = Dialog(self, _("Add a program to the menu"), 540)
        d.box.append(_label(_("Add a program to the menu"), "aw-title"))
        d.box.append(_label(_("Drop a file here, choose one, or type a command or web address. "
                              "It works for AppImages, scripts, .jar files, program folders and .desktop files."),
                            "aw-dim", wrap=True))
        src = Gtk.Entry(placeholder_text=_("File, folder, command or web address"), hexpand=True)
        src.update_property([Gtk.AccessibleProperty.LABEL], [_("File, folder, command or web address")])
        srow = Gtk.Box(spacing=8)
        srow.append(src)
        d.box.append(srow)
        st: Dict[str, Any] = {"cand": None, "text": "", "icon": "", "busy": False}
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
        head = Gtk.Box(spacing=12)
        icon_holder = Gtk.Box()
        head.append(icon_holder)
        pick = Gtk.Button(label=_("Choose icon…"), valign=Gtk.Align.CENTER)
        head.append(pick)
        icon_note = _label("", "aw-dim", wrap=True)
        icon_note.set_hexpand(True)
        head.append(icon_note)
        form.append(head)
        name = Gtk.Entry(placeholder_text=_("Name"))
        name.update_property([Gtk.AccessibleProperty.LABEL], [_("Name")])
        comment = Gtk.Entry(placeholder_text=_("Description (optional)"))
        comment.update_property([Gtk.AccessibleProperty.LABEL], [_("Description")])
        term = Gtk.CheckButton(label=_("Run in a terminal window"))
        notes = _label("", "aw-info", wrap=True)
        for w in (name, comment, term, notes):
            form.append(w)
        d.box.append(form)
        status = _label("", "aw-dim", wrap=True)
        d.box.append(status)
        sug_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        d.box.append(sug_box)

        def show_icon() -> None:
            while (c := icon_holder.get_first_child()) is not None:
                icon_holder.remove(c)
            fake = App(id="", name=name.get_text() or "?", path=Path("/"), origin="user", icon=st["icon"])
            icon_holder.append(app_icon(fake, 48))
            c = st["cand"]
            if st["icon"]:
                icon_note.set_text({"inside": _("Icon found inside the file."), "nearby": _("Icon found next to the file."),
                                    "system": _("Icon found on this computer.")}.get(c.icon_source if c else "", _("Your chosen icon.")))
            else:
                icon_note.set_text(_("No icon found. Choose one, or leave it as it is."))

        def got_icon(f: Path) -> None:
            try:
                st["icon"] = self.model.use_icon_file(f, name.get_text() or "app")
                if st["cand"]:
                    st["cand"].icon_source = "chosen"
                show_icon()
            except Exception as e:  # noqa: BLE001
                status.set_text(str(e))
        pick.connect("clicked", lambda *_a: self._choose_icon(got_icon))

        main_btn = d.button(_("Continue"), lambda: act(), "suggested-action", True)

        def reset(*_a: object) -> None:
            if st["cand"] is not None and src.get_text().strip() != st["text"]:
                st["cand"] = None
                form.set_visible(False)
                main_btn.set_label(_("Continue"))
        src.connect("changed", reset)

        def inspected(c: Any, err: Optional[BaseException]) -> None:
            st["busy"] = False
            main_btn.set_sensitive(True)
            if err is not None or c is None:
                status.set_text(str(err))
                return
            status.set_text("")
            st["cand"], st["text"], st["icon"] = c, src.get_text().strip(), c.icon
            name.set_text(c.name)
            comment.set_text(c.comment)
            term.set_active(c.terminal)
            notes.set_text("\n".join(c.notes))
            notes.set_visible(bool(c.notes))
            show_icon()
            form.set_visible(True)
            sug_box.set_visible(False)
            main_btn.set_label(_("Add"))
            name.grab_focus()

        def start(text: str) -> None:
            text = text.strip()
            if not text or st["busy"]:
                return
            st["busy"] = True
            main_btn.set_sensitive(False)
            status.set_text(_("Looking at it…"))
            run_in_thread(lambda: self.model.inspect_input(text), inspected)

        def act() -> None:
            c = st["cand"]
            if c is None:
                start(src.get_text())
                return
            try:
                self.model.add_candidate(c, name.get_text(), comment.get_text(), st["icon"], term.get_active())
                d.close()
            except Exception as e:  # noqa: BLE001
                status.set_text(str(e))
        src.connect("activate", lambda *_a: act())

        def set_path(path: str) -> None:
            src.set_text(path)
            start(path)

        def choose(folder: bool) -> None:
            act_kind = Gtk.FileChooserAction.SELECT_FOLDER if folder else Gtk.FileChooserAction.OPEN
            fc = Gtk.FileChooserNative.new(_("Choose a folder") if folder else _("Choose a program"), self, act_kind, None, None)

            def resp(dlg: Gtk.FileChooserNative, r: int) -> None:
                if r == Gtk.ResponseType.ACCEPT:
                    f = dlg.get_file()
                    if f and f.get_path():
                        set_path(f.get_path())
            fc.connect("response", resp)
            self._fc = fc
            fc.show()
        for label, folder in ((_("Choose file…"), False), (_("Choose folder…"), True)):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda *_a, fo=folder: choose(fo))
            srow.append(b)

        def on_drop(_t: Gtk.DropTarget, value: Gdk.FileList, _x: float, _y: float) -> bool:
            files = value.get_files()
            if files and files[0].get_path():
                set_path(files[0].get_path())
                return True
            return False
        dt = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        dt.connect("drop", on_drop)
        d.add_controller(dt)

        found = self.model.discover_apps()
        if found:
            sug_box.append(_label(_("Found on this computer — not in your menu yet:"), "aw-dim"))
            for f in found[:5]:
                r = Gtk.Box(spacing=8)
                fl = _label(f.name)
                fl.set_hexpand(True)
                r.append(fl)
                ab = Gtk.Button(label=_("Add…"))
                ab.update_property([Gtk.AccessibleProperty.LABEL], [_("Add %s") % f.name])
                ab.connect("clicked", lambda *_a, p=str(f): set_path(p))
                r.append(ab)
                sug_box.append(r)
        d.button(_("Cancel"), d.close)
        d.finish().present()
        if prefill:
            set_path(prefill)
        else:
            src.grab_focus()

    def open_remove(self, a: App) -> None:
        d = Dialog(self, _("Remove %s") % a.name, 480)
        d.box.append(_label(_("Checking what removing it would affect…"), wrap=True))
        d.finish().present()
        dismissed = []
        def on_close(*_a: object) -> bool:
            dismissed.append(1)
            return False
        d.connect("close-request", on_close)

        def work():
            return self.model.plan_removal(a)

        def done(plan, err):
            if dismissed:
                return                                   # you closed the "checking" window: do nothing
            d.close()
            if err or plan is None:
                self.show_message(_("Couldn’t check"), str(err))
            elif plan.block:
                self.show_message(_("It can’t be removed here"), plan.block.message)
            else:
                self._confirm_remove(a, plan)
        run_in_thread(work, done)

    def _confirm_remove(self, a: App, plan: removal.RemovalPlan) -> None:
        d = Dialog(self, _("Remove %s") % a.name, 500)
        d.box.append(_label(_("Remove %s?") % a.name, "aw-title"))
        if plan.forced:
            d.box.append(_label(_("These need it, so they’ll be removed too:")))
            for f in plan.forced:
                d.box.append(_label("• " + f.name))
        if plan.support_count:
            d.box.append(_label(_("%d supporting item(s) that nothing else needs will go too.") % plan.support_count, "aw-dim", wrap=True))
        checks: List[Gtk.CheckButton] = []
        if plan.optional:
            d.box.append(_label(_("Also remove these related programs? (optional)")))
            for o in plan.optional:
                cb = Gtk.CheckButton(label=o.name); cb.app_id = o.id  # type: ignore[attr-defined]
                checks.append(cb); d.box.append(cb)
        keep = Gtk.CheckButton(label=_("Keep my settings and data"), active=True)
        wipe = Gtk.CheckButton(label=_("Also remove its settings and data (moved to Trash first)"))
        wipe.set_group(keep)
        d.box.append(keep); d.box.append(wipe)
        if plan.leftovers:
            shown = plan.leftovers[:4]
            lines = [f"{l.path.name}  {viewmodel.human_size(l.size)}".rstrip() for l in shown]
            more = len(plan.leftovers) - len(shown)
            if more > 0:
                lines.append(_("and %d more") % more)
            d.box.append(_label(_("Settings and data found: ") + ", ".join(lines), "aw-dim", wrap=True))
        if plan.irreversible:
            d.box.append(_label(_("This can’t be undone from here — reinstall from your software center."), "aw-warn", wrap=True))
        if plan.needs_root:
            d.box.append(_label(_("You’ll be asked for your password because this changes the whole computer."), "aw-dim", wrap=True))

        def go() -> None:
            extras = [c.app_id for c in checks if c.get_active()]  # type: ignore[attr-defined]
            p = self.model.replan(plan, extras) if extras else plan
            if p.block:
                d.close(); self.show_message(_("It can’t be removed here"), p.block.message); return
            d.close()
            self._run_removal(p, wipe.get_active())
        d.button(_("Cancel"), d.close, default=True)
        d.button(_("Remove"), go, "destructive-action")
        d.finish().present()

    def _run_removal(self, plan: removal.RemovalPlan, wipe: bool) -> None:
        prog = Dialog(self, _("Removing…"))
        prog.box.append(_label(_("Removing… please wait."), wrap=True))
        bar = Gtk.ProgressBar(); prog.box.append(bar)
        pulse = GLib.timeout_add(150, lambda: (bar.pulse(), True)[1])
        prog.finish().present()

        def done(res, err):
            GLib.source_remove(pulse)
            prog.close()
            if err is not None:
                msg = getattr(err, "message", None) or str(err)
                self.show_message(_("It wasn’t removed"), msg)
            elif isinstance(res, removal.ExecResult):
                self.model.finish_removal(plan, res)    # main thread
                self._start_scan(silent=True)
        def work() -> removal.ExecResult:                 # worker thread: no UI, no model changes here
            return removal.execute(plan, remove_data=wipe, runner=self.model.runner)
        run_in_thread(work, done)


def apply_theme(model: viewmodel.Model) -> None:
    name = None
    st = Gtk.Settings.get_default()
    if st is not None:
        name = st.get_property("gtk-theme-name")
    sysdark = theme.detect_system_dark(theme_name=name) if model.settings.theme == "system" else False
    _install_css(theme.effective_dark(model.settings.theme, sysdark))


class Application(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)
        self.model: Optional[viewmodel.Model] = None

    def do_activate(self) -> None:  # noqa: D401
        win = self.props.active_window
        if not win:
            try:
                self.model = viewmodel.Model()
                apply_theme(self.model)
                win = MainWindow(self, self.model)
            except Exception:  # noqa: BLE001 - say what went wrong instead of hanging with no window
                import traceback
                text = traceback.format_exc()
                sys.stderr.write(text)
                try:
                    log = paths.cache_home() / "appwright"
                    log.mkdir(parents=True, exist_ok=True)
                    (log / "last-error.log").write_text(text, encoding="utf-8")
                except OSError:
                    pass
                self.quit()
                return
        win.present()


def main() -> int:
    i18n.init()
    return Application().run(None)
