#!/usr/bin/env python3
"""Check the reference models: every citation resolves, every rule has a test.

`spec/ref/*.allium` describes `pdftex`, `dvitype` and `tex.web`, not Prelum.
Its citations are line numbers in the pinned sources under `refs/`, and its
rules are checked by `tools/refgate`, which runs the real binaries.  This
script makes both claims mechanical:

  1. `tex.web:12439` must be a line that exists in
     `refs/engines/texlive-source/texk/web2c/tex.web`.  A TeX Live update that
     moves the code turns a stale comment into a failed check instead of a
     misleading one.
  2. every obligation `allium plan` derives must have a test in
     `tools/refgate/tests`.  That mapping already lives in
     `check-obligations.py`, so it is called rather than copied.

Usage: tools/check-refspec.py [specs...]
"""

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"
TESTS = ROOT / "tools" / "prelum-refgate" / "tests"

# `tex.web:12439`, `dvitype.web:499`.  The name is the base name of the file.
CITATION = re.compile(r"([A-Za-z0-9_.-]+)\.web:(\d+)")


def sources() -> dict:
    """Every `.web` file under refs/, keyed by base name."""
    found = {}
    for path in REFS.rglob("*.web"):
        found.setdefault(path.name, path)
    return found


def check_citations(spec: pathlib.Path) -> int:
    """Report citations that name a missing file or a line past the end."""
    known = sources()
    resolved = 0
    missing = 0
    for name, number in CITATION.findall(spec.read_text(encoding="utf-8")):
        path = known.get(f"{name}.web")
        if path is None:
            print(f"MISS {name}.web is not under {REFS}")
            missing += 1
            continue
        count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        if not 1 <= int(number) <= count:
            print(f"MISS {name}.web:{number}, but the file has {count} lines")
            missing += 1
            continue
        resolved += 1
    print(f"{'ok  ' if not missing else 'MISS'} {spec.name}: {resolved} citations resolve")
    return missing


def check_obligations(spec: pathlib.Path) -> int:
    """Run the obligation checker and echo its summary."""
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check-obligations.py"), str(spec), str(TESTS)],
        capture_output=True,
        text=True,
    )
    summary = run.stdout.strip().splitlines()
    if summary:
        print(summary[-1])
    if run.returncode != 0:
        print(run.stdout, end="")
    return 0 if run.returncode == 0 else 1


def main() -> int:
    specs = [pathlib.Path(arg) for arg in sys.argv[1:]]
    if not specs:
        specs = sorted((ROOT / "spec" / "ref").glob("*.allium"))
    failed = 0
    for spec in specs:
        failed += check_citations(spec)
        failed += check_obligations(spec)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
