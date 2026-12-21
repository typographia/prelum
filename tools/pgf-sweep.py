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
import json
import os
import pathlib
import shutil
try:
    import resource
except ImportError:  # Windows has no rlimits; the sweep is a Unix tool.
    resource = None
import statistics
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
GATE = ROOT / "tools" / "pgf-vectors.py"

gate = None
compare = None


def load_gate() -> None:
    """Import the vector gate; deferred so `--help` needs only argparse."""
    global gate, compare
    spec = importlib.util.spec_from_file_location("gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    compare = gate.compare


# A block that loops must not take the machine with it.
MEMORY = 2 << 30


def capped() -> None:
    if resource is not None:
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
    ap.add_argument("--reference", default=None,
                    help="reference engine to time (default: lualatex if on PATH)")
    ap.add_argument("--no-reference", action="store_true",
                    help="do not time a reference engine")
    args = ap.parse_args()

    load_gate()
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

    reference = None
    reference_name = None
    if not args.no_reference:
        wanted = args.reference or "lualatex"
        found = shutil.which(wanted)
        if found:
            reference = found
            reference_name = pathlib.Path(wanted).name
        elif args.reference:
            print(f"reference engine not found: {wanted}", flush=True)
            return 1
        else:
            print("reference timing skipped: lualatex not on PATH", flush=True)

    blocks = sorted(args.corpus.glob(f"{args.chapter}/*.tex"))
    args.output.mkdir(parents=True, exist_ok=True)
    args.output = args.output.resolve()
    fmt = fmt.resolve()
    kinds: collections.Counter = collections.Counter()
    failures = []
    timings = []
    documents = []
    reference_timings = []
    reference_ok = 0
    compiled = drew = 0
    started = time.time()
    reference_inputs = None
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
        # The reference engine is timed on the same block, in the same work
        # directory with the same search path, so ARCH-TODO §2's constant
        # factor has both sides of the measurement.
        reference_seconds = None
        reference_set = False
        if reference is not None:
            if reference_inputs is None:
                reference_inputs = ":".join(
                    [str(p) for p in compare.inputs()]
                    + gate.shared_dirs(work)
                    + [""]
                )
            ref_out = args.output / "reference" / tex.parent.name
            ref_out.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, TEXINPUTS=reference_inputs)
            ref_started = time.time()
            try:
                ref = subprocess.run(
                    [reference, "-interaction=nonstopmode", "-halt-on-error",
                     f"-output-directory={ref_out}", str(tex.resolve())],
                    capture_output=True, cwd=str(work), env=env,
                    timeout=args.timeout, preexec_fn=capped,
                )
                reference_set = ref.returncode == 0
            except subprocess.TimeoutExpired:
                reference_set = False
            reference_seconds = time.time() - ref_started
            reference_timings.append(reference_seconds)
            if reference_set:
                reference_ok += 1
        documents.append({
            "document": tex.relative_to(args.corpus).as_posix(),
            "prelum_seconds": None,
            "reference_seconds": reference_seconds,
            "reference_ok": reference_set if reference is not None else None,
        })
        out = args.output / f"{tex.parent.name}-{tex.stem}.svg"
        cmd = [str(engine), "--personality", "xetex", "-T", "svg", "--outlines",
               "--format", str(fmt), "-o", str(out), str(tex.resolve())] + engine_args(work)
        doc_started = time.time()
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
            timings.append(time.time() - doc_started)
            documents[-1]["prelum_seconds"] = timings[-1]
            kinds["TIMEOUT"] += 1
            failures.append((tex, "TIMEOUT", ""))
            continue
        timings.append(time.time() - doc_started)
        documents[-1]["prelum_seconds"] = timings[-1]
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
    if timings:
        mean = statistics.mean(timings)
        median = statistics.median(timings)
        high = max(timings)
    else:
        mean = median = high = 0.0
    print(f"timing n={len(timings)} mean={mean:.2f}s median={median:.2f}s "
          f"max={high:.2f}s", flush=True)
    if reference is not None and reference_timings:
        ref_mean = statistics.mean(reference_timings)
        ref_median = statistics.median(reference_timings)
        ref_high = max(reference_timings)
        print(f"reference {reference_name} compiled {reference_ok} of "
              f"{len(reference_timings)} timing n={len(reference_timings)} "
              f"mean={ref_mean:.2f}s median={ref_median:.2f}s "
              f"max={ref_high:.2f}s", flush=True)
        if median > 0 and ref_median > 0:
            print(f"constant factor prelum/reference mean={mean / ref_mean:.2f} "
                  f"median={median / ref_median:.2f}", flush=True)
    timings_report = args.output / "timings.json"
    timings_report.write_text(json.dumps({
        "engine": "prelum xetex",
        "reference": reference_name,
        "documents": documents,
        "prelum": {
            "mean": mean,
            "median": median,
            "max": high,
            "count": len(timings),
        },
        "reference_summary": (
            {
                "mean": statistics.mean(reference_timings),
                "median": statistics.median(reference_timings),
                "max": max(reference_timings),
                "count": len(reference_timings),
                "compiled": reference_ok,
            }
            if reference_timings
            else None
        ),
    }, indent=2) + "\n", encoding="utf-8")
    print(f"timings written to {timings_report}", flush=True)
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
