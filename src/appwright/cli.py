"""Command line: the same engine as the window, usable in scripts and over SSH.

Exit codes: 0 done, 1 error, 2 wrong usage, 3 blocked for safety."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__, backends, doctor, editor, i18n, integration, removal, scanner, trash, viewmodel
from .i18n import _
from .model import App, source_label

OK, ERROR, USAGE, BLOCKED = 0, 1, 2, 3


def _find(apps: Sequence[App], key: str) -> App:
    exact = [a for a in apps if a.id == key or a.id == key + ".desktop"]
    if exact:
        return exact[0]
    low = key.casefold()
    names = [a for a in apps if a.name.casefold() == low]
    if len(names) == 1:
        return names[0]
    part = [a for a in apps if low in a.name.casefold() or low in a.id.casefold()]
    if len(part) == 1:
        return part[0]
    if not part:
        raise LookupError(_("No program matches “%s”.") % key)
    raise LookupError(_("“%s” matches several programs: %s") % (key, ", ".join(a.id for a in part[:8])))


def _row(a: App) -> dict:
    return {"id": a.id, "name": a.name, "source": a.source, "package": a.package, "visible": a.visible,
            "hidden_by_you": a.hidden_by_user, "system_item": a.system_item, "command": a.exec,
            "customized": a.overridden}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="appwright", description=_("Manage the programs in your menu."))
    p.add_argument("--version", action="version", version=f"appwright {__version__}")
    p.add_argument("--json", action="store_true", help=_("machine-readable output"))
    sub = p.add_subparsers(dest="cmd")
    ls = sub.add_parser("list", help=_("list programs"))
    ls.add_argument("--all", action="store_true", help=_("include hidden and system entries"))
    ls.add_argument("--source", choices=["system", "flatpak", "snap", "appimage", "custom"])
    sh = sub.add_parser("show", help=_("show one program")); sh.add_argument("app")
    st = sub.add_parser("set", help=_("change a program’s menu entry")); st.add_argument("app")
    for f in ("name", "comment", "command", "icon", "categories"):
        st.add_argument(f"--{f}")
    st.add_argument("--terminal", choices=["yes", "no"])
    for n in ("hide", "unhide", "revert"):
        s = sub.add_parser(n); s.add_argument("app")
    ad = sub.add_parser("add", help=_("add a program to the menu"))
    ad.add_argument("--name"); ad.add_argument("--command"); ad.add_argument("--icon", default="")
    ad.add_argument("--file", help=_("an AppImage or program file"))
    rm = sub.add_parser("remove", help=_("remove a program (shows a preview unless --yes)"))
    rm.add_argument("app"); rm.add_argument("--yes", action="store_true")
    rm.add_argument("--remove-data", action="store_true"); rm.add_argument("--also", action="append", default=[])
    tr = sub.add_parser("trash", help=_("Appwright’s Trash"))
    tr.add_argument("action", choices=["list", "restore", "empty"]); tr.add_argument("name", nargs="?")
    se = sub.add_parser("settings"); se.add_argument("--theme", choices=["system", "light", "dark"])
    sub.add_parser("doctor", help=_("check this computer"))
    sub.add_parser("gui", help=_("open the window"))
    ig = sub.add_parser("integrate", help=_("right-click item “Manage in Appwright”"))
    ig.add_argument("action", nargs="?", choices=["on", "off", "status"], default="status")
    sl = sub.add_parser("select", help=_("open the window on one program")); sl.add_argument("app")
    return p


def _out(args, data, text: str, out) -> None:
    out.write((json.dumps(data, indent=2, ensure_ascii=False) if args.json else text) + "\n")


def run(argv: Optional[Sequence[str]] = None, out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return OK if e.code in (0, None) else USAGE
    if not args.cmd:
        return gui_main()
    try:
        return _dispatch(args, out, err)
    except LookupError as e:
        err.write(f"{e}\n"); return ERROR
    except (editor.EditError, trash.TrashError, removal.RemovalError) as e:
        err.write(f"{e}\n"); return ERROR


def gui_main() -> int:
    ok, info = doctor.gtk_status()
    if not ok:
        sys.stderr.write(_("The window needs GTK 4 and PyGObject (%s). The command line still works: "
                           "try “appwright list”.\n") % info)
        return ERROR
    from . import gui
    return gui.main()


def _dispatch(args, out, err) -> int:
    c = args.cmd
    if c == "gui":
        return gui_main()
    if c == "integrate":
        from . import settings as settings_mod
        st = settings_mod.load()
        if args.action in ("on", "off"):
            st.menu_integration = args.action == "on"
            settings_mod.save(st)
            ires = integration.sync(scanner.scan().apps, st.menu_integration)
            _out(args, {"enabled": st.menu_integration, "changed": ires.changed, "errors": ires.errors},
                 _("Right-click item: %s. %d program(s) updated, %d problem(s).")
                 % (_("on") if st.menu_integration else _("off"), ires.changed, ires.errors), out)
            return OK if not ires.errors else ERROR
        n = integration.count_installed()
        _out(args, {"enabled": st.menu_integration, "programs_with_item": n},
             _("Right-click item is %s; %d program(s) have it.") % (_("on") if st.menu_integration else _("off"), n), out)
        return OK
    if c == "select":
        if not integration.request(args.app):
            err.write(_("That isn’t a valid menu entry name.\n"))
            return ERROR
        return gui_main()
    if c == "doctor":
        rep = doctor.report()
        _out(args, [{"name": n, "ok": o, "info": i} for n, o, i in rep], doctor.format_report(), out)
        return OK
    if c == "trash":
        if args.action == "list":
            es = trash.list_entries()
            _out(args, [{"name": e.name, "size": e.size} for e in es], "\n".join(f"{e.name}\t{e.size}" for e in es) or _("Trash is empty."), out)
        elif args.action == "restore":
            if not args.name:
                err.write(_("Say which item to restore.\n")); return USAGE
            e = trash.find_entry(args.name)
            if not e:
                err.write(_("Nothing in the Trash is called “%s”.\n") % args.name); return ERROR
            trash.restore(e); out.write(_("Restored.\n"))
        else:
            out.write(_("Emptied %d item(s).\n") % trash.empty())
        return OK
    if c == "settings":
        m = viewmodel.Model(scan_fn=lambda: scanner.ScanResult())
        if args.theme:
            m.set_theme(args.theme)
        _out(args, vars(m.settings), "\n".join(f"{k}: {v}" for k, v in vars(m.settings).items()), out)
        return OK

    res = scanner.scan()
    apps = res.apps
    if c == "list":
        rows = [a for a in apps if args.all or a.visible]
        if args.source:
            from .model import FILTERS
            rows = [a for a in rows if a.source in FILTERS[{"system": "system-packages"}.get(args.source, args.source)]]
        _out(args, [_row(a) for a in rows], "\n".join(f"{a.id}\t{a.name}\t{source_label(a.source)}" for a in rows), out)
        return OK
    if c == "add":
        if args.file:
            p = editor.create_from_file(Path(args.file), args.name)
        elif args.name and args.command:
            p = editor.create_launcher(args.name, args.command, icon=args.icon)
        else:
            err.write(_("Give --file, or both --name and --command.\n")); return USAGE
        out.write(_("Added: %s\n") % p); return OK

    app = _find(apps, args.app)
    if c == "show":
        _out(args, _row(app), "\n".join(f"{k}: {v}" for k, v in _row(app).items()), out); return OK
    if c in ("hide", "unhide"):
        editor.apply_changes(app, show_in_menu=(c == "unhide")); out.write(_("Done.\n")); return OK
    if c == "revert":
        out.write((_("Back to the original.") if editor.revert(app) else _("Nothing to revert.")) + "\n"); return OK
    if c == "set":
        ch = {k: v for k, v in (("name", args.name), ("comment", args.comment), ("exec", args.command),
                                ("icon", args.icon), ("categories", args.categories)) if v is not None}
        if args.terminal:
            ch["terminal"] = args.terminal == "yes"
        if not ch:
            err.write(_("Nothing to change.\n")); return USAGE
        editor.apply_changes(app, **ch); out.write(_("Saved.\n")); return OK
    if c == "remove":
        plan = removal.plan_removal(app, apps, runner=backends.default_runner)
        if plan.block:
            err.write(plan.block.message + "\n"); return BLOCKED
        if args.also:
            plan = removal.with_extras(plan, apps, [_find(plan.optional, k).id for k in args.also], runner=backends.default_runner)
            if plan.block:
                err.write(plan.block.message + "\n"); return BLOCKED
        lines = [_("This will remove: %s") % ", ".join(a.name for a in plan.targets)]
        if plan.forced:
            lines.append(_("It will also remove: %s") % ", ".join(a.name for a in plan.forced))
        if plan.support_count:
            lines.append(_("Plus %d supporting item(s) nothing else needs.") % plan.support_count)
        if plan.optional:
            lines.append(_("Related programs you can add with --also: %s") % ", ".join(a.name for a in plan.optional))
        if plan.irreversible:
            lines.append(_("This can’t be undone from here — reinstall from your software center."))
        if not args.yes:
            _out(args, {"preview": lines}, "\n".join(lines) + "\n" + _("Run again with --yes to do it."), out); return OK
        out.write("\n".join(lines) + "\n")
        removal.execute(plan, remove_data=args.remove_data, runner=backends.default_runner)
        out.write(_("Done.\n")); return OK
    return USAGE


def main() -> None:
    i18n.init()
    sys.exit(run())


if __name__ == "__main__":
    main()
