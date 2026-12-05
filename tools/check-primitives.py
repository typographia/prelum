#!/usr/bin/env python3
"""Check which primitives the reference sources define and the engine lacks.

`tex.web`, `etex.ch` and `pdftex.web` each call `primitive("name", ...)` for
every command they add.  The engine's names live in
`crates/prelum-expand/src/eqtb.rs` (the `named_enum!` entries) plus the few
control sequences it interns directly.  This compares the two sets and
fails on any name that is neither implemented nor listed in
`tools/primitives.baseline`.

The baseline is the known gap: the PDF backend (M8) and the e-TeX extras not
scheduled yet.  An entry that the engine now implements is a stale line --
remove it, so the baseline only shrinks.

Usage: tools/check-primitives.py [--bless]
"""

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs" / "engines" / "texlive-source" / "texk" / "web2c"
SOURCES = ["tex.web", "etexdir/etex.ch", "pdftexdir/pdftex.web"]
BASELINE = ROOT / "tools" / "primitives.baseline"
EQTB = ROOT / "crates" / "prelum-expand" / "src" / "eqtb.rs"

PRIMITIVE = re.compile(r'primitive\("([A-Za-z]+)"')
NAMED = re.compile(r'=>\s*b"([A-Za-z@]+)"')
INTERNED = re.compile(r'intern_multi\(b"([A-Za-z@]+)"\)')


def implemented() -> set:
    """Every command name the engine has a primitive meaning for."""
    names = set(NAMED.findall(EQTB.read_text()))
    for path in (ROOT / "crates" / "prelum-expand" / "src").rglob("*.rs"):
        names |= set(INTERNED.findall(path.read_text(errors="ignore")))
    return names


def reference() -> dict:
    """The primitives each reference file defines."""
    found = {}
    for name in SOURCES:
        path = REFS / name
        if not path.exists():
            continue
        found[name] = set(PRIMITIVE.findall(path.read_text(errors="ignore")))
    return found


def read_baseline() -> set:
    if not BASELINE.exists():
        return set()
    return {
        line.strip()
        for line in BASELINE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }


def write_baseline(names: set) -> None:
    groups = {
        "pdfTeX's PDF backend (M8)": [n for n in names if n.startswith("pdf")],
        "e-TeX and TeXXeT extras not scheduled": [
            n for n in names if not n.startswith("pdf")
        ],
    }
    out = [
        "# Primitives the reference sources define and the engine does not.",
        "# Regenerate with tools/check-primitives.py --bless; remove entries",
        "# by hand as they are implemented, so the list only shrinks.",
    ]
    for title, items in groups.items():
        if not items:
            continue
        out.append(f"\n# {title}")
        out.extend(sorted(items))
    BASELINE.write_text("\n".join(out) + "\n")


def main() -> int:
    names = implemented()
    found = reference()
    baseline = read_baseline()

    missing = {}
    for source, prims in found.items():
        miss = sorted(prims - names)
        missing[source] = miss
        print(f"{source}: {len(prims) - len(miss)}/{len(prims)} implemented")
        if miss:
            print(f"  missing: {' '.join(miss)}")

    unknown = sorted({n for miss in missing.values() for n in miss} - baseline)
    stale = sorted(baseline & names)

    if "--bless" in sys.argv[1:]:
        write_baseline({n for miss in missing.values() for n in miss})
        print(f"\nblessed {BASELINE.relative_to(ROOT)}")
        return 0

    problems = 0
    if unknown:
        print(f"\nFAIL: {len(unknown)} primitives are missing and not baselined:")
        print("  " + " ".join(unknown))
        problems += len(unknown)
    if stale:
        print(f"\nFAIL: {len(stale)} baseline entries are implemented now:")
        print("  " + " ".join(stale))
        problems += len(stale)
    if not problems:
        print(f"\nok: {len(baseline)} known gaps, nothing new")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
