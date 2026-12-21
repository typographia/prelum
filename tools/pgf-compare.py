#!/usr/bin/env python3
"""Run the pgf corpus through Prelum and pdflatex, and compare the DVI.

The comparison is the article gate's: `dvitype` prints one line per command,
the byte offset and the font numbers are dropped (they depend on the
preamble's length and on the order a format allocates fonts), and the two
lists must be identical.

    tools/pgf-compare.py CORPUS_DIR [--count N] [--chapter NAME]

CORPUS_DIR is what `tools/pgf-corpus.py --out` wrote.  The exit status is the
number of failures, capped at 100, so a shell can stop on it.
"""

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"
TEXLIVE = pathlib.Path("/usr/share/texlive/texmf-dist")

INPUTS = [
    # The graph drawing library keeps its TeX half in `graphdrawing/tex`,
    # one level below the tree the other pgf libraries live in.
    "tex/generic/pgf/graphdrawing/tex",
    "tex/latex/base",
    "tex/latex/l3kernel",
    "tex/latex/l3backend",
    "tex/generic/unicode-data",
    "tex/generic/hyphen",
    "tex/latex/graphics",
    "tex/latex/graphics-cfg",
    "tex/latex/graphics-def",
    "tex/latex/xcolor",
    "tex/latex/amsmath",
    "tex/latex/amsfonts",
    "tex/latex/psnfss",
    # `\usetikzlibrary{external}` asks for pdftexcmds, which LaTeX finds
    # through kpathsea and this engine only finds if the tree is named.
    # The rest is what pdftexcmds itself asks for.
    "tex/generic/pdftexcmds",
    "tex/generic/infwarerr",
    "tex/generic/ltxcmds",
    "tex/generic/etexcmds",
    "tex/generic/iftex",
    "tex/latex/kvoptions",
    "tex/latex/kvsetkeys",
    "tex/latex/fp",
    # `pgf.revision.tex` lives at the root of the tree, and without it
    # `pgf.sty` falls back to `\pgfversion 0.0`.
    "tex/generic/pgf",
    "tex/generic/pgf/utilities",
    "tex/generic/pgf/math",
    "tex/generic/pgf/systemlayer",
    "tex/generic/pgf/basiclayer",
    "tex/generic/pgf/frontendlayer",
    "tex/generic/pgf/frontendlayer/tikz",
    "tex/generic/pgf/frontendlayer/tikz/libraries",
    "tex/generic/pgf/frontendlayer/tikz/libraries/graphs",
    "tex/generic/pgf/modules",
    "tex/generic/pgf/libraries",
    "tex/generic/pgf/libraries/shapes",
    "tex/generic/pgf/libraries/decorations",
    "tex/generic/pgf/libraries/datavisualization",
    "tex/latex/pgf/frontendlayer",
    "tex/latex/pgf/basiclayer",
    "tex/latex/pgf/systemlayer",
    "tex/latex/pgf/utilities",
    "tex/latex/pgf/math",
    "tex/latex/pgf/compatibility",
    "tex/latex/xcolor",
    "tex/latex/tools",
    # dvips's prologue: a `ps:` program is written against the names in
    # `tex.pro`, and the scene runs it before it draws a page.
    "dvips/base",
]
FONTS = [
    "fonts/tfm/public/cm",
    "fonts/tfm/public/latex-fonts",
    "fonts/tfm/jknappen/ec",
    "fonts/tfm/public/amsfonts/cmextra",
    "fonts/tfm/public/amsfonts/symbols",
    # The base-35 PostScript families: ptmb8t and friends are what
    # `\fontfamily{ptm}` asks for, and a chapter that fades text in Times
    # silently falls back to cmr10 without them.
    "fonts/tfm/adobe",
    "fonts/tfm/public/lm",
]


def engine() -> pathlib.Path:
    for profile in ("release", "debug"):
        p = ROOT / "target" / profile / "prelum"
        if p.exists():
            return p
    sys.exit("build the CLI first: cargo build -p prelum-cli")


