#!/usr/bin/env python3
"""Collect every _("...") string into po/appwright.pot (no gettext tools needed)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
seen = {}
for f in sorted((ROOT / "src" / "appwright").glob("*.py")):
    for n in ast.walk(ast.parse(f.read_text())):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_" and n.args and isinstance(n.args[0], ast.Constant):
            seen.setdefault(n.args[0].value, f"{f.name}:{n.lineno}")
out = ['msgid ""', 'msgstr ""', '"Content-Type: text/plain; charset=UTF-8\\n"', '']
for msg, where in seen.items():
    esc = msg.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    out += [f"#: {where}", f'msgid "{esc}"', 'msgstr ""', '']
(ROOT / "po").mkdir(exist_ok=True)
(ROOT / "po" / "appwright.pot").write_text("\n".join(out), encoding="utf-8")
print(f"{len(seen)} strings -> po/appwright.pot")
