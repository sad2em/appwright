"""Static guarantees about the code itself: no shell, no eval, no GTK API newer than 4.6, Python 3.9 syntax."""
import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "appwright"
FILES = sorted(SRC.glob("*.py"))


def trees():
    for f in FILES:
        yield f, ast.parse(f.read_text(), filename=str(f))


def test_files_found():
    assert len(FILES) >= 15


def test_no_shell_true_os_system_eval_exec():
    bad = []
    for f, t in trees():
        for n in ast.walk(t):
            if isinstance(n, ast.keyword) and n.arg == "shell" and getattr(n.value, "value", None) is True:
                bad.append((f.name, n.lineno, "shell=True"))
            if isinstance(n, ast.Call):
                fn = n.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                owner = getattr(getattr(fn, "value", None), "id", "")
                if (owner, name) in {("os", "system"), ("os", "popen")} or name in {"eval", "exec"} and owner == "":
                    bad.append((f.name, n.lineno, name))
                if name in {"Popen", "run", "call", "check_output", "check_call"} and owner == "subprocess" and n.args:
                    if isinstance(n.args[0], (ast.Constant, ast.JoinedStr)):
                        bad.append((f.name, n.lineno, "string command"))
    assert not bad, bad


def test_python39_syntax():
    for f in FILES:
        ast.parse(f.read_text(), feature_version=(3, 9))


def test_no_runtime_pep604_or_match():
    """Without `from __future__ import annotations`, `X | Y` and match break Python 3.9."""
    for f, t in trees():
        src = f.read_text()
        if f.name != "__init__.py":
            assert "from __future__ import annotations" in src, f.name
        assert not any(isinstance(n, ast.Match) for n in ast.walk(t)) if hasattr(ast, "Match") else True


BANNED_GTK = ["Gtk.AlertDialog", "Gtk.FileDialog", "Gtk.ColorDialog", "Gtk.FontDialog", "Adw", "libadwaita",
              "Gtk.FileChooserDialog", "Gtk.ColorChooserDialog", "Gtk.MessageDialog", "Gtk.Dialog(", "Gtk.Grid.set_",
              "gi.require_version(\"Adw\""]


def test_gui_uses_only_gtk46_api():
    src = (SRC / "gui.py").read_text()
    assert "gi.require_version(\"Gtk\", \"4.0\")" in src
    for banned in BANNED_GTK:
        assert banned not in src, banned


def test_no_other_module_imports_gtk():
    for f in FILES:
        if f.name in ("gui.py", "doctor.py"):
            continue
        assert "gi.repository" not in f.read_text(), f.name


def test_gui_has_accessible_names_for_inputs():
    src = (SRC / "gui.py").read_text()
    assert src.count("AccessibleProperty.LABEL") >= 6
    for key in ("<Primary>f", "<Primary>n", "<Primary>z"):
        assert key in src
    assert "Gdk.KEY_Escape" in src


def test_user_visible_strings_are_translatable():
    """Every _("...") call uses a plain literal (so xgettext can find it)."""
    for f, t in trees():
        for n in ast.walk(t):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_" and n.args:
                assert isinstance(n.args[0], ast.Constant), (f.name, n.lineno)


def test_no_network_code():
    for f in FILES:
        s = f.read_text()
        for word in ("urllib.request", "urllib3", "requests", "socket", "http.client", "ftplib", "smtplib"):
            assert not re.search(rf"^\s*(import|from)\s+{word}", s, re.M), (f.name, word)


def test_no_writes_to_system_paths_in_editor():
    s = (SRC / "editor.py").read_text()
    assert "/usr" not in s and "/etc" not in s
