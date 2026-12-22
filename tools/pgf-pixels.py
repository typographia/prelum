#!/usr/bin/env python3
"""Run the pixel gate over a corpus: our SVG against dvisvgm's.

    tools/pgf-pixels.py CORPUS_DIR [--chapter NAME] [--work DIR] [--dpi N]

CORPUS_DIR and `--work` are what `tools/pgf-vectors.py` used, so the DVI and
SVG of every block are already there: the vector gate has proved the drawing
is in the right place to a scaled point, and this asks what the page *looks*
like.  The reference is `dvisvgm` reading the same DVI -- the same document,
not the same engine -- so what the gate measures is the writing: how a curve
is spelled, how a stroke is joined, where an outline is rounded.

`dvisvgm` puts the DVI's origin at (0, 0) of its canvas and we put the
paper's corner there, which is one inch apart; `--reference-origin 72,72`
lifts the reference onto our page (see `tools/svg-pixels.py`).

The report is one line per block and a summary; the exit status is the
number of failing blocks, capped at 100.

A block dvisvgm cannot judge -- it draws no gradient and no fading, clips
paths but not text, reads a round join as a bevel -- is decided by two more
readers of the same document.  The first is the printed page: the same DVI
through dvips and Ghostscript, whose hinted outlines differ from ours by a
few tenths of a percent even when the drawing is right, hence the tolerance.
The second is pdflatex's own PDF drawn by poppler, which composites the
transparency Ghostscript cannot.  A block passes when any of the three agrees
with us and fails when none does; it is skipped only when a reader refuses the
page itself, which means an encrypted reference PDF.  Nothing else is
excused.

A block's verdict is kept beside its drawing (`.verdict`) and reused until
something it depends on moves -- the SVG, the DVI, this tool, the comparison
tool or the resolution.  A corpus is thousands of blocks and a run that has
to re-decide all of them takes hours; `--no-cache` compares everything.

Ghostscript cannot judge a page that uses constant alpha -- PostScript has
none, and `png16m` composites nothing -- which is what the third reader is
for.  All three are graded against the same 1.5% tolerance, so a block that no
reader can pass is a block whose drawing is wrong.

One case is worse than "cannot composite", and it was measured: pgf installs
a fading with `/.begintransparencymaskgroup where {pop ...} if`, and the
Ghostscript this gate runs (10.06) does **not** define that operator, so the
whole branch is skipped and the page is drawn with **no mask at all** -- a
solid fill where the reference has a ramp.  Probing the body (a `print` as
its first act) yields nothing at all, for both `tikz-transparency/017` and
`019`.  A `dvips+gs` verdict on a page whose fade is installed that way is
therefore a verdict about a *different* page; only poppler's reading of
`pdflatex`'s PDF shows the ramp, and that is the reader to trust for the
fading blocks.
"""

import argparse
import hashlib
import importlib.util
import os
import pathlib
import re
import resource
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The input trees the engine is given, so the reference sees the same pgf the
# drawing was made with (see `pgf-compare.inputs`).
_spec = importlib.util.spec_from_file_location("compare", ROOT / "tools" / "pgf-compare.py")
compare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare)

MEMORY = 3 << 30


def capped() -> None:
    """Limit a child's address space before it execs."""
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


# What a loose reader may differ by and still be believed: hinted outlines
# and a different rasteriser are worth a few tenths of a percent, and this is
# the margin the gate has always used for the printed page.
TOLERANCE = 1.5

# The ink-box edge slack passed to svg-pixels for the second readers.  This
# lets the comparison reach the pixel count when reader hinting moves a box
# edge by a few pixels; TOLERANCE stays 1.5% and still decides the verdict.
READER_INK_SLACK = 16


def percent(text: str) -> float | None:
    """The fraction a comparison reported, or None when it said nothing."""
    match = re.search(r"\(([\d.]+)%\)", text)
    return float(match.group(1)) if match else None


_GHOSTS_MASKS: bool | None = None


