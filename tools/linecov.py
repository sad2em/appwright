#!/usr/bin/env python3
"""Tiny line-coverage report for the test suite (stdlib only, Python 3.12+).

    python3 tools/linecov.py            # runs pytest, prints per-file coverage
    python3 tools/linecov.py --fail-under 85
"""
import argparse
import dis
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "appwright"


def executable_lines(path: Path) -> set:
    code = compile(path.read_text(), str(path), "exec")
    lines, stack = set(), [code]
    while stack:
        c = stack.pop()
        lines |= {ln for _, ln in dis.findlinestarts(c) if ln}
        stack += [k for k in c.co_consts if hasattr(k, "co_code")]
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fail-under", type=float, default=0)
    ap.add_argument("pytest_args", nargs="*")
    a = ap.parse_args()
    mon = sys.monitoring
    tool = mon.COVERAGE_ID
    hit = {}
    prefix = str(PKG)

    def on_line(code, line):
        if code.co_filename.startswith(prefix):
            hit.setdefault(code.co_filename, set()).add(line)
        return mon.DISABLE if not code.co_filename.startswith(prefix) else None

    mon.use_tool_id(tool, "linecov")
    mon.register_callback(tool, mon.events.LINE, on_line)
    mon.set_events(tool, mon.events.LINE)
    import pytest
    rc = pytest.main(["-q", "-p", "no:cacheprovider", str(ROOT / "tests")] + a.pytest_args)
    mon.set_events(tool, 0)
    tot = cov = 0
    print(f"\n{'file':<22}{'lines':>7}{'hit':>7}{'cover':>8}  missing")
    for f in sorted(PKG.glob("*.py")):
        ex = executable_lines(f)
        h = hit.get(str(f), set()) & ex
        tot += len(ex); cov += len(h)
        miss = sorted(ex - h)
        pct = 100 * len(h) / len(ex) if ex else 100
        print(f"{f.name:<22}{len(ex):>7}{len(h):>7}{pct:>7.0f}%  {','.join(map(str, miss[:12]))}{'…' if len(miss) > 12 else ''}")
    total = 100 * cov / tot if tot else 100
    print(f"{'TOTAL':<22}{tot:>7}{cov:>7}{total:>7.1f}%")
    return int(rc) or (1 if total < a.fail_under else 0)


if __name__ == "__main__":
    sys.exit(main())
