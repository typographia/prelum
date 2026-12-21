#!/usr/bin/env python3
"""Burndown: obligations against tests, for every spec.

The migration skill asks for progress as numbers rather than prose, and the
numbers this project has are obligations: `allium plan` derives them from a
spec, and a rule with no test is a gap.  This prints one row per spec and the
total, and exits non-zero if anything is missing.

A test counts wherever it is under `crates/` or `tools/`, not only in the
crate a spec belongs to: the question here is coverage, and a test in the
wrong crate is a different (smaller) problem than no test at all.

Usage: tools/burndown.py [--missing]
"""

import importlib.util
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def snake():
    """`check-obligations.py`'s name mapping, loaded rather than copied."""
    path = ROOT / "tools" / "check-obligations.py"
    spec = importlib.util.spec_from_file_location("check_obligations", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.snake


def tests() -> set:
    """Every function name defined in a Rust source under crates/ or tools/."""
    names = set()
    for base in ("crates", "tools"):
        for path in (ROOT / base).rglob("*.rs"):
            if "target" in path.parts:
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line.startswith("fn "):
                    names.add(line[3:].split("(")[0].strip())
    return names


def main() -> int:
    verbose = "--missing" in sys.argv
    name_of = snake()
    defined = tests()

    rows = []
    specs = sorted((ROOT / "spec").glob("*.allium"))
    specs += sorted((ROOT / "spec" / "ref").glob("*.allium"))
    for spec in specs:
        label = str(spec.relative_to(ROOT / "spec"))
        plan = subprocess.run(
            ["allium", "plan", str(spec)], capture_output=True, text=True
        )
        if plan.returncode != 0:
            rows.append((label, None, 0, ["allium plan failed"]))
            continue
        obligations = json.loads(plan.stdout)["obligations"]
        missing = [o["id"] for o in obligations if name_of(o["id"]) not in defined]
        rows.append((label, len(obligations), len(obligations) - len(missing), missing))

    width = max(len(row[0]) for row in rows)
    print(f"{'spec':<{width}}  obligations  tested  missing")
    total = tested = 0
    failed = 0
    for name, count, covered, missing in rows:
        if count is None:
            print(f"{name:<{width}}  {'--':>11}  {'--':>6}  {'--':>7}")
            failed += 1
            continue
        total += count
        tested += covered
        failed += len(missing)
        print(f"{name:<{width}}  {count:>11}  {covered:>6}  {len(missing):>7}")
        if verbose:
            for ident in missing:
                print(f"{'':<{width}}  MISS {ident}")
    print(f"\n{tested}/{total} obligations have a test")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
