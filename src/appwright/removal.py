"""Plan and carry out removing a program.

The plan is built first and shown to the person: what goes with it, what stays, what can't be undone.
Only *programs* are ever listed. Libraries and other supporting packages are counted, never named,
and anything protected blocks the whole removal before a single command runs."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from . import backends, paths, trash
from .backends import Command, PrivilegeUnavailable, Runner
from .i18n import _
from .model import NATIVE_SOURCES, App
from .protected import Block, evaluate, normalize

GENERIC_DIRS = {
    "bin", "share", "config", "cache", "icons", "applications", "autostart", "mime", "fonts", "themes", "systemd",
    "gnupg", "ssh", "dconf", "pulse", "local", "state", "backgrounds", "kde", "gtk-3.0", "gtk-4.0", "pki", "trash",
    "python", "node", "python3", "java", "mozilla", "applications", "desktop", "documents", "downloads", "pictures",
    "music", "videos", "templates", "public", "snap", "flatpak", "pipewire", "wireplumber", "gvfs", "tracker3",
}

_AUTO: Any = object()  # sentinel: work out the privilege prefix ourselves (None means "unavailable")


@dataclass
class Leftover:
    path: Path
    size: int


@dataclass
class RemovalPlan:
    targets: List[App]
    forced: List[App] = field(default_factory=list)       # programs that go with it (they need it)
    optional: List[App] = field(default_factory=list)     # related programs you may also remove
    support_count: int = 0                                # libraries etc., counted not listed
    block: Optional[Block] = None
    commands: List[Command] = field(default_factory=list)
    commands_purge: List[Command] = field(default_factory=list)
    files_to_trash: List[Path] = field(default_factory=list)
    leftovers: List[Leftover] = field(default_factory=list)
    irreversible: bool = False
    needs_root: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def program_count(self) -> int:
        return len(self.targets) + len(self.forced)

    @property
    def freed_bytes(self) -> int:
        return sum(a.size_bytes or 0 for a in self.targets + self.forced)


@dataclass
class ExecResult:
    log: List[str] = field(default_factory=list)
    trash_entries: List[trash.TrashEntry] = field(default_factory=list)

    @property
    def restorable(self) -> bool:
        return bool(self.trash_entries)


class RemovalError(Exception):
    def __init__(self, kind: str, message: str, details: str = "") -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.details = details


# ---------------------------------------------------------------- leftovers
def _size(p: Path, limit: int = 20000) -> int:
    try:
        if p.is_symlink() or p.is_file():
            return p.lstat().st_size
        total = n = 0
        for root, _dirs, files in os.walk(p):
            for f in files:
                n += 1
                if n > limit:
                    return total
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
        return total
    except OSError:
        return 0


def _names(apps: Sequence[App]) -> Set[str]:
    cands: Set[str] = set()
    for app in apps:
        cands |= {app.id.removesuffix(".desktop"), app.package, app.name, app.name.replace(" ", "-"),
                  app.name.replace(" ", "")}
        if app.binary:
            cands.add(app.binary.name.removesuffix(".AppImage").removesuffix(".appimage"))
    out = set()
    for c in cands:
        c = c.strip().lower()
        if len(c) >= 3 and c not in GENERIC_DIRS and "/" not in c and not c.startswith("."):
            out.add(c)
    return out


def find_leftovers(apps: Sequence[App]) -> List[Leftover]:
    """Settings, data and cache folders that clearly belong to these programs (exact-name matches only)."""
    names = _names(apps)
    found: Dict[Path, Leftover] = {}
    for base in (paths.config_home(), paths.data_home(), paths.cache_home(), paths.state_home()):
        try:
            children = list(base.iterdir()) if base.is_dir() else []
        except OSError:
            continue
        for child in children:
            low = child.name.lower()
            if low in names and low not in GENERIC_DIRS:
                found[child] = Leftover(child, _size(child))
    h = paths.home()
    for n in names:
        cand = h / f".{n}"
        if cand.exists():
            found[cand] = Leftover(cand, _size(cand))
    for a in apps:
        if a.source == "flatpak" and a.package:
            d = h / ".var/app" / a.package
            if d.exists():
                found[d] = Leftover(d, _size(d))
        if a.source == "snap" and a.package:
            d = h / "snap" / a.package
            if d.exists():
                found[d] = Leftover(d, _size(d))
    safe = {p: l for p, l in found.items() if paths.is_within(p.parent, h)}
    return sorted(safe.values(), key=lambda l: str(l.path))


# ---------------------------------------------------------------- planning
def _blocked(targets: List[App], kind: str, message: str, packages: Optional[List[str]] = None) -> RemovalPlan:
    return RemovalPlan(targets, block=Block(kind, message, packages or []))


def plan_removal(target: App, apps: Sequence[App], *, extra: Sequence[App] = (),
                 runner: Runner = backends.default_runner) -> RemovalPlan:
    targets = [target] + [e for e in extra if e.id != target.id]
    src = target.source
    if any(t.source != src for t in targets):
        return _blocked(targets, "failed", _("Those programs come from different places and can’t be removed together."))
    plan = RemovalPlan(targets)
    plan.irreversible = src in NATIVE_SOURCES or src in ("flatpak", "snap")

    if src in NATIVE_SOURCES:
        b = backends.get(src)
        if b is None or not b.available():
            return _blocked(targets, "failed", _("Appwright can’t find the package manager it needs for this program."))
        pkgs = sorted({t.package for t in targets if t.package})
        if len(pkgs) < len({t.id for t in targets}) and not pkgs:
            return _blocked(targets, "failed", _("Couldn’t tell which package this program belongs to."))
        try:
            sim = b.simulate(pkgs, runner)
            cmds = b.remove_commands(pkgs, False)
            cmds_purge = b.remove_commands(pkgs, True)
        except ValueError:
            return _blocked(targets, "failed", _("This program has a name Appwright won’t pass to a system command."))
        if not sim.ok:
            msg = {"locked": _("Another program is installing or updating software right now, for example "
                               "Software Updater. Wait until it finishes, then try again. Nothing was changed."),
                   "protected": _("It’s part of your desktop. Removing it would also remove other parts your "
                                  "computer needs to start and connect to the network."),
                   "needed": _("Other programs on this computer need it, so it can’t be removed on its own.")
                   }.get(sim.kind, _("Appwright couldn’t check what removing it would affect, so it won’t do it."))
            return RemovalPlan(targets, block=Block(sim.kind or "failed", msg, []))
        removed = [normalize(r) for r in sim.removed]
        removed_set = set(removed)
        blk = evaluate(removed, b.flags(removed, runner))
        if blk:
            plan.block = blk
            return plan
        target_pkgs = {normalize(p) for p in pkgs}
        forced = [a for a in apps if a.visible and a.source == src and a.id not in {t.id for t in targets}
                  and normalize(a.package) in removed_set and normalize(a.package) not in target_pkgs]
        forced_pkgs = {normalize(a.package) for a in forced}
        plan.forced = forced
        plan.support_count = max(0, len(removed_set) - len(target_pkgs) - len(forced_pkgs))
        plan.optional = [a for a in apps if a.visible and a.suite and a.suite == target.suite and a.source == src
                         and a.id not in {x.id for x in targets + forced} and normalize(a.package) not in removed_set
                         and normalize(a.package) not in target_pkgs]
        plan.commands, plan.commands_purge = cmds, cmds_purge
    elif src == "flatpak":
        b = backends.get("flatpak")
        if b is None or not b.available():
            return _blocked(targets, "failed", _("Flatpak isn’t installed, so this program can’t be removed."))
        try:
            plan.commands = b.remove_commands([t.package for t in targets], False, target.flatpak_scope)
        except ValueError:
            return _blocked(targets, "failed", _("This program has a name Appwright won’t pass to a system command."))
        plan.commands_purge = plan.commands
    elif src == "snap":
        b = backends.get("snap")
        if b is None or not b.available():
            return _blocked(targets, "failed", _("Snap isn’t installed, so this program can’t be removed."))
        try:
            plan.commands = b.remove_commands([t.package for t in targets], False)
            plan.commands_purge = b.remove_commands([t.package for t in targets], True)
        except ValueError:
            return _blocked(targets, "failed", _("This program has a name Appwright won’t pass to a system command."))
    elif src in ("appimage", "manual"):
        for t in targets:
            if src == "appimage" and t.binary and t.binary.exists():
                if paths.is_within(t.binary.parent, paths.home()):
                    plan.files_to_trash.append(t.binary)
                else:
                    plan.notes.append(_("The program file is outside your home folder, so only its menu entry is removed."))
            if src == "manual" and t.binary:
                plan.notes.append(_("Only the menu entry is removed. The program itself wasn’t installed by Appwright "
                                    "and stays where it is."))
            plan.files_to_trash.append(t.path)
    else:
        return _blocked(targets, "failed", _("Appwright couldn’t tell where this program came from, so it can’t remove it. "
                                             "You can still hide it from the menu."))

    if src not in ("appimage", "manual"):
        for t in plan.targets + plan.forced:
            if t.override_path and t.override_path not in plan.files_to_trash:
                plan.files_to_trash.append(t.override_path)
    plan.leftovers = find_leftovers(plan.targets + plan.forced + plan.optional[:0])
    plan.needs_root = any(c.needs_root for c in plan.commands)
    return plan


def with_extras(plan: RemovalPlan, apps: Sequence[App], extra_ids: Sequence[str],
                runner: Runner = backends.default_runner) -> RemovalPlan:
    """Re-plan after the person ticks optional related programs."""
    extra = [a for a in plan.optional if a.id in set(extra_ids)]
    return plan_removal(plan.targets[0], apps, extra=extra, runner=runner)


# ---------------------------------------------------------------- execution
def execute(plan: RemovalPlan, *, remove_data: bool = False, runner: Runner = backends.default_runner,
            prefix: Any = _AUTO) -> ExecResult:
    if plan.block:
        raise RemovalError(plan.block.kind, plan.block.message)
    result = ExecResult()
    cmds = plan.commands_purge if remove_data else plan.commands
    if cmds:
        if prefix is _AUTO:
            prefix = backends.privilege_prefix()
        for cmd in cmds:
            try:
                argv, env = backends.build_invocation(cmd, prefix)
            except PrivilegeUnavailable as e:
                raise RemovalError("auth", str(e))
            res = runner(argv, timeout=1800, env=env)
            if res.rc != 0:
                kind, msg = backends.classify_failure(res, via_pkexec=bool(cmd.needs_root and prefix))
                raise RemovalError(kind, msg, (res.err + "\n" + res.out).strip())
            result.log.append(cmd.description or " ".join(cmd.argv))
    label = plan.targets[0].id.removesuffix(".desktop")
    try:
        if plan.files_to_trash:
            e1 = trash.move_to_trash(plan.files_to_trash, label)
            if e1:
                result.trash_entries.append(e1)
                result.log.append(_("Moved the menu entry and files to Appwright’s Trash"))
        if remove_data and plan.leftovers:
            e2 = trash.move_to_trash([l.path for l in plan.leftovers], label + "-data")
            if e2:
                result.trash_entries.append(e2)
                result.log.append(_("Moved settings and data to Appwright’s Trash"))
    except trash.TrashError as err:
        raise RemovalError("failed", str(err))
    return result
