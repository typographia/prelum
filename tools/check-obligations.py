#!/usr/bin/env python3
"""Check that every obligation `allium plan` derives has a test.

The spec's header says a rule with no test is a gap.  This makes that check
mechanical: run `allium plan`, map each obligation id to the test name it must
appear under, and look for that name in the test sources.

Usage:
    tools/check-obligations.py [spec] [tests...]
    tools/check-obligations.py --all

`--all` checks every spec in `spec/` against every test in `crates/*/tests`
and `tools/*/tests`, which is what the gate runs: a test that moves between
crates must not need a second edit here, and a new spec cannot be added
without its gate noticing.
"""

import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def snake(ident: str) -> str:
    """`rule-failure.IgnoredCharacter.1` -> `rule_failure_ignored_character_1`."""
    ident = ident.replace(".", "_").replace("-", "_")
    # Split camel case, but not at a boundary that already has an underscore.
    ident = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", ident)
    # A capitalised word after a one-letter word: ByAGroup -> By_A_Group.
    ident = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", ident)
    return ident.lower()


def test_sources(roots) -> str:
    sources = []
    for root in roots:
        path = pathlib.Path(root)
        if path.is_dir():
            sources.extend(path.rglob("*.rs"))
        elif path.is_file():
            sources.append(path)
    return "\n".join(source.read_text(encoding="utf-8") for source in sources)


def test_names(text: str) -> set:
    return set(re.findall(r"^fn\s+(\w+)", text, re.MULTILINE))


def plan(spec: pathlib.Path):
    run = subprocess.run(
        ["allium", "plan", str(spec)], capture_output=True, text=True
    )
    if run.returncode != 0:
        return None
    return json.loads(run.stdout)["obligations"]


def check(spec: pathlib.Path, names: set, verbose: bool) -> int:
    obligations = plan(spec)
    if obligations is None:
        print(f"MISS {spec}: allium plan failed")
        return 1
    missing = [o["id"] for o in obligations if snake(o["id"]) not in names]
    for o in obligations:
        if verbose or snake(o["id"]) in names:
            print(f"{'ok  ' if snake(o['id']) in names else 'MISS'} {o['id']}")
    print(
        f"{'ok  ' if not missing else 'MISS'} {spec.name}: "
        f"{len(obligations) - len(missing)}/{len(obligations)} obligations have a test"
    )
    return len(missing)


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--all":
        specs = sorted((ROOT / "spec").glob("*.allium"))
        if not specs:
            print("MISS no specs under spec/")
            return 1
        names = test_names(
            test_sources(
                [ROOT / "crates" for _ in [0]] + list((ROOT / "crates").glob("*/tests"))
                + list((ROOT / "tools").glob("*/tests"))
            )
        )
        failed = sum(check(spec, names, verbose=False) for spec in specs)
        total = 0
        for spec in specs:
            obligations = plan(spec)
            total += len(obligations or [])
        print(f"\n{len(specs)} specs, {total} obligations, {failed} without a test")
        return 1 if failed else 0

    spec = pathlib.Path(args[0]) if args else pathlib.Path("spec/lexer.allium")
    tests = args[1:] or ["crates/prelum-input/tests"]
    names = test_names(test_sources(tests))
    missing = check(spec, names, verbose=True)
    print(f"\n{'ok' if not missing else 'MISS'}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