def ensure_format(fmt: pathlib.Path) -> None:
    """Build the format when it is missing or older than the engine.

    A format is a memory image keyed to the engine's primitive table, so an
    engine that gained or lost one refuses an older format by hash.  Every
    document then fails to load, which reads like a corpus regression; the
    two-line fix is this rebuild.
    """
    built = engine()
    if fmt.exists() and fmt.stat().st_mtime >= built.stat().st_mtime:
        return
    print(f"building {fmt} (older than {built.name})", flush=True)
    fmt.parent.mkdir(parents=True, exist_ok=True)
    # Build in a directory of this process's own and move the result into
    # place: two runs of the tool at once would otherwise write the same
    # `latex.fmt`, and a reader can catch it half-written.
    work = fmt.parent / f".build-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        run = subprocess.run(
            [
                str(built),
                "-ini",
                str(TEXLIVE / "tex/latex/base/latex.ltx"),
                "--output-directory",
                str(work),
            ]
            + dirs("--input-dir")
            + dirs("--font-dir"),
            capture_output=True,
            text=True,
            errors="replace",
        )
        written = work / "latex.fmt"
        if run.returncode != 0 or not written.exists():
            sys.exit("the format does not build: " + run.stderr.strip())
        written.replace(fmt)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def inputs() -> list[pathlib.Path]:
    r"""The TeX input trees, in search order.

    The corpus is extracted from the manual that ships with the pgf checkout
    in `refs/`, and that checkout is newer than the release in TeX Live: it
    documents `\pgfkeysifempty`, which the installed `pgfkeys.code.tex`
    does not define at all.  A block that uses one of those macros is not a
    document no engine can set -- it is a document this engine has not been
    given.  So the checkout's trees come first and the release fills in what
    the checkout does not carry (its `pgf.revision.tex`, for one).

    pgf keeps several libraries one level down -- `circuits`, `graphs`,
    `datavisualization`, the math helpers -- so each tree's immediate
    subdirectories are listed too.
    """
    out: list[pathlib.Path] = []
    for d in INPUTS:
        for base in (REFS / "macros/pgf", TEXLIVE):
            root = base / d
            if root.is_dir():
                out.append(root)
                out += [sub for sub in sorted(root.iterdir()) if sub.is_dir()]
    # A repeated directory costs a search and nothing else, but it makes the
    # list unreadable in an error message; keep the first occurrence.
    seen: set[str] = set()
    unique = []
    for path in out:
        if str(path) not in seen:
            seen.add(str(path))
            unique.append(path)
    return unique


def dirs(flags: str) -> list[str]:
    """The `--input-dir`/`--font-dir` arguments for the engine."""
    out = []
    if flags == "--input-dir":
        for path in inputs():
            out += [flags, str(path)]
        return out
    for d in FONTS:
        root = TEXLIVE / d
        out += [flags, str(root)]
        for sub in sorted(root.iterdir()) if root.is_dir() else []:
            if sub.is_dir():
                out += [flags, str(sub)]
    return out


def commands(dvi: pathlib.Path) -> list[str]:
    run = subprocess.run(
        ["dvitype", str(dvi)], capture_output=True, text=True, errors="replace"
    )
    # `dvitype` has a stack of 100 boxes and says so when a page nests
    # deeper.  Both engines hit that on the same pages (the datavisualization
    # chapters), so the commands up to the limit are compared and the limit
    # itself is part of the list.
    truncated = "capacity exceeded" in run.stdout
    if run.returncode != 0 and not truncated:
        return []
    out = []
    for line in run.stdout.splitlines():
        if not re.match(r"^\d+: ", line):
            continue
        line = line.split(": ", 1)[1]
        line = re.sub(r"^fntdef\d+ \d+: ", "fntdef: ", line)
        line = re.sub(r"^fntnum\d+ ", "fntnum ", line)
        line = re.sub(r"^Font \d+:", "Font:", line)
        line = re.sub(r"Postamble starts at byte \d+", "Postamble", line)
        if line.startswith("'"):
            continue
        out.append(line)
    if truncated:
        out.append("<dvitype stack exceeded>")
    return out