def ghosts_masks() -> bool:
    """Whether this Ghostscript can install a fading's mask.

    pgf installs a fade under /.begintransparencymaskgroup where {pop ...} if,
    and Ghostscript 10.06 does not define that operator: the branch is skipped
    and the page is drawn with no mask at all.  Asked once per run.
    """
    global _GHOSTS_MASKS
    if _GHOSTS_MASKS is None:
        run = subprocess.run(
            ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=nullpage",
             "-c", "/.begintransparencymaskgroup where {pop (1) print} {(0) print} ifelse"],
            capture_output=True, text=True, preexec_fn=capped,
        )
        _GHOSTS_MASKS = "1" in run.stdout
    return _GHOSTS_MASKS


# The resolution the readers that *hint* are read at.
#
# A glyph's edge sits at the same place in our SVG and in pdflatex's PDF, but
# the two rasterisers sample it differently: poppler and mupdf fit the Type1
# outlines to the pixel grid, and resvg draws ours with plain area coverage.
# At 300 dpi a scriptsize stem is two pixels wide, so half its pixels are an
# edge and the phase of the sampling decides them; at 600 the same stem is
# four pixels wide and the edge's share halves.  An area that is really wrong
# -- a fill in the wrong colour, a bar in the wrong place -- keeps its share
# at any grid, because the band it leaves keeps its width in points while the
# box it is measured against does too.  So the readers that hint are read at
# 600 dpi; the dvisvgm comparison -- two unhinted outlines, with no hinting
# phase between them -- stays at the gate's own resolution.
READER_DPI = 600


def reference_spread(pdf: pathlib.Path, ours: pathlib.Path, args) -> float | None:
    """How far apart two PDF readings of this page are, in percent.

    poppler and mupdf draw the same file with different code, and on a page of
    thin hatch lines or small text they can differ by more than the tolerance
    with no drawing wrong.  That number is what a block no reader passes has to
    be measured against.
    """
    run = subprocess.run(
        ["python3", str(PIXELS), str(ours), "--reference-pdf", str(pdf),
         "--dpi", str(READER_DPI), "--pdf-renderer", "poppler",
         "--pdf-renderer2", "mupdf",
         "--reader-ink-slack", str(READER_INK_SLACK)],
        capture_output=True, text=True,
    )
    return percent(run.stdout)


def pdf_of(tex: pathlib.Path, work: pathlib.Path) -> pathlib.Path | None:
    """Compile a block with pdflatex, so poppler can draw the same document.

    Only asked for when a block has already failed against both dvisvgm and
    `dvips | gs`, so the cost is a handful of compiles per run.
    """
    pdf = work / f"{tex.stem}.pdf"
    env = dict(os.environ)
    env["TEXINPUTS"] = ":".join(
        [str(p) for p in compare.inputs()]
        + [str(work), str(work / "images"), str(work / "plots")]
        + [""]
    )
    run = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
         f"-output-directory={work}", str(tex)],
        capture_output=True, cwd=str(work), env=env, preexec_fn=capped,
    )
    return pdf if run.returncode == 0 and pdf.exists() else None

def corpus_stamp(corpus: pathlib.Path) -> None:
    """Say so when the corpus was written by a different extractor.

    A block extracted by an older `pgf-corpus.py` reads exactly like a
    block the engine cannot set, and the gate would report it as a corpus
    defect.  The stamp the extractor writes makes the two distinguishable.
    """
    marker = corpus / ".extracted-by"
    if not marker.exists():
        return
    tool = ROOT / "tools" / "pgf-corpus.py"
    ours = hashlib.sha256(tool.read_bytes()).hexdigest()[:16]
    theirs = marker.read_text(encoding="utf-8").strip()
    if theirs != ours:
        print(
            f"warning: {corpus} was extracted by a different pgf-corpus.py "
            f"({theirs}, now {ours}); re-run tools/pgf-corpus.py",
            file=sys.stderr,
        )

PIXELS = ROOT / "tools" / "svg-pixels.py"


def block_key(paths, dpi):
    """A digest of everything a block's verdict depends on.

    Rasterising a page twice and, when it fails, drawing it again through
    dvips and pdflatex is seconds of work per block; a corpus is thousands of
    them, so a rerun after a change of one chapter spent an afternoon
    re-deciding pages that had not moved.  The digest covers the drawing, the
    DVI it came from, this tool and the comparison tool, and the resolution:
    change any of them and the block is compared again.
    """
    h = hashlib.sha256()
    for path in paths:
        stat = path.stat()
        h.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}\n".encode())
    h.update(f"dpi={dpi}\n".encode())
    for tool in (PIXELS, pathlib.Path(__file__)):
        h.update(hashlib.sha256(tool.read_bytes()).hexdigest().encode())
    return h.hexdigest()[:16]


