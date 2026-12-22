#!/usr/bin/env python3
"""Run the vector gate over a corpus: every block's SVG against its DVI.

    tools/pgf-vectors.py CORPUS_DIR [--chapter NAME] [--work DIR]

A block that only LuaTeX can set is run with `--personality luatex --lua`,
against a luatex format built beside the pdftex one, so the engine has to be
built with the `lua` feature: `cargo build --release -p prelum-cli --features
lua`.  The verdict that says so is written by the pass that classified the
block, so a corpus takes two runs to settle.

CORPUS_DIR is what `tools/pgf-corpus.py --out` wrote.  Each block is set
twice -- once to DVI, once to SVG -- and `tools/svg-dvi.py` checks that
every glyph of the SVG sits where the DVI puts it, to within a scaled
point.  Nothing is rasterised, so the answer does not depend on a renderer
or on a page size, and a block that fails is a block whose drawing is in
the wrong place.

The report is one line per block and a summary; the exit status is the
number of blocks that failed, capped at 100.
"""

import argparse
import hashlib
import importlib.util
import os
import pathlib
import resource
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

def cached_verdict(marker: pathlib.Path, corpus: pathlib.Path) -> str | None:
    """The verdict a previous run recorded for this block, if it is ours.

    The work directory is keyed by chapter and block name, not by the
    corpus, so a run over another corpus with the same chapter names
    writes its verdicts into the same place.  A marker written for a
    different corpus is ignored: measuring one corpus against another's
    classification reports a block as "ours to fix" on the evidence of a
    document we are not compiling.  Markers from before the path was
    recorded carry one line and are trusted as they stand.
    """
    if not marker.exists():
        return None
    lines = marker.read_text(encoding="utf-8").splitlines()
    if not lines:
        return None
    if len(lines) > 1 and lines[1].strip() != str(corpus.resolve()):
        return None
    return lines[0].strip()


def shared_dirs(work: pathlib.Path) -> list[str]:
    r"""The work directory's links to the manual's images and data files.

    pgf finds an image with `\IfFileExists`, which searches the TeX input
    path and ignores `\graphicspath`.  The manual's own document sits in a
    directory whose `images/` holds the files, so a bare name like
    `brave-gnu-world-logo` resolves by being in the current directory; the
    work directory carries the same link and it has to be on the search path
    of both engines.
    """
    return [
        str(work / name) for name in ("images", "plots") if (work / name).is_dir()
    ]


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

TEXLIVE = pathlib.Path("/usr/share/texlive/texmf-dist")
# What the distribution installs itself -- cm-super, for one -- lands in its
# own tree, so both are searched.
DEBIAN = pathlib.Path("/usr/share/texmf")

# The SVG target draws glyphs from the font *programs*, which live apart
# from the metrics the engine reads.
TYPE1 = [
    "fonts/type1/public/amsfonts/cm",
    "fonts/type1/public/amsfonts/cmextra",
    "fonts/type1/public/amsfonts/symbols",
    "fonts/type1/public/cm",
    "fonts/type1/public/lm",
    "fonts/type1/urw/times",
    "fonts/type1/urw/helvetic",
    "fonts/type1/urw/palatino",
    "fonts/type1/urw/bookman",
    "fonts/type1/urw/ncntrsbk",
    "fonts/type1/urw/zapfding",
    # The T1-encoded EC fonts, which the manual uses for \fontencoding{T1}.
    "fonts/type1/public/cm-super",
]

# A virtual font's `.vf` lives apart from both its metric and its base
# program: `ptmb8t` is `fonts/vf/adobe/times`, while the outlines it draws
# with are `fonts/type1/urw/times`.
VF = [
    "fonts/vf/adobe/times",
    "fonts/vf/adobe/helvetic",
    "fonts/vf/adobe/palatino",
    "fonts/vf/adobe/bookman",
    "fonts/vf/adobe/ncntrsbk",
    "fonts/vf/adobe/zapfchan",
    "fonts/vf/adobe/avantgar",
    "fonts/vf/adobe/courier",
    "fonts/vf/adobe/utopia",
    "fonts/vf/urw35vf",
]

# A map line names the encoding its program is re-encoded with, and dvips
# finds it in the `enc` tree: `ptmb8r` is `8r.enc`, without which the
# program's own `StandardEncoding` names no TeX glyph at all.
ENC = ["fonts/enc/dvips/base"]
COMPARE = ROOT / "tools" / "pgf-compare.py"

# A block that loops must not take the machine with it.  Each child gets an
# address-space limit of its own, so the worst a bad document can do is fail
# its own block with an allocation error.
MEMORY = 2 << 30


def capped() -> None:
    """Limit the child's address space before it execs."""
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))

spec = importlib.util.spec_from_file_location("compare", COMPARE)
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)


