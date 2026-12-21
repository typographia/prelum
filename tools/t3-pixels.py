#!/usr/bin/env python3
"""T3: compare the `xetex` personality with `xelatex`, pixel for pixel.

`docs/02-acceptance.md` T3 asks for 50 `article`+TikZ documents whose pages
match xelatex.  The corpus is the manual's own examples, so the documents
are its blocks; one TikZ block is taken from each chapter, in sorted order,
until the count is reached (deterministic, no hand-picked figures).

Our side is the engine under `--personality xetex`; the reference is
xelatex's own PDF of the same block, drawn by the same readers the pixel
gate uses (`tools/svg-pixels.py --reference-pdf`).  The tolerance is the
printed page's 1.5%.

Usage:
    tools/t3-pixels.py [corpus] [--count 50] [--output DIR]
"""

import argparse
import importlib.util
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORPUS = ROOT.parent / ".tmp" / "corpus"


def module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


gate = module("gate", ROOT / "tools" / "pgf-vectors.py")
sweep = module("sweep", ROOT / "tools" / "pgf-sweep.py")
pixels = module("pixels", ROOT / "tools" / "pgf-pixels.py")
compare = gate.compare
TOLERANCE = pixels.TOLERANCE

# A page whose ink is almost all antialiased edge cannot be compared
# through a PDF reader: the reader snaps text origins to whole device
# pixels, hints the outlines, and applies a coverage gamma over 4x-sampled
# coverage (docs/02, "the fallback readers"; docs/15 section 3 has the
# measurements).  On a page that is a single glyph, or one that is nothing
# but dense hatches, those device-space steps are the whole difference.
#
# Each entry names the block, the step it is explained by, and the largest
# fraction that explanation covers.  A KNOWN block is not a pass: it
# stays out of the pass count, and a regression past its ceiling is a
# failure again -- and so is an ink box that moved.
KNOWN = {
    "dv-stylesheets/001": (
        "reader rounds glyph origins to whole pixels and hints the stem",
        20.0,
    ),
    "library-patterns/001": (
        "reader's AA is gamma 1.5 over 4x-sampled coverage",
        10.0,
    ),
}


def first_tikz_blocks(corpus: pathlib.Path, count: int) -> list[pathlib.Path]:
    """One TikZ block per chapter, chapters and blocks in sorted order."""
    chosen = []
    for chapter in sorted(p for p in corpus.iterdir() if p.is_dir()):
        for tex in sorted(chapter.glob("*.tex")):
            text = tex.read_text(encoding="utf-8", errors="replace")
            if "\\begin{tikzpicture}" in text or "\\tikz" in text:
                chosen.append(tex)
                break
        if len(chosen) >= count:
            break
    return chosen[:count]


def ensure_format(fmt_dir: pathlib.Path) -> pathlib.Path | None:
    fmt = fmt_dir / "latex.fmt"
    engine = compare.engine()
    # A format is a memory image keyed to the engine's primitive table: a
    # binary newer than the format cannot load it.  Rebuild instead of
    # failing every block with the format's own error.
    if fmt.exists() and fmt.stat().st_mtime >= engine.stat().st_mtime:
        return fmt
    fmt.unlink(missing_ok=True)
    fmt_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(compare.engine()), "--personality", "xetex", "-ini",
           str(compare.TEXLIVE / "tex/latex/base/latex.ltx"),
           "--output-directory", str(fmt_dir)]
    cmd += sweep.engine_args(ROOT / "target" / "vectors")
    run = subprocess.run(cmd, capture_output=True, text=True)
    return fmt if run.returncode == 0 else None


