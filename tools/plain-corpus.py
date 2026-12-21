#!/usr/bin/env python3
"""The plain corpus gate: a dumped format serves documents, deterministically.

The critical path's first step is a format build; this gate is what proves it
stays working.  It does three things, in order:

  1. builds a format from `crates/prelum-expand/plain.tex` the way `-ini`
     does (`\\input plain` then `\\dump`), and requires exit 0 and the file;
  2. compiles every document in `corpus/plain/` with `--format`, requiring
     exit 0 and the document's own `\\message{CORPUS-OK}` in its log -- the
     marker is the document's assertion that its macros expanded as written,
     so the gate does not need a per-document expectation file;
  3. compiles each document a second time and requires the two SVG files to
     be byte-identical, which is the determinism contract

Documents use rules and glue, not glyphs, so the gate needs no font tree and
runs anywhere.  Glyph coverage is the pgf and pixels gates' job.

Usage: tools/plain-corpus.py [--work DIR] [--cli PATH] [--verbose]
"""

import argparse
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLAIN = ROOT / "crates" / "prelum-expand" / "plain.tex"
CORPUS = ROOT / "corpus" / "plain"
EMPTY_PAGE = 39  # the SVG declaration alone: a page with nothing on it


def cli(work: pathlib.Path, given: str | None) -> pathlib.Path:
    """The binary to run: `--cli`, or the debug build, building it if needed."""
    if given:
        return pathlib.Path(given)
    exe = ROOT / "target" / "debug" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    if not exe.exists():
        done = subprocess.run(
            ["cargo", "build", "-q", "-p", "prelum-cli", "--features", "lua"],
            cwd=ROOT,
        )
        if done.returncode != 0:
            return exe  # the caller reports the missing binary
    return exe


def run(binary: pathlib.Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(binary), *args], capture_output=True, text=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=str(ROOT / "target" / "plain-corpus"))
    parser.add_argument("--cli")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    binary = cli(work, args.cli)
    if not binary.exists():
        print(f"FAIL no prelum binary at {binary}")
        return 1
    if not PLAIN.exists():
        print(f"FAIL no format source at {PLAIN}")
        return 1
    documents = sorted(CORPUS.glob("*.tex"))
    if not documents:
        print(f"FAIL no documents in {CORPUS}")
        return 1

    problems = []

    # 1. The format build.
    (work / "build.tex").write_text("\\input plain\n\\dump\n", encoding="ascii")
    built = run(
        binary,
        [
            "-ini",
            str(work / "build.tex"),
            "--input-dir",
            str(PLAIN.parent),
            "--output-directory",
            str(work),
            "--jobname",
            "plain",
        ],
    )
    format_file = work / "plain.fmt"
    if built.returncode != 0 or not format_file.exists():
        detail = (built.stdout + built.stderr).strip().splitlines()[:1]
        problems.append(f"format build: exit {built.returncode} {detail}")
    elif args.verbose:
        print(f"ok   format build: {format_file.name} {format_file.stat().st_size} bytes")

    # 2. Every document, twice, for the transcript and determinism.
    outputs = work / "out"
    if format_file.exists():
        for document in documents:
            stem = document.stem
            renders = []
            for pass_number in (1, 2):
                job = f"{stem}-{pass_number}"
                done = run(
                    binary,
                    [
                        str(document),
                        "--format",
                        str(format_file),
                        "--output-directory",
                        str(outputs),
                        "--jobname",
                        job,
                    ],
                )
                svg = outputs / f"{job}.svg"
                log_path = outputs / f"{job}.log"
                log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
                if done.returncode != 0:
                    detail = (done.stdout + done.stderr).strip().splitlines()[:2]
                    problems.append(f"{stem}: exit {done.returncode} {detail}")
                    break
                if "CORPUS-OK" not in log:
                    problems.append(f"{stem}: the log has no CORPUS-OK marker")
                    break
                if not svg.exists() or svg.stat().st_size <= EMPTY_PAGE:
                    problems.append(f"{stem}: the page is empty ({svg.stat().st_size if svg.exists() else 0} bytes)")
                    break
                renders.append(svg.read_bytes())
            else:
                if renders[0] != renders[1]:
                    problems.append(f"{stem}: two runs produced different SVG")
                elif args.verbose:
                    print(f"ok   {stem}: {len(renders[0])} bytes, twice")

    for problem in problems:
        print(f"FAIL {problem}")
    ok = len(documents) - len(problems)
    print(f"\nplain corpus: {len(documents)} documents, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
