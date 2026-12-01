"""Talking to package managers.

Every external command is an argument list (never a shell string), names are validated before they
reach a command line, and the parsers are pure functions so they can be tested against saved output.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .i18n import _
from .protected import PkgFlags


@dataclass
class RunResult:
    rc: int
    out: str = ""
    err: str = ""


Runner = Callable[..., RunResult]


def default_runner(argv: Sequence[str], timeout: float = 120, env: Optional[Dict[str, str]] = None) -> RunResult:
    if isinstance(argv, (str, bytes)) or not argv or not all(isinstance(a, str) for a in argv):
        raise TypeError("argv must be a non-empty list of strings")
    full_env = None
    if env:
        full_env = dict(os.environ)
        full_env.update(env)
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, errors="replace", timeout=timeout,
                           env=full_env)
    except FileNotFoundError:
        return RunResult(127, "", f"{argv[0]}: command not found")
    except subprocess.TimeoutExpired:
        return RunResult(124, "", "timed out")
    except OSError as e:
        return RunResult(126, "", str(e))
    return RunResult(p.returncode, p.stdout, p.stderr)


# ---------------------------------------------------------------- validation
_DEB_RE = re.compile(r"^[a-z0-9][a-z0-9+.\-]*(:[a-z0-9\-]+)?$")
_RPM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+\-]*$")
_FLATPAK_RE = re.compile(r"^[A-Za-z0-9_\-]+(\.[A-Za-z0-9_\-]+){1,}$")
_SNAP_RE = re.compile(r"^[a-z0-9][a-z0-9\-]*$")
_NAME_RE = {"deb": _DEB_RE, "rpm": _RPM_RE, "pacman": _RPM_RE, "flatpak": _FLATPAK_RE, "snap": _SNAP_RE}


def valid_name(source: str, name: str) -> bool:
    rx = _NAME_RE.get(source)
    return bool(rx and len(name) <= 200 and rx.match(name))


# ---------------------------------------------------------------- data types
@dataclass
class Command:
    argv: List[str]
    needs_root: bool = False
    env: Dict[str, str] = field(default_factory=dict)
    description: str = ""


@dataclass
class Simulation:
    ok: bool
    removed: List[str] = field(default_factory=list)
    error: str = ""
    kind: str = ""        # protected | locked | needed | failed


class PrivilegeUnavailable(RuntimeError):
    pass


def privilege_prefix() -> Optional[List[str]]:
    """[] when already root, ['pkexec'] when available, None when we can't elevate."""
    if os.geteuid() == 0:
        return []
    exe = shutil.which("pkexec")
    return [exe] if exe else None


def build_invocation(cmd: Command, prefix: Optional[List[str]]) -> Tuple[List[str], Optional[Dict[str, str]]]:
    if not cmd.needs_root:
        return list(cmd.argv), (cmd.env or None)
    if prefix is None:
        raise PrivilegeUnavailable(_("This needs administrator rights, but no way to ask for your password "
                                     "was found (pkexec). Install polkit, or run Appwright with sudo."))
    argv = list(prefix)
    if cmd.env:
        argv += ["env"] + [f"{k}={v}" for k, v in sorted(cmd.env.items())]
    return argv + cmd.argv, None


# ---------------------------------------------------------------- failure classification
_LOCK_RE = re.compile(
    r"could not get lock|unable to acquire the dpkg frontend lock|dpkg status database is locked|"
    r"waiting for cache lock|unable to lock database|waiting for process with pid|"
    r"another app is currently holding the yum lock|could not lock|is another process using it", re.I)
_RUNNING_RE = re.compile(r"has running apps|is running|still running", re.I)
_NEEDED_RE = re.compile(r"breaks dependency|required by|is required|needed by|unmet dependencies|could not satisfy dependencies", re.I)


