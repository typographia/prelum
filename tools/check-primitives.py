#!/usr/bin/env python3
"""Check which primitives the reference sources define and the engine lacks.

`tex.web`, `etex.ch`, `pdftex.web` and `xetex.web` call
`primitive("name", ...)` for every command they add; LuaTeX builds its names
with `primitive_luatex("name", ...)` in `luatexdir/tex/commands.c`.  The
engine's names live in the `named_enum!` tables in
`crates/prelum-expand/src/eqtb.rs`, plus the names it interns directly and
the alias table that binds XeTeX's second spellings (\\Umathcode and
\\XeTeXmathcode are one meaning).  This compares the sets and fails on any
name that is neither implemented nor listed in `tools/primitives.baseline`.

The baseline is the known gap, grouped by the engine that owns the name: the
PDF backend (M8), the e-TeX extras, and the XeTeX and LuaTeX surfaces.  An
entry that the engine now implements is a stale line -- remove it, so the
baseline only shrinks.

Usage: tools/check-primitives.py [--bless]
"""

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs" / "engines" / "texlive-source" / "texk" / "web2c"
BASELINE = ROOT / "tools" / "primitives.baseline"
EQTB = ROOT / "crates" / "prelum-expand" / "src" / "eqtb.rs"

PRIMITIVE = re.compile(r'primitive\("([A-Za-z]+)"')
LUATEX_PRIMITIVE = re.compile(r'primitive_luatex\("([a-z]+)"')
CH_BLOCK = re.compile(r"@x[^\n]*\n(.*?)@y\n(.*?)@z", re.S)


def ch_primitives(text: str) -> set:
    """Primitives a web2c change file adds.

    A change file's @y text repeats the surrounding unchanged lines from
    tex.web (for example tracingstacklevels.ch restates the
    `primitive("tracingcharsubdef", ...)` call it extends), so take only
    names that appear in @y but not in the matching @x block.
    """
    names = set()
    for old, new in CH_BLOCK.findall(text):
        names |= set(PRIMITIVE.findall(new)) - set(PRIMITIVE.findall(old))
    return names


# The third element is a regex, or `None` for a web2c .ch change file.
SOURCES = [
    ("tex.web", "tex.web", PRIMITIVE),
    ("etexdir/etex.ch", "etexdir/etex.ch", PRIMITIVE),
    ("showstream.ch", "showstream.ch", None),
    ("partoken.ch", "partoken.ch", None),
    ("tracingstacklevels.ch", "tracingstacklevels.ch", None),
    ("euptexdir/suppresserrors.ch", "euptexdir/suppresserrors.ch", None),
    ("pdftexdir/pdftex.web", "pdftexdir/pdftex.web", PRIMITIVE),
    ("xetexdir/xetex.web", "xetexdir/xetex.web", PRIMITIVE),
    ("luatexdir/tex/commands.c", "luatexdir/tex/commands.c", LUATEX_PRIMITIVE),
]
NAMED = re.compile(r'=>\s*b"([A-Za-z@]+)"')
INTERNED = re.compile(r'intern_multi\(b"([A-Za-z@]+)"\)')
# The XeTeX alias table binds the second spelling of each extended math
# command to the same `Primitive` (expand.rs, the `install` loop).
ALIASED = re.compile(r'\(b"([A-Za-z@]+)"(?:\.as_slice\(\))?,\s*Primitive::')


def implemented() -> set:
    """Every command name the engine has a primitive meaning for."""
    names = set(NAMED.findall(EQTB.read_text(encoding="utf-8")))
    for path in (ROOT / "crates" / "prelum-expand" / "src").rglob("*.rs"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        names |= set(INTERNED.findall(text))
        names |= set(ALIASED.findall(text))
    return names


def reference() -> dict:
    """The primitives each reference file defines."""
    found = {}
    for label, name, pattern in SOURCES:
        path = REFS / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if pattern is None:
            found[label] = ch_primitives(text)
        else:
            found[label] = set(pattern.findall(text))
    return found


def read_baseline() -> set:
    if not BASELINE.exists():
        return set()
    return {
        line.strip()
        for line in BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def write_baseline(found: dict, missing: dict) -> None:
    all_missing = {n for names in missing.values() for n in names}
    pdf = found.get("pdftexdir/pdftex.web", set())
    tex = found.get("tex.web", set())
    etex = found.get("etexdir/etex.ch", set())
    xetex = found.get("xetexdir/xetex.web", set())
    luatex = found.get("luatexdir/tex/commands.c", set())
    pdf_group = {n for n in all_missing if n.startswith("pdf") and n in pdf}
    luatex_only = {
        n for n in all_missing if n in luatex - tex - etex - pdf - xetex
    }
    xetex_only = {
        n for n in all_missing if n in xetex - tex - etex - pdf and n not in luatex_only
    }
    rest = all_missing - pdf_group - luatex_only - xetex_only
    groups = [
        ("pdfTeX's PDF backend (M8)", pdf_group),
        ("XeTeX extras", xetex_only),
        ("LuaTeX extras", luatex_only),
        ("e-TeX and TeXXeT extras not scheduled", rest),
    ]
    out = [
        "# Primitives the reference sources define and the engine does not.",
        "# Regenerate with tools/check-primitives.py --bless; remove entries",
        "# by hand as they are implemented, so the list only shrinks.",
    ]
    for title, items in groups:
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
        write_baseline(found, missing)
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
