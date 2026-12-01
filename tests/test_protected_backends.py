import os
import pytest
from appwright import backends, protected
from appwright.backends import RunResult, classify_failure, valid_name
from appwright.protected import PkgFlags, evaluate, is_protected_name


@pytest.mark.parametrize("name", ["gnome-shell", "ubuntu-desktop", "ubuntu-desktop-minimal", "network-manager", "systemd",
                                  "libc6:amd64", "linux-image-6.8.0-generic", "apt", "dpkg", "python3", "grub-efi-amd64",
                                  "sddm", "plasma-desktop", "xorg", "appwright", "flatpak", "snapd", "sudo", "Bash"])
def test_protected(name):
    assert is_protected_name(name)


@pytest.mark.parametrize("name", ["inkscape", "libreoffice-calc", "vlc", "gimp", "firefox", "libreoffice-common"])
def test_not_protected(name):
    assert not is_protected_name(name)


def test_evaluate_flags_and_limits():
    assert evaluate(["vlc"]) is None
    assert evaluate(["x"], {"x": PkgFlags(essential=True)}).kind == "protected"
    assert evaluate(["x"], {"x": PkgFlags(priority="required")}).kind == "protected"
    assert evaluate(["x"], {"x": PkgFlags(priority="optional")}) is None
    big = [f"pkg{i}" for i in range(protected.MAX_REMOVAL + 1)]
    assert evaluate(big).kind == "too-many"
    assert evaluate(big[:protected.MAX_REMOVAL]) is None
    b = evaluate(["vlc", "gdm3"])
    assert b.packages == ["gdm3"]


@pytest.mark.parametrize("src,name,ok", [
    ("deb", "libreoffice-calc", True), ("deb", "g++-12", True), ("deb", "-rf", False), ("deb", "a b", False),
    ("deb", "a;rm", False), ("deb", "$(x)", False), ("deb", "", False), ("deb", "Upper", False), ("deb", "a:amd64", True),
    ("flatpak", "org.gimp.GIMP", True), ("flatpak", "gimp", False), ("flatpak", "org.x.Y; rm", False),
    ("snap", "firefox", True), ("snap", "--purge", False), ("snap", "Fire", False),
    ("rpm", "gcc-c++", True), ("rpm", "-x", False), ("pacman", "visual-studio-code-bin", True), ("pacman", "a/b", False)])
def test_valid_name(src, name, ok):
    assert valid_name(src, name) is ok


def test_unsafe_name_never_reaches_command():
    with pytest.raises(ValueError):
        backends.Apt().remove_commands(["vlc; rm -rf /"])
    with pytest.raises(ValueError):
        backends.Apt().simulate(["-y"], lambda *a, **k: RunResult(0))
    with pytest.raises(ValueError):
        backends.Flatpak().remove_commands(["--all"], False, "--user")
    with pytest.raises(ValueError):
        backends.Flatpak().remove_commands(["org.a.B"], False, "--user; x")


APT_OK = "Reading package lists...\nRemv libreoffice-calc [1:7]\nRemv libreoffice-base-core [1:7]\nPurg foo:amd64 [1]\n"


def test_parse_apt_ok():
    s = backends.parse_apt_simulation(RunResult(0, APT_OK, ""))
    assert s.ok and s.removed == ["libreoffice-calc", "libreoffice-base-core", "foo:amd64"]


def test_parse_apt_errors():
    assert backends.parse_apt_simulation(RunResult(100, "", "E: Unable to locate package zzz")).kind == "failed"
    assert backends.parse_apt_simulation(RunResult(100, "", "E: Could not get lock /var/lib/dpkg/lock-frontend")).kind == "locked"
    assert backends.parse_apt_simulation(RunResult(100, "", "E: Unmet dependencies. Try 'apt --fix-broken install'")).kind == "needed"
    assert backends.parse_apt_simulation(RunResult(100, "", "E: Removing essential system-critical packages is not permitted")).kind == "protected"


def test_parse_dpkg_flags():
    f = backends.parse_dpkg_flags("bash\tyes\t\trequired\nvlc\t\t\toptional\nbad\n")
    assert f["bash"].essential and f["bash"].priority == "required" and not f["vlc"].essential and "bad" not in f


DNF_OK = ("Dependencies resolved.\n Package   Arch   Version  Repo  Size\nRemoving:\n gimp   x86_64  2.10  @fedora  50 M\n"
          "Removing dependent packages:\n gimp-libs  x86_64  2.10 @fedora 3 M\n\nTransaction Summary\n Remove  2 Packages\n")
DNF_WRAPPED = ("Removing:\n gnome-shell-extension-appindicator\n                      noarch  59-1.fc43  @fedora  1.0 M\n"
               " vlc  x86_64  3.0  @rpmfusion  5 M\n\nTransaction Summary\n Remove  2 Packages\n")