def classify_failure(res: RunResult, via_pkexec: bool = False) -> Tuple[str, str]:
    text = f"{res.err}\n{res.out}"
    if via_pkexec and res.rc == 126:
        return "cancelled", _("The password prompt was closed, so nothing was changed.")
    if via_pkexec and res.rc == 127 and "not found" not in text.lower():
        return "auth", _("The password wasn’t accepted, so nothing was changed.")
    if _LOCK_RE.search(text):
        return "locked", _("Another program is installing or updating software right now, for example "
                           "Software Updater. Wait until it finishes, then try again. Nothing was changed.")
    if _RUNNING_RE.search(text):
        return "running", _("The program is still running. Close it, then try again.")
    if _NEEDED_RE.search(text):
        return "needed", _("Other programs on this computer need it, so it can’t be removed on its own.")
    if res.rc == 124:
        return "failed", _("It took too long and was stopped. Nothing was changed.")
    return "failed", _("The removal didn’t finish.")


# ---------------------------------------------------------------- backends
class Backend:
    key = ""

    def available(self) -> bool:
        return False

    def owners(self, files: Sequence[Path], runner: Runner) -> Dict[Path, str]:
        return {}

    def flags(self, pkgs: Sequence[str], runner: Runner) -> Dict[str, PkgFlags]:
        return {}

    def sizes(self, pkgs: Sequence[str], runner: Runner) -> Dict[str, int]:
        return {}

    def simulate(self, pkgs: Sequence[str], runner: Runner, purge: bool = False) -> Simulation:
        return Simulation(True, list(pkgs))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "") -> List[Command]:
        raise NotImplementedError

    def check_names(self, pkgs: Sequence[str]) -> None:
        for p in pkgs:
            if not valid_name(self.key, p):
                raise ValueError(f"unsafe package name: {p!r}")


def _chunks(seq: Sequence, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# --- apt / dpkg
_APT_REMV = re.compile(r"^(?:Remv|Purg)\s+(\S+)")


def parse_apt_simulation(res: RunResult) -> Simulation:
    text = res.out + "\n" + res.err
    removed = [_APT_REMV.match(l).group(1) for l in res.out.splitlines() if _APT_REMV.match(l)]  # type: ignore[union-attr]
    errors = [l for l in text.splitlines() if l.startswith("E:")]
    if res.rc != 0 or errors:
        msg = "\n".join(errors) or (res.err.strip() or "apt-get failed")
        low = msg.lower()
        if "essential" in low or "protected" in low:
            kind = "protected"
        elif _LOCK_RE.search(text):
            kind = "locked"
        elif "unmet dependencies" in low or "held broken" in low:
            kind = "needed"
        else:
            kind = "failed"
        return Simulation(False, removed, msg, kind)
    return Simulation(True, removed)


def parse_dpkg_flags(out: str) -> Dict[str, PkgFlags]:
    flags: Dict[str, PkgFlags] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0]:
            continue
        flags[parts[0]] = PkgFlags(essential=parts[1].strip().lower() == "yes",
                                   protected=parts[2].strip().lower() == "yes", priority=parts[3].strip().lower())
    return flags


class Apt(Backend):
    key = "deb"

    def available(self) -> bool:
        return bool(shutil.which("dpkg") and shutil.which("apt-get"))

    def owners(self, files: Sequence[Path], runner: Runner) -> Dict[Path, str]:
        out: Dict[Path, str] = {}
        for part in _chunks(list(files), 200):
            res = runner(["dpkg", "-S", "--"] + [str(p) for p in part], timeout=120)
            for line in res.out.splitlines():
                if ": " not in line:
                    continue
                pkgs, path = line.rsplit(": ", 1)
                pkg = pkgs.split(",")[0].strip().split(":")[0]
                if pkg and path.startswith("/"):
                    out[Path(path.strip())] = pkg
        return out

    def sizes(self, pkgs: Sequence[str], runner: Runner) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for part in _chunks(sorted(set(pkgs)), 200):
            res = runner(["dpkg-query", "-W", "-f=${Package}\t${Installed-Size}\n"] + list(part), timeout=60)
            for line in res.out.splitlines():
                name, _tab, size = line.partition("\t")
                if size.strip().isdigit():
                    out[name] = int(size) * 1024
        return out

    def flags(self, pkgs: Sequence[str], runner: Runner) -> Dict[str, PkgFlags]:
        out: Dict[str, PkgFlags] = {}
        for part in _chunks(sorted(set(pkgs)), 200):
            res = runner(["dpkg-query", "-W", "-f=${Package}\t${Essential}\t${Protected}\t${Priority}\n"]
                         + list(part), timeout=60)
            out.update(parse_dpkg_flags(res.out))
        return out

    def simulate(self, pkgs: Sequence[str], runner: Runner, purge: bool = False) -> Simulation:
        self.check_names(pkgs)
        return parse_apt_simulation(runner(["apt-get", "-s", "purge" if purge else "remove"] + list(pkgs),
                                           timeout=120))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "") -> List[Command]:
        self.check_names(pkgs)
        verb = "purge" if purge else "remove"
        return [Command(["apt-get", verb, "-y"] + list(pkgs), True, {"DEBIAN_FRONTEND": "noninteractive"},
                        f"apt-get {verb} {' '.join(pkgs)}")]