def ensure_luatex_format(fmt: pathlib.Path) -> None:
    """Build the LuaTeX format when it is missing or older than the engine.

    A format names the personality that wrote it, so the pdfTeX image cannot
    serve a LuaTeX run; `--personality luatex --lua` needs its own format.
    """
    built = compare.engine()
    if fmt.exists() and fmt.stat().st_mtime >= built.stat().st_mtime:
        return
    print(f"building {fmt} (older than {built.name})", flush=True)
    fmt.parent.mkdir(parents=True, exist_ok=True)
    work = fmt.parent / f".build-luatex-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        args = [
            str(built),
            "--personality", "luatex",
            "--lua",
            "-ini",
            str(TEXLIVE / "tex/latex/base/latex.ltx"),
            "--output-directory", str(work),
            "--jobname", "latex-luatex",
        ] + compare.dirs("--input-dir") + compare.dirs("--font-dir")
        # The system LaTeX kernel inputs `glyphtounicode`, which lives a
        # level beside the other generic trees this corpus searches.
        for extra in (
            TEXLIVE / "tex/generic/pdftex",
            compare.REFS / "macros/latex2e/support",
        ):
            if extra.is_dir():
                args += ["--input-dir", str(extra)]
        run = subprocess.run(args, capture_output=True, text=True, errors="replace")
        written = work / "latex-luatex.fmt"
        if run.returncode != 0 or not written.exists():
            sys.exit("the luatex format does not build: " + run.stderr.strip())
        written.replace(fmt)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", type=pathlib.Path)
    ap.add_argument("--chapter", default="*")
    ap.add_argument("--work", type=pathlib.Path, default=ROOT / "target" / "vectors")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    corpus_stamp(args.corpus)

    engine = compare.engine()
    fmt = ROOT / "target" / "latex.fmt"
    compare.ensure_format(fmt)
    luatex_fmt = ROOT / "target" / "latex-luatex.fmt"
    luatex_ready = False
    dirs = compare.dirs("--input-dir") + compare.dirs("--font-dir")
    for program in TYPE1 + VF:
        for root in (TEXLIVE, DEBIAN):
            if (root / program).is_dir():
                dirs += ["--font-dir", str(root / program)]
    for trees in ENC:
        for root in (TEXLIVE, DEBIAN):
            if (root / trees).is_dir():
                dirs += ["--encoding-dir", str(root / trees)]
    # cm-super keeps its encodings in a tree of its own name.
    for root in (TEXLIVE, DEBIAN):
        extra = root / "fonts/enc/dvips/cm-super"
        if extra.is_dir():
            dirs += ["--encoding-dir", str(extra)]
    # The generated map is where a metric name finds its program --
    # `ptmb8r` is `utmb8a.pfb`, for one -- and `updmap` writes it outside
    # the texmf tree.
    for mapping in (
        "/var/lib/texmf/fonts/map/pdftex/updmap/pdftex.map",
        str(TEXLIVE / "fonts/map/dvips/tetex/psfonts.map"),
    ):
        if pathlib.Path(mapping).exists():
            dirs += ["--map-file", mapping]
            break


    failed = 0
    passed = skipped = 0
    worst = 0.0
    blocks = sorted(args.corpus.glob(f"{args.chapter}/*.tex"))
    for n, tex in enumerate(blocks, 1):
        work = args.work / tex.parent.name
        work.mkdir(parents=True, exist_ok=True)
        # Some blocks read a data file or an image by relative name
        # (`plots/pgfmanual-sine.table`, `images/brave-gnu-world-logo`), and
        # a block that cannot find one fails on both engines, which reads as
        # the corpus's fault rather than a missing link.
        for shared in ("plots", "images"):
            link = work / shared
            source = compare.REFS / "macros/pgf/doc/generic/pgf" / shared
            if not link.exists() and source.is_dir():
                link.symlink_to(source)
        stem = tex.stem
        dvi = work / f"{stem}.dvi"
        svg = work / f"{stem}.svg"
        made = True
        # A file left behind by a failed run is newer than the engine and
        # would look fresh forever; only a marker written after a run that
        # finished may say so.  The block itself counts too: a regenerated
        # corpus changes the document under an output that still looks new.
        ok = work / f"{stem}.ok"
        # A block only LuaTeX can set is run with `--lua`: the engine claims
        # a LuaTeX personality, so that is the personality to measure it in.
        # The verdict comes from the pass that classified it, which is why a
        # corpus takes two runs to settle.
        verdict = work / f"{stem}.corpus-fail"
        known = cached_verdict(verdict, args.corpus)
        lua = known == "lua"
        if lua and not luatex_ready:
            ensure_luatex_format(luatex_fmt)
            luatex_ready = True
        run_fmt = luatex_fmt if lua else fmt
        extra = ["--personality", "luatex", "--lua"] if lua else []
        stamp = max(engine.stat().st_mtime, tex.stat().st_mtime)
        fresh = ok.exists() and ok.stat().st_mtime >= stamp
        for target, out in (("dvi", dvi), ("svg", svg)):
            if fresh and out.exists() and out.stat().st_mtime >= stamp:
                continue
            try:
                search = dirs + [x for d in shared_dirs(work) for x in ("--input-dir", d)]
                run = subprocess.run(
                    [str(engine), "-T", target, "--outlines", "-o", str(out), str(tex),
                     "--format", str(run_fmt)] + extra + search,
                    capture_output=True, text=True, cwd=str(work), timeout=args.timeout,
                    preexec_fn=capped,
                )
            except subprocess.TimeoutExpired:
                # A block that never finishes must not stall the corpus; it
                # is a finding of its own, and a bad one.
                print(f"{tex.parent.name}/{stem} TIMEOUT after {args.timeout}s")
                failed += 1
                out.unlink(missing_ok=True)
                ok.unlink(missing_ok=True)
                made = False
                break
            if run.returncode != 0:
                # A font whose *program* is missing from this host is a
                # configuration problem, not a drawing that is wrong: the
                # metric exists, nothing on the system names an outline for
                # it, and `pdflatex` only gets past it by not embedding the
                # font at all.
                if ".pfb" in run.stderr and "cannot find" in run.stderr:
                    print(f"{tex.parent.name}/{stem} SKIP (font) {run.stderr.strip()[:60]}")
                    skipped += 1
                    out.unlink(missing_ok=True)
                    ok.unlink(missing_ok=True)
                    made = False
                    break
                # A failed run leaves a truncated file behind; it must not
                # be taken for a fresh one next time.
                out.unlink(missing_ok=True)
                ok.unlink(missing_ok=True)
                # Whose failure is it?  `pdflatex` is the ground truth, and
                # a block it cannot set either is the corpus's, not ours.
                # The verdict is kept beside the output so a rerun is cheap.
                marker = work / f"{stem}.corpus-fail"
                if cached_verdict(marker, args.corpus) is None:
                    # Two judges: a document neither `pdflatex` nor
                    # `lualatex` can set is the corpus's; one that either
                    # can set is ours to fix.  LuaTeX is asked second
                    # because pgf has a driver of its own for it, and a
                    # block that needs that driver fails in pdfTeX alone.
                    # Three answers, because they mean three different
                    # things: pdfTeX is the engine we model, LuaTeX can do
                    # what pdfTeX cannot (the graph drawing library is
                    # Lua), and neither means the document itself.
                    verdict = "none"
                    for judge, name in (("pdflatex", "pdf"), ("lualatex", "lua")):
                        # The judge runs where the engine runs, not beside
                        # the corpus: the work directory is what carries
                        # the `images` and `plots` links a block reads by
                        # relative name, and a judge started elsewhere
                        # cannot find them either.  That made two blocks
                        # look like documents no engine can set.
                        env = dict(os.environ)
                        env["TEXINPUTS"] = ":".join(
                            [str(p) for p in compare.inputs()]
                            + shared_dirs(work)
                            + [""]
                        )
                        real = subprocess.run(
                            [judge, "-interaction=nonstopmode", "-halt-on-error",
                             f"-output-directory={work}", str(tex)],
                            capture_output=True, cwd=str(work), env=env,
                            preexec_fn=capped,
                        )
                        if real.returncode == 0:
                            verdict = name
                            break
                    marker.write_text(f"{verdict}\n{args.corpus.resolve()}\n", encoding="utf-8")
                verdict = cached_verdict(marker, args.corpus) or "none"
                if verdict == "none":
                    # No engine can set it, and that is a finding, not an
                    # excuse: a block the corpus cannot compile is a block
                    # the gate never measured.  Only a reader that refuses
                    # the page itself -- an encrypted reference -- may be
                    # skipped, and the vector gate has no such reader.
                    print(f"{tex.parent.name}/{stem} FAIL (corpus) {run.stderr.strip()[:60]}")
                    failed += 1
                elif verdict == "lua":
                    # A block only LuaTeX can set is still ours to match:
                    # the engine claims a LuaTeX personality, so "pdfTeX
                    # cannot" is not an excuse, it is the work.
                    print(
                        f"{tex.parent.name}/{stem} NEEDS (lua) {run.stderr.strip()[:70]}"
                    )
                    failed += 1
                else:
                    print(f"{tex.parent.name}/{stem} FAIL (ours) {run.stderr.strip()[:70]}")
                    failed += 1
                made = False
                break
        if not made:
            continue
        ok.touch()
        check = subprocess.run(
            ["python3", str(ROOT / "tools" / "svg-dvi.py"), str(dvi), str(svg)],
            capture_output=True, text=True,
        )
        line = (check.stdout.strip().splitlines() or [check.stderr.strip()[:70] or "?"])[-1]
        if check.returncode == 42:
            print(f"{tex.parent.name}/{stem} SKIP (dvitype) {line}")
            skipped += 1
            continue
        if check.returncode:
            failed += 1
            print(f"{tex.parent.name}/{stem} {line}")
        else:
            passed += 1
            if not args.quiet:
                print(f"{tex.parent.name}/{stem} {line}")
            if "worst " in line:
                worst = max(worst, float(line.split("worst ")[1].split(" ")[0]))
        if n % 200 == 0:
            print(f"{n}/{len(blocks)} pass={passed} fail={failed}", flush=True)

    print(f"{passed}/{len(blocks)} pass, {failed} fail, {skipped} skipped, worst {worst:.2f} sp")
    return min(failed, 100)


if __name__ == "__main__":
    sys.exit(main())