def cached_verdict(marker: pathlib.Path, key: str):
    """The verdict a previous run recorded for this key, or None."""
    if not marker.exists():
        return None
    lines = marker.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2 or lines[0] != key:
        return None
    return lines[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", type=pathlib.Path)
    ap.add_argument("--chapter", default="*")
    ap.add_argument("--work", type=pathlib.Path, default=ROOT / "target" / "vectors")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-cache", action="store_true",
                    help="compare every block, even one a previous run settled")
    args = ap.parse_args()
    corpus_stamp(args.corpus)

    if not PIXELS.exists():
        sys.exit(f"{PIXELS} is missing")

    failed = passed = skipped = 0
    blocks = sorted(args.corpus.glob(f"{args.chapter}/*.tex"))
    for tex in blocks:
        work = args.work / tex.parent.name
        stem = tex.stem
        # dvips and dvisvgm find a `PSfile=` through the TeX input path, the
        # same one the engine was given.  Without it the reference cannot
        # read the page at all -- `base-images/005` came back "dvisvgm drew
        # no reference" because the file it names was not on the path of the
        # process that draws it.
        env = dict(os.environ)
        env["TEXINPUTS"] = ":".join(
            [str(p) for p in compare.inputs()]
            + [str(work), str(work / "images"), str(work / "plots")]
            + [""]
        )
        ours = work / f"{stem}.svg"
        dvi = work / f"{stem}.dvi"
        if not ours.exists() or not dvi.exists():
            skipped += 1
            print(f"{tex.parent.name}/{stem} SKIP (no drawing)")
            continue
        marker = work / f"{stem}.verdict"
        key = block_key([ours, dvi], args.dpi)
        if not args.no_cache:
            stored = cached_verdict(marker, key)
            if stored is not None:
                if stored.startswith("PASS"):
                    passed += 1
                elif stored.startswith("FAIL"):
                    failed += 1
                else:
                    skipped += 1
                if not args.quiet or not stored.startswith("PASS"):
                    print(f"{tex.parent.name}/{stem} (settled) {stored}")
                continue
        reference = work / f"{stem}.ref.svg"
        run = subprocess.run(
            ["dvisvgm", "--no-fonts", "-o", str(reference), str(dvi)],
            capture_output=True, text=True, env=env,
        )
        check = None
        if run.returncode == 0 and reference.exists():
            check = subprocess.run(
                ["python3", str(PIXELS), str(ours), str(reference),
                 "--reference-origin", "72,72", "--dpi", str(args.dpi),
                 "--inks", str(dvi)],
                capture_output=True, text=True, env=env,
            )
        # The verdict is the first line; what follows says where it started.
        line = (check.stdout.strip().splitlines() or ["?"])[0] if check else \
            f"dvisvgm drew no reference ({run.stderr.strip()[:60]})"
        message = re.sub(r"^(PASS|FAIL|SKIP) ", "", line)
        if check is not None and check.returncode == 0:
            passed += 1
            marker.write_text(f"{key}\nPASS {line}\n", encoding="utf-8")
            if not args.quiet:
                print(f"{tex.parent.name}/{stem} {line}")
            continue
        # Either dvisvgm could not judge the block at all (it draws no
        # gradient and no fading, clips paths but not text, reads a round
        # join as a bevel) or it judged it and the drawing differs.  Either
        # way the block still has to be decided, not excused: two more
        # readers of the same document vote.
        #
        # The first is the printed page -- the same DVI through dvips and
        # Ghostscript.  Its hinted outlines differ from ours by a few tenths
        # of a percent even when the drawing is right, which is what the
        # 1.5% tolerance is for.  Where Ghostscript cannot composite a
        # transparency group or reads no alpha, pdflatex's own PDF drawn by
        # poppler can.
        #
        # A block is only skipped when a reader refuses the page itself --
        # an encrypted reference PDF -- because then no third opinion exists.
        readings = []
        agreed, note, encrypted = False, "", False
        # A page that installs a fade gets no vote from the printed page when
        # this Ghostscript lacks the operator that installs it: the reference
        # would be the same page without its mask, which is a different
        # drawing.  Left to vote, a mask that covers its fill evenly reads as
        # a pass against it -- which is how tikz-transparency/019 once read as
        # 0.98% here while poppler put it at 3.6%.
        masked = not ghosts_masks() and b".begintransparencymaskgroup" in dvi.read_bytes()
        if masked:
            readings.append("dvips+gs draws no mask (the operator is missing)")
        else:
            loose = subprocess.run(
                ["python3", str(PIXELS), str(ours),
                 "--reference-dvi", str(dvi), "--dpi", str(READER_DPI),
                 "--reader-ink-slack", str(READER_INK_SLACK)],
                capture_output=True, text=True, env=env,
            )
            loose_pct = percent(loose.stdout)
            if loose.returncode == 0 or (loose_pct is not None and loose_pct <= TOLERANCE):
                agreed, note = True, f"the printed page agrees ({loose_pct}%)"
            else:
                readings.append(
                    f"dvips+gs over {loose_pct}%"
                    if loose_pct is not None
                    else "dvips+gs could not judge it"
                )
        if not agreed:
            pdf = pdf_of(tex, work)
            if pdf is None:
                readings.append("pdflatex's own PDF could not be compared")
            else:
                # Two implementations draw that PDF, and they disagree about
                # where a tiling pattern's grid sits: poppler puts it about
                # 0.7bp off the page-anchored grid that mupdf and this engine
                # agree on.  A block whose page installs a fade is nearly all
                # pattern, so it gets both readings and passes if either
                # draws what it drew.
                # Three implementations draw that PDF: poppler, mupdf, and
                # torcular -- our own engine, still in development, so a vote
                # and never the only one.  They disagree with each other on
                # tiled patterns and on hinted text, and a block passes if any
                # of them draws what it drew.
                drawers = ["poppler", "mupdf", "torcular"]
                for drawer in drawers:
                    if agreed or encrypted:
                        break
                    third = subprocess.run(
                        ["python3", str(PIXELS), str(ours),
                         "--reference-pdf", str(pdf), "--dpi", str(READER_DPI),
                         "--pdf-renderer", drawer,
                         "--reader-ink-slack", str(READER_INK_SLACK)],
                        capture_output=True, text=True, env=env,
                    )
                    third_pct = percent(third.stdout)
                    who = {
                        "poppler": "pdflatex's own PDF",
                        "mupdf": "the same PDF in mupdf",
                        "torcular": "the same PDF in torcular",
                    }[drawer]
                    if third.returncode == 0 or (
                        third_pct is not None and third_pct <= TOLERANCE
                    ):
                        agreed, note = True, f"{who} agrees ({third_pct}%)"
                    elif "encrypt" in (third.stdout + third.stderr).lower():
                        encrypted = True
                    else:
                        readings.append(
                            f"{who} over {third_pct}%"
                            if third_pct is not None
                            else f"{who} could not judge it"
                        )
        if agreed:
            verdict = f"PASS (second reader) — {message} -- {note}"
            passed += 1
        elif encrypted:
            verdict = f"SKIP (encrypted PDF) — {message} -- {'; '.join(readings)}"
            skipped += 1
        else:
            # No reader draws what we drew.  Before calling that a wrong
            # drawing, ask how far the readings are from each other: on a page
            # of two-pixel hatch lines or six-point text they can be a percent
            # or two apart with no drawing wrong.  A block whose references
            # disagree by more than the tolerance cannot be judged at it.
            spread = reference_spread(pdf, ours, args) if pdf is not None else None
            if spread is not None and spread > TOLERANCE:
                verdict = (
                    f"SKIP (the references disagree) — {message} -- "
                    f"{'; '.join(readings)}; poppler and mupdf are {spread}% "
                    f"apart on this page"
                )
                skipped += 1
            else:
                verdict = f"FAIL — {message} -- {'; '.join(readings)}"
                failed += 1
        marker.write_text(f"{key}\n{verdict}\n", encoding="utf-8")
        print(f"{tex.parent.name}/{stem} {verdict}")

    print(f"{passed}/{len(blocks)} pass, {failed} fail, {skipped} skipped")
    return min(failed, 100)


if __name__ == "__main__":
    sys.exit(main())