REFERENCE = "reference cannot build it"


def one(tex: pathlib.Path, fmt: pathlib.Path, work: pathlib.Path) -> str | None:
    """None when the two DVIs agree, else what differs.

    Each engine runs in a directory of its own with the document under the
    same name, so ``\\jobname`` -- and any file pgf names after it -- is the
    same on both sides.  The manual's data directories are linked in, because
    some examples read ``plots/*.table`` by relative name.
    """
    manual = REFS / "macros/pgf/doc/generic/pgf"
    sides = {}
    for side in ("ours", "ref"):
        d = work / side
        d.mkdir(parents=True, exist_ok=True)
        copy = d / tex.name
        copy.write_text(tex.read_text(encoding="utf-8"))
        for shared in ("plots", "images"):
            link = d / shared
            if not link.exists() and (manual / shared).is_dir():
                link.symlink_to(manual / shared)
        sides[side] = (d, copy)
    ours_dir, ours_copy = sides["ours"]
    ref_dir, ref_copy = sides["ref"]

    ours = subprocess.run(
        [str(engine()), str(ours_copy), "-T", "dvi", "--output-directory",
         str(ours_dir), "--format", str(fmt)]
        + dirs("--input-dir") + dirs("--font-dir"),
        cwd=ours_dir, capture_output=True, text=True, errors="replace",
    )
    # A diagnostic does not mean the page is wrong -- TeX recovers from
    # most of them -- so a file that was written is compared.  A run that
    # died before shipping has nothing to compare, and its message is the
    # report.
    if not (ours_dir / (ours_copy.stem + ".dvi")).exists():
        return "port failed: " + (ours.stderr.strip().splitlines() or ["?"])[0]
    theirs = subprocess.run(
        ["pdflatex", "-interaction=batchmode", "-output-format=dvi", str(ref_copy)],
        cwd=ref_dir, capture_output=True, text=True, errors="replace",
    )
    if theirs.returncode != 0:
        return REFERENCE
    a = commands(ours_dir / (ours_copy.stem + ".dvi"))
    b = commands(ref_dir / (ref_copy.stem + ".dvi"))
    if not a:
        return "no page"
    if len(a) != len(b):
        return f"{len(a)} commands against {len(b)}"
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return f"command {i}: {x!r} != {y!r}"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus")
    ap.add_argument("--format", default="/tmp/prelum-latex.fmt")
    ap.add_argument("--count", type=int, default=0)
    ap.add_argument("--chapter", default="")
    ap.add_argument("--failures", type=int, default=10)
    args = ap.parse_args()

    fmt = pathlib.Path(args.format)
    ensure_format(fmt)
    corpus = pathlib.Path(args.corpus)
    work = pathlib.Path("/tmp/prelum-corpus-work")
    work.mkdir(exist_ok=True)
    files = sorted(corpus.rglob("*.tex"))
    if args.chapter:
        files = [f for f in files if f.parent.name == args.chapter]
    if args.count:
        files = files[: args.count]

    passed = 0
    unbuildable = 0
    failures: list[tuple[str, str]] = []
    for n, tex in enumerate(files, 1):
        why = one(tex, fmt, work)
        if why is None:
            passed += 1
        elif why == REFERENCE:
            unbuildable += 1
        else:
            failures.append((str(tex.relative_to(corpus)), why))
        if n % 10 == 0:
            print(f"{n}/{len(files)}: {passed} pass", flush=True)
    ran = len(files) - unbuildable
    print(f"\n{passed}/{ran} pass ({unbuildable} the reference cannot build)")
    for name, why in failures[: args.failures]:
        print(f"  {name}: {why}")
    return min(len(failures), 100)


if __name__ == "__main__":
    sys.exit(main())