def test_parse_dnf():
    s = backends.parse_dnf_simulation(RunResult(1, DNF_OK, ""))
    assert s.ok and s.removed == ["gimp", "gimp-libs"]
    assert not backends.parse_dnf_simulation(RunResult(1, "garbage", "")).ok       # unparseable -> safe block


def test_parse_dnf_wrapped_names_are_not_missed():
    s = backends.parse_dnf_simulation(RunResult(1, DNF_WRAPPED, ""))
    assert s.ok and s.removed == ["gnome-shell-extension-appindicator", "vlc"]


def test_parse_dnf_count_mismatch_blocks():
    bad = DNF_OK.replace("Remove  2 Packages", "Remove  3 Packages")
    assert not backends.parse_dnf_simulation(RunResult(1, bad, "")).ok
    assert not backends.parse_dnf_simulation(RunResult(1, DNF_OK.split("Transaction Summary")[0], "")).ok  # no summary
    dnf5 = DNF_OK.replace("Remove  2 Packages", "Removing:          2 packages")
    assert backends.parse_dnf_simulation(RunResult(1, dnf5, "")).ok


def test_dnf_wrapped_protected_package_is_still_caught():
    out = ("Removing:\n gnome-shell\n          x86_64  47  @fedora  9 M\n\nTransaction Summary\n Remove  1 Package\n")
    s = backends.parse_dnf_simulation(RunResult(1, out, ""))
    assert s.ok and protected.evaluate(s.removed).kind == "protected"


def test_parse_pacman():
    assert backends.parse_pacman_simulation(RunResult(0, "gimp\ngegl\n", "")).removed == ["gimp", "gegl"]
    assert backends.parse_pacman_simulation(RunResult(1, "", "error: failed to prepare transaction (could not satisfy dependencies)")).kind == "needed"


@pytest.mark.parametrize("res,via,kind", [
    (RunResult(126, "", ""), True, "cancelled"), (RunResult(127, "", ""), True, "auth"),
    (RunResult(127, "", "x: command not found"), True, "failed"),
    (RunResult(100, "", "E: Could not get lock /var/lib/dpkg/lock"), False, "locked"),
    (RunResult(1, "", "snap has running apps (firefox)"), False, "running"),
    (RunResult(124, "", "timed out"), False, "failed"), (RunResult(1, "", "boom"), False, "failed")])
def test_classify(res, via, kind):
    assert classify_failure(res, via)[0] == kind


def test_privilege_and_invocation(monkeypatch):
    cmd = backends.Command(["apt-get", "remove", "-y", "vlc"], True, {"DEBIAN_FRONTEND": "noninteractive"})
    argv, env = backends.build_invocation(cmd, ["pkexec"])
    assert argv == ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "remove", "-y", "vlc"] and env is None
    argv, env = backends.build_invocation(cmd, [])
    assert argv[0] == "env" or argv[0] == "apt-get"
    with pytest.raises(backends.PrivilegeUnavailable):
        backends.build_invocation(cmd, None)
    plain = backends.Command(["flatpak", "x"], False)
    assert backends.build_invocation(plain, None)[0] == ["flatpak", "x"]
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(backends.shutil, "which", lambda n: None)
    assert backends.privilege_prefix() is None
    monkeypatch.setattr(backends.shutil, "which", lambda n: "/usr/bin/pkexec")
    assert backends.privilege_prefix() == ["/usr/bin/pkexec"]
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    assert backends.privilege_prefix() == []


def test_default_runner():
    assert backends.default_runner(["definitely-not-a-command-xyz"]).rc == 127
    assert backends.default_runner(["echo", "hi; rm"]).out.strip() == "hi; rm"  # no shell interpretation
    assert backends.default_runner(["sleep", "5"], timeout=0.2).rc == 124
    with pytest.raises(TypeError):
        backends.default_runner("echo hi")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        backends.default_runner([])


def test_flatpak_snap_commands():
    c = backends.Flatpak().remove_commands(["org.gimp.GIMP"], False, "--system")[0]
    assert c.argv[:4] == ["flatpak", "uninstall", "-y", "--system"] and not c.needs_root
    s = backends.Snap().remove_commands(["vlc"], True)[0]
    assert s.argv == ["snap", "remove", "--purge", "vlc"] and s.needs_root


def test_real_apt_flags_and_owners():
    if not backends.Apt().available():
        pytest.skip("no apt")
    a = backends.Apt()
    f = a.flags(["bash", "coreutils"], backends.default_runner)
    assert f["bash"].essential
    own = a.owners([__import__("pathlib").Path("/usr/bin/env")], backends.default_runner)
    assert own and list(own.values())[0] == "coreutils"
