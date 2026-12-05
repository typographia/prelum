#!/usr/bin/env python3
"""Run every corpus block through the xetex personality and tally the result.

This is the sweep `docs/15-gaps.md` describes: one SVG per block, the
arguments the vector gate gives the engine (so a failure is the engine's,
not a missing directory), and `/tmp`-free state.  A block pgf means for
LuaTeX is run again with `--lua`, as the vector gate does.

The build that runs it must carry the `lua` feature:

    cargo build --release -p prelum-cli --features lua

Usage:
    tools/pgf-sweep.py [corpus] [--output DIR] [--format-dir DIR]
"""

import argparse
import collections
import importlib.util
import pathlib
import resource
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
GATE = ROOT / "tools" / "pgf-vectors.py"

spec = importlib.util.spec_from_file_location("gate", GATE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
compare = gate.compare

# A block that loops must not take the machine with it.
MEMORY = 2 << 30


def capped() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def engine_args(work: pathlib.Path) -> list[str]:
    """The arguments the vector gate passes, for one block's work directory."""
    args = compare.dirs("--input-dir") + compare.dirs("--font-dir")
    for program in gate.TYPE1 + gate.VF:
        for root in (gate.TEXLIVE, gate.DEBIAN):
            if (root / program).is_dir():
                args += ["--font-dir", str(root / program)]
    for trees in gate.ENC:
        for root in (gate.TEXLIVE, gate.DEBIAN):
            if (root / trees).is_dir():
                args += ["--encoding-dir", str(root / trees)]
    extra = gate.DEBIAN / "fonts/enc/dvips/cm-super"
    if extra.is_dir():
        args += ["--encoding-dir", str(extra)]
    for mapping in (
        "/var/lib/texmf/fonts/map/pdftex/updmap/pdftex.map",
        str(gate.TEXLIVE / "fonts/map/dvips/tetex/psfonts.map"),
    ):
        if pathlib.Path(mapping).exists():
            args += ["--map-file", mapping]
            break
    # LaTeX's TU fonts are OpenType and live outside the TFM tree.
    for directory in (
        "/usr/share/texmf/fonts/opentype/public/lm",
        "/usr/share/texlive/texmf-dist/fonts/type1/public/amsfonts/cm",
        "/usr/share/texlive/texmf-dist/fonts/type1/public/lm",
    ):
        if pathlib.Path(directory).is_dir():
            args += ["--font-dir", directory]
    args += [x for d in gate.shared_dirs(work) for x in ("--input-dir", d)]
    return args


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", nargs="?", type=pathlib.Path,
                    default=ROOT.parent / ".tmp" / "corpus")
    ap.add_argument("--output", type=pathlib.Path, default=ROOT / "target" / "sweep")
    ap.add_argument("--format-dir", type=pathlib.Path, default=ROOT / "target" / "sweep-fmt")
    ap.add_argument("--chapter", default="*")
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()

    engine = compare.engine()
    fmt = args.format_dir / "latex.fmt"
    args.format_dir.mkdir(parents=True, exist_ok=True)
    if not fmt.exists():
        cmd = [str(engine), "--personality", "xetex", "-ini",
               str(compare.TEXLIVE / "tex/latex/base/latex.ltx"),
               "--output-directory", str(args.format_dir)]
        cmd += engine_args(ROOT / "target" / "vectors")
        run = subprocess.run(cmd, capture_output=True, text=True)
        errors = sum(1 for line in run.stderr.splitlines() if line.startswith("!"))
        print(f"format rc {run.returncode} errors {errors}", flush=True)
        if run.returncode != 0:
            return 1

    blocks = sorted(args.corpus.glob(f"{args.chapter}/*.tex"))
    args.output.mkdir(parents=True, exist_ok=True)
    args.output = args.output.resolve()
    fmt = fmt.resolve()
    kinds: collections.Counter = collections.Counter()
    failures = []
    compiled = drew = 0
    started = time.time()
    for index, tex in enumerate(blocks, 1):
        work = ROOT / "target" / "vectors" / tex.parent.name
        work.mkdir(parents=True, exist_ok=True)
        # A block may read `plots/...` or `images/...` by relative name, so
        # the engine runs *in* the work directory (as the vector gate runs
        # it) and the manual's assets are linked in beside the block.
        for shared in ("plots", "images"):
            link = work / shared
            source = compare.REFS / "macros/pgf/doc/generic/pgf" / shared
            if not link.exists() and source.is_dir():
                link.symlink_to(source)
        out = args.output / f"{tex.parent.name}-{tex.stem}.svg"
        cmd = [str(engine), "--personality", "xetex", "-T", "svg", "--outlines",
               "--format", str(fmt), "-o", str(out), str(tex.resolve())] + engine_args(work)
        try:
            run = subprocess.run(cmd, capture_output=True, text=True,
                                 timeout=args.timeout, preexec_fn=capped,
                                 cwd=str(work))
            if run.returncode != 0 and any(
                text in run.stderr
                for text in ("You need to run LuaTeX", "graph drawing", "pgfkeys Error")
            ):
                retry = cmd[:1] + ["--lua"] + cmd[1:]
                try:
                    run = subprocess.run(retry, capture_output=True, text=True,
                                         timeout=args.timeout, preexec_fn=capped,
                                         cwd=str(work))
                except subprocess.TimeoutExpired:
                    pass
        except subprocess.TimeoutExpired:
            kinds["TIMEOUT"] += 1
            failures.append((tex, "TIMEOUT", ""))
            continue
        size = out.stat().st_size if out.exists() else 0
        if run.returncode == 0:
            compiled += 1
            if size > 900:
                drew += 1
            else:
                failures.append((tex, f"compiled but blank ({size} bytes)", ""))
        else:
            lines = run.stderr.splitlines()
            first = next((line for line in lines if line.startswith("!")),
                         next((line.strip() for line in lines if line.strip()), "?"))
            kinds[first[:60]] += 1
            failures.append((tex, first, "\n".join(lines[:25])))
        if index % 100 == 0:
            print(f"{index}/{len(blocks)} compiled={compiled} drew={drew} "
                  f"failed={len(failures)} {time.time() - started:.0f}s", flush=True)

    print(f"compiled {compiled} of {len(blocks)}, with content {drew}, "
          f"in {time.time() - started:.0f}s", flush=True)
    for kind, count in kinds.most_common(30):
        print(f"{count:4d}  {kind}", flush=True)
    report = args.output / "failures.txt"
    report.write_text("".join(
        f"### {tex.relative_to(args.corpus)}\n{why}\n{detail}\n\n"
        for tex, why, detail in failures
    ))
    print(f"failures written to {report}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