# --- dnf / rpm
_DNF_ROW = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.+\-]*)\s+"
                      r"(x86_64|noarch|aarch64|i686|i386|armv7hl|ppc64le|s390x|riscv64)\s+\S+")


_DNF_NAME_ONLY = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.+\-]*)\s*$")
_DNF_ARCH_ROW = re.compile(r"^\s+(?:x86_64|noarch|aarch64|i686|i386|armv7hl|ppc64le|s390x|riscv64)\s+\S+")
_DNF_SUMMARY = re.compile(r"(?:Remove|Removing:?)\s+(\d+)\s+Packages?", re.I)


def parse_dnf_simulation(res: RunResult) -> Simulation:
    """Read `dnf remove --assumeno`. Long package names wrap onto two lines when dnf thinks the terminal is
    narrow, so both layouts are understood, and the count is checked against dnf's own summary line: if the two
    disagree (or there is no summary) we can't trust what we parsed and refuse rather than guess."""
    text = res.out + "\n" + res.err
    removed: List[str] = []
    pending: Optional[str] = None
    for line in res.out.splitlines():
        if line.strip().startswith("Transaction Summary"):
            break
        m = _DNF_ROW.match(line)
        if m:
            pending = None
            if m.group(1) not in removed:
                removed.append(m.group(1))
            continue
        if pending and _DNF_ARCH_ROW.match(line):
            if pending not in removed:
                removed.append(pending)
            pending = None
            continue
        n = _DNF_NAME_ONLY.match(line)
        pending = n.group(1) if n and not line.rstrip().endswith(":") else None
    if _LOCK_RE.search(text):
        return Simulation(False, removed, text.strip(), "locked")
    summary = _DNF_SUMMARY.search(res.out)
    if not removed or summary is None or int(summary.group(1)) != len(removed):
        why = res.err.strip() or "could not work out what would be removed"
        return Simulation(False, [], why, "failed")
    return Simulation(True, removed)


class Dnf(Backend):
    key = "rpm"

    def available(self) -> bool:
        return bool(shutil.which("rpm") and (shutil.which("dnf") or shutil.which("dnf5")))

    def _tool(self) -> str:
        return "dnf" if shutil.which("dnf") else "dnf5"

    def owners(self, files: Sequence[Path], runner: Runner) -> Dict[Path, str]:
        out: Dict[Path, str] = {}
        for part in _chunks(list(files), 200):
            res = runner(["rpm", "-qf", "--queryformat", "%{NAME}\n"] + [str(p) for p in part], timeout=120)
            lines = res.out.splitlines()
            if len(lines) == len(part):
                for f, name in zip(part, lines):
                    if name and "not owned" not in name and " " not in name.strip():
                        out[f] = name.strip()
        return out

    def simulate(self, pkgs: Sequence[str], runner: Runner, purge: bool = False) -> Simulation:
        self.check_names(pkgs)
        return parse_dnf_simulation(runner([self._tool(), "remove", "--assumeno"] + list(pkgs), timeout=180))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "") -> List[Command]:
        self.check_names(pkgs)
        return [Command([self._tool(), "remove", "-y"] + list(pkgs), True, {}, f"{self._tool()} remove {' '.join(pkgs)}")]