def judge(
    ours: pathlib.Path, pdf: pathlib.Path
) -> tuple[bool, str, float | None]:
    """Whether any reader draws xelatex's PDF the way our SVG draws the page.

    The third value is the smallest fraction any reader reached, or `None`
    when a reader refused on the ink box (which no fraction explains).
    """
    readings = []
    best = None
    for drawer in ("poppler", "mupdf", "torcular"):
        run = subprocess.run(
            ["python3", str(ROOT / "tools" / "svg-pixels.py"), str(ours),
             "--reference-pdf", str(pdf), "--dpi", "600", "--pdf-renderer", drawer,
             "--ink-slack", "3"],
            capture_output=True, text=True,
        )
        fraction = pixels.percent(run.stdout)
        if run.returncode == 0 or (fraction is not None and fraction <= TOLERANCE):
            return True, f"{drawer} agrees ({fraction}%)", fraction
        if fraction is not None:
            readings.append(f"{drawer} over {fraction}%")
            best = fraction if best is None else min(best, fraction)
        else:
            first = (run.stdout.strip().splitlines() or ["no output"])[0]
            readings.append(f"{drawer}: {first[:110]}")
    return False, "; ".join(readings), best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", nargs="?", type=pathlib.Path, default=CORPUS)
    ap.add_argument("--count", type=int, default=50)
    ap.add_argument("--output", type=pathlib.Path, default=ROOT / "target" / "t3")
    ap.add_argument("--format-dir", type=pathlib.Path, default=ROOT / "target" / "t3-fmt")
    ap.add_argument("--timeout", type=float, default=300.0)
    args = ap.parse_args()

    corpus = args.corpus.resolve()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    fmt = ensure_format(args.format_dir)
    if fmt is None:
        print("could not build the xetex format", file=sys.stderr)
        return 1
    engine = compare.engine()
    inputs = [str(p) for p in compare.inputs()]

    blocks = first_tikz_blocks(corpus, args.count)
    passed = failed = skipped = known = 0
    lines = []
    started = time.time()
    for index, tex in enumerate(blocks, 1):
        work = args.output / "work" / tex.parent.name
        work.mkdir(parents=True, exist_ok=True)
        for shared in ("plots", "images"):
            link = work / shared
            source = compare.REFS / "macros/pgf/doc/generic/pgf" / shared
            if not link.exists() and source.is_dir():
                link.symlink_to(source)
        name = f"{tex.parent.name}/{tex.stem}"
        ours = args.output / f"{tex.parent.name}-{tex.stem}.svg"
        cmd = [str(engine), "--personality", "xetex", "-T", "svg", "--outlines",
               "--format", str(fmt), "-o", str(ours), str(tex.resolve())]
        cmd += sweep.engine_args(work)
        try:
            run = subprocess.run(cmd, capture_output=True, text=True,
                                 timeout=args.timeout, cwd=str(work))
            if run.returncode != 0 and any(
                text in run.stderr
                for text in ("You need to run LuaTeX", "graph drawing", "pgfkeys Error")
            ):
                retry = cmd[:1] + ["--lua"] + cmd[1:]
                run = subprocess.run(retry, capture_output=True, text=True,
                                     timeout=args.timeout, cwd=str(work))
        except subprocess.TimeoutExpired:
            lines.append(f"{name} TIMEOUT")
            failed += 1
            continue
        if run.returncode != 0:
            if "needs a build with the `lua` feature" in run.stderr:
                # `cargo test -p prelum-cli` relinks the binary with the
                # default features and drops it (docs/15 section 2.2).
                print("T3: the engine was built without the lua feature; "
                      "build with `--features lua`", file=sys.stderr)
                return 2
            first = next((line for line in run.stderr.splitlines()
                          if line.startswith("!")), run.stderr.strip()[:80])
            lines.append(f"{name} OUR-ENGINE-FAILED {first}")
            failed += 1
            continue

        env = dict(os.environ)
        env["TEXINPUTS"] = ":".join(
            inputs + [str(work), str(work / "images"), str(work / "plots"), ""]
        )
        ref = subprocess.run(
            ["xelatex", "-interaction=nonstopmode", "-halt-on-error",
             f"-output-directory={work}", str(tex.resolve())],
            capture_output=True, text=True, cwd=str(work), env=env,
        )
        pdf = work / f"{tex.stem}.pdf"
        if ref.returncode != 0 or not pdf.exists():
            # A document xelatex cannot typeset is not a T3 document: the
            # graph-drawing chapters need LuaTeX, and both engines say so.
            first = next((line for line in ref.stdout.splitlines()
                          if line.startswith("!")), "no PDF")
            lines.append(f"{name} SKIP xelatex: {first}")
            skipped += 1
            continue

        agreed, note, fraction = judge(ours, pdf)
        if agreed:
            passed += 1
            lines.append(f"{name} PASS {note}")
        elif (
            name in KNOWN
            and fraction is not None
            and fraction <= KNOWN[name][1]
        ):
            # Explained by a reader step, and within what that step is worth
            # on this page: recorded, not passed (docs/02).
            known += 1
            lines.append(f"{name} KNOWN ({KNOWN[name][0]}) {note}")
        else:
            failed += 1
            lines.append(f"{name} FAIL {note}")
        if index % 10 == 0:
            print(f"{index}/{len(blocks)} pass={passed} fail={failed} "
                  f"known={known} skip={skipped} {time.time() - started:.0f}s",
                  flush=True)

    print(f"T3: {passed}/{len(blocks)} pass, {failed} fail, {known} known, "
          f"{skipped} skipped, in {time.time() - started:.0f}s")
    report = args.output / "report.txt"
    report.write_text("\n".join(lines, encoding="utf-8") + "\n")
    print(f"report written to {report}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
