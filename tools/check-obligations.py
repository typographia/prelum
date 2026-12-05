#!/usr/bin/env python3
"""Check that every obligation `allium plan` derives has a test.

The spec's header says a rule with no test is a gap.  This makes that check
mechanical: run `allium plan`, map each obligation id to the test name it must
appear under, and look for that name in the test sources.

Usage: tools/check-obligations.py [spec] [tests...]
"""

import json
import pathlib
import re
import subprocess
import sys


def snake(ident: str) -> str:
    """`rule-failure.IgnoredCharacter.1` -> `rule_failure_ignored_character_1`."""
    ident = ident.replace(".", "_").replace("-", "_")
    # Split camel case, but not at a boundary that already has an underscore.
    ident = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", ident)
    # A capitalised word after a one-letter word: ByAGroup -> By_A_Group.
    ident = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", ident)
    return ident.lower()


def main() -> int:
    spec = sys.argv[1] if len(sys.argv) > 1 else "spec/lexer.allium"
    tests = sys.argv[2:] or ["crates/prelum-input/tests"]

    plan = subprocess.run(
        ["allium", "plan", spec], capture_output=True, text=True, check=True
    )
    obligations = json.loads(plan.stdout)["obligations"]

    sources = []
    for path in tests:
        p = pathlib.Path(path)
        sources.extend(p.rglob("*.rs") if p.is_dir() else [p])
    text = "\n".join(s.read_text() for s in sources)
    names = set(re.findall(r"^fn\s+(\w+)", text, re.MULTILINE))

    missing = [o["id"] for o in obligations if snake(o["id"]) not in names]
    for o in obligations:
        print(f"{'ok  ' if snake(o['id']) in names else 'MISS'} {o['id']}")
    print(f"\n{len(obligations) - len(missing)}/{len(obligations)} obligations have a test")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