# --- pacman
_PACMAN_sad2em = re.compile(r"^(.*) is owned by (\S+) ")


def parse_pacman_simulation(res: RunResult) -> Simulation:
    text = res.out + "\n" + res.err
    if res.rc != 0:
        kind = "locked" if _LOCK_RE.search(text) else ("needed" if _NEEDED_RE.search(text) else "failed")
        return Simulation(False, [], text.strip(), kind)
    removed = [l.strip() for l in res.out.splitlines()
               if l.strip() and not l.lower().startswith(("warning:", "error:", ":: "))]
    return Simulation(True, removed)


class Pacman(Backend):
    key = "pacman"

    def available(self) -> bool:
        return bool(shutil.which("pacman"))

    def owners(self, files: Sequence[Path], runner: Runner) -> Dict[Path, str]:
        out: Dict[Path, str] = {}
        for part in _chunks(list(files), 200):
            res = runner(["pacman", "-Qo"] + [str(p) for p in part], timeout=120)
            for line in res.out.splitlines():
                m = _PACMAN_sad2em.match(line)
                if m:
                    out[Path(m.group(1))] = m.group(2)
        return out

    def simulate(self, pkgs: Sequence[str], runner: Runner, purge: bool = False) -> Simulation:
        self.check_names(pkgs)
        return parse_pacman_simulation(runner(["pacman", "-Rsp", "--print-format", "%n", "--"] + list(pkgs),
                                              timeout=120))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "") -> List[Command]:
        self.check_names(pkgs)
        flag = "-Rsn" if purge else "-Rs"
        return [Command(["pacman", flag, "--noconfirm", "--"] + list(pkgs), True, {}, f"pacman {flag} {' '.join(pkgs)}")]


# --- flatpak and snap: no dry run, one app at a time
class Flatpak(Backend):
    key = "flatpak"

    def available(self) -> bool:
        return bool(shutil.which("flatpak"))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "--user") -> List[Command]:
        self.check_names(pkgs)
        if scope not in ("--user", "--system"):
            raise ValueError("bad flatpak scope")
        return [Command(["flatpak", "uninstall", "-y", scope, "--noninteractive", p], False, {},
                        f"flatpak uninstall {p}") for p in pkgs]


class Snap(Backend):
    key = "snap"

    def available(self) -> bool:
        return bool(shutil.which("snap"))

    def remove_commands(self, pkgs: Sequence[str], purge: bool = False, scope: str = "") -> List[Command]:
        self.check_names(pkgs)
        extra = ["--purge"] if purge else []
        return [Command(["snap", "remove"] + extra + [p], True, {}, f"snap remove {p}") for p in pkgs]


# ---------------------------------------------------------------- registry
_ALL: Dict[str, Backend] = {b.key: b for b in (Apt(), Dnf(), Pacman(), Flatpak(), Snap())}


def get(source: str) -> Optional[Backend]:
    return _ALL.get(source)


def native() -> Optional[Backend]:
    for key in ("deb", "rpm", "pacman"):
        b = _ALL[key]
        if b.available():
            return b
    return None


def available_keys() -> List[str]:
    return [k for k, b in _ALL.items() if b.available()]


def lookup_owners(files: Sequence[Path], runner: Runner = default_runner) -> Dict[Path, Tuple[str, str]]:
    b = native()
    if not b or not files:
        return {}
    return {p: (b.key, pkg) for p, pkg in b.owners(files, runner).items()}


def lookup_sizes(by_source: Dict[str, List[str]], runner: Runner = default_runner) -> Dict[Tuple[str, str], int]:
    out: Dict[Tuple[str, str], int] = {}
    for source, pkgs in by_source.items():
        b = _ALL.get(source)
        if b and pkgs and b.available():
            for name, size in b.sizes(pkgs, runner).items():
                out[(source, name)] = size
    return out
