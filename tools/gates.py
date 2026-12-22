#!/usr/bin/env python3
"""The gates: the checks that must be green before a change is accepted.

One command, one exit code, one place that says what "green" means.  Every
gate is a script under `tools/`; this file only runs them, so a gate added
there is a line here and a line in CI, not a paragraph of prose that nobody
executes.

A gate whose prerequisite is missing (the reference tree, the Allium CLI) is
reported as SKIP with the reason.  A skip is never silent: a run that could not
check something says so, and `--strict` turns every skip into a failure, which
is what a release gate wants.

Usage:
    tools/gates.py [--strict] [--list]

The reference-dependent gates (`primitives`, `refspec`) need `refs/` beside
this checkout; `tools/refresh-refs.sh` in the meta repository recreates it.
"""

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"


def run(command, name):
    """(state, detail) for one gate."""
    done = subprocess.run(command, capture_output=True, text=True)
    output = (done.stdout + done.stderr).strip().splitlines()
    tail = output[-1] if output else ""
    if done.returncode == 0:
        if tail.startswith("SKIP "):
            return "SKIP", tail[5:].strip()
        return "ok", tail
    return "FAIL", tail if tail else f"exit {done.returncode}"


def need_allium() -> str:
    return "allium CLI not on PATH (cargo install allium-cli)"


def have_allium() -> bool:
    try:
        done = subprocess.run(["allium", "--version"], capture_output=True, text=True)
    except FileNotFoundError:
        return False
    return done.returncode == 0


BASELINE = ROOT / "tools" / "allium-baseline.txt"


def baseline() -> dict:
    """`(spec, code) -> count` from the diagnostics ledger."""
    rows = {}
    if not BASELINE.exists():
        return rows
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 3 and parts[2].isdigit():
            rows[(parts[0], parts[1])] = int(parts[2])
    return rows


def spec_errors() -> tuple:
    """The diagnostics `allium check` reports across spec/.

    The policy is *no errors*, and *no growth* in the known debt: the ledger
    in `tools/allium-baseline.txt` records how many diagnostics of each kind
    each spec carries, and a new one, or one more of an old one, fails the
    gate.  The ledger may only shrink -- a row that is now lower than the
    recorded count is reported so it can be lowered in the same change.
    """
    files = sorted((ROOT / "spec").glob("*.allium"))
    ledger = baseline()
    seen = {}
    errors = []
    for path in files:
        done = subprocess.run(["allium", "check", str(path)], capture_output=True, text=True)
        try:
            report = json.loads(done.stdout)
        except json.JSONDecodeError:
            errors.append(f"{path.name}: unparsable check output")
            continue
        for diagnostic in report.get("diagnostics", []):
            code = diagnostic.get("code")
            if diagnostic.get("severity") == "error":
                errors.append(f"{path.name}:{code}")
            else:
                seen[(path.name, code)] = seen.get((path.name, code), 0) + 1

    problems = list(errors)
    for key, count in sorted(seen.items()):
        allowed = ledger.get(key, 0)
        if count > allowed:
            problems.append(f"{key[0]}:{key[1]} {count} > {allowed}")
    stale = [
        f"{name}:{code} {ledger[(name, code)]} -> {seen.get((name, code), 0)}"
        for name, code in sorted(ledger)
        if seen.get((name, code), 0) < ledger[(name, code)]
    ]

    detail = f"{len(files)} specs, {sum(seen.values())} known diagnostics"
    if problems:
        return "FAIL", "; ".join(problems[:6])
    if stale:
        return "ok", f"{detail}; ledger can shrink: {', '.join(stale[:4])}"
    return "ok", detail


def main() -> int:
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        return 0
    strict = "--strict" in args

    gates = [
        # The shared reference-suite harness: normalizers and ledgers have
        # their own unit tests so every suite can rely on them.
        (
            "harness",
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(ROOT / "tools" / "tests"),
                "-p",
                "test_*.py",
            ],
        ),
        ("layers", [sys.executable, str(ROOT / "tools" / "check-layers.py")]),
        (
            "obligations",
            [sys.executable, str(ROOT / "tools" / "check-obligations.py"), "--all"],
        ),
        # The format build and the plain documents: the critical path's first
        # step, and it needs the CLI, so it builds it when it is missing.
        ("plain-corpus", [sys.executable, str(ROOT / "tools" / "plain-corpus.py")]),
        # Generate docstrip.tex/latex.ltx from the reference sources, then
        # build latex.fmt and compile the LaTeX corpus with it.
        ("latex-format", [sys.executable, str(ROOT / "tools" / "latex-format.py")]),
        ("latex-corpus", [sys.executable, str(ROOT / "tools" / "latex-corpus.py")]),
        # The reference `.lvt`/`.tlg` validation suite (the base testfiles).
        ("latex-testfiles", [sys.executable, str(ROOT / "tools" / "latex-testfiles.py")]),
        # A run that read the machine repeats from its own log.
        ("lua-replay", [sys.executable, str(ROOT / "tools" / "lua-replay.py")]),
    ]

    # Gates that need a reference tree.
    if REFS.is_dir():
        gates.append(("primitives", [sys.executable, str(ROOT / "tools" / "check-primitives.py")]))
        gates.append(("refspec", [sys.executable, str(ROOT / "tools" / "check-refspec.py")]))
        gates.append(("trip", [sys.executable, str(ROOT / "tools" / "trip.py")]))
        gates.append(("etrip", [sys.executable, str(ROOT / "tools" / "etrip.py")]))
        gates.append(("pdftex-tests", [sys.executable, str(ROOT / "tools" / "pdftex-tests.py")]))
        gates.append(("xetex-tests", [sys.executable, str(ROOT / "tools" / "xetex-tests.py")]))
        gates.append(("luatex-tests", [sys.executable, str(ROOT / "tools" / "luatex-tests.py")]))

    if "--list" in args:
        for name, command in gates:
            print(f"{name}: {' '.join(command)}")
        return 0

    only = None
    for index, arg in enumerate(args):
        if arg == "--only":
            if index + 1 >= len(args):
                print("gates: --only needs a comma-separated gate list", file=sys.stderr)
                return 2
            only = {name for name in args[index + 1].split(",") if name}
        elif arg.startswith("--only="):
            only = {name for name in arg.split("=", 1)[1].split(",") if name}
    if only is not None:
        known = {name for name, _ in gates}
        unknown = sorted(only - known - {"specs"})
        if unknown:
            print(f"gates: unknown gate(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        gates = [(name, command) for name, command in gates if name in only]

    results = []
    if only is None or "specs" in only:
        if have_allium():
            results.append(("specs", *spec_errors()))
        else:
            results.append(("specs", "SKIP", need_allium()))

    for name, command in gates:
        results.append((name, *run(command, name)))

    if not REFS.is_dir():
        for name in (
            "primitives", "refspec", "trip", "etrip", "pdftex-tests",
            "xetex-tests", "luatex-tests",
        ):
            if only is None or name in only:
                results.append((name, "SKIP", f"no reference tree at {REFS}"))
    if not have_allium() and (only is None or "obligations" in only):
        results.append(("obligations", "SKIP", need_allium()))

    width = max(len(name) for name, _, _ in results)
    failed = 0
    skipped = 0
    for name, state, detail in results:
        if state == "FAIL":
            failed += 1
        elif state == "SKIP":
            skipped += 1
        print(f"{state:5} {name:<{width}}  {detail}")

    print(f"\n{len(results) - failed - skipped} ok, {skipped} skipped, {failed} failed")
    if failed:
        return 1
    if strict and skipped:
        print("--strict: a skipped gate is a failure")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
