#!/usr/bin/env python3
"""The LaTeX corpus gate: a LaTeX format builds and serves documents.

This is the LaTeX counterpart of `tools/plain-corpus.py`.  It first builds
`latex.fmt` from the generated `latex.ltx` (running `tools/latex-format.py`
when the generated base files are not present), then compiles every document
in `corpus/latex2e/` with `--format`, and requires exit 0, the document's own
`\\message{...-OK}` marker, a non-empty page, and byte-identical SVG across
two runs.

Building the format needs a TFM tree (the LaTeX kernel loads cmr10 and the
encoding fonts at dump time).  The gate discovers a TeX Live TFM tree, accepts
`--font-dir`, or prints a visible SKIP when no metric tree exists.

Usage: tools/latex-corpus.py [--cli PATH] [--work DIR] [--latex-dir DIR]
                             [--font-dir DIR] [--no-build-format]
"""

import argparse
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"
LATEX_SRC = REFS / "macros/latex2e/base"
LATEX_TEX = REFS / "macros/latex2e/texmf/tex"
SUPPORT = REFS / "macros/latex2e/support"
CORPUS = ROOT / "corpus" / "latex2e"
EMPTY_PAGE = 39


def cli(given: str | None) -> pathlib.Path:
    if given:
        return pathlib.Path(given)
    exe = ROOT / "target" / "debug" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "-q", "-p", "prelum-cli"],
            cwd=ROOT,
            check=False,
            capture_output=True,
        )
    return exe


def run(binary: pathlib.Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(binary), *args], capture_output=True, text=True)


def latex_inputs(latex_dir: pathlib.Path, work: pathlib.Path) -> list[pathlib.Path]:
    dirs = [work, latex_dir]
    for rel in (
        "latex/l3kernel",
        "latex/l3packages",
        "latex/latexconfig",
        "generic/unicode-data",
    ):
        candidate = LATEX_TEX / rel
        if candidate.is_dir():
            dirs.append(candidate)
    return dirs


def font_dirs(given: list[str], work: pathlib.Path) -> list[pathlib.Path]:
    dirs = [pathlib.Path(path) for path in given]
    if not dirs:
        required = {
            "cmr10",
            "cmmi10",
            "cmsy10",
            "cmex10",
            "line10",
            "lcircle10",
            "cmtt10",
            "cmss10",
            "cmbx10",
            "cmti10",
            "cmsl10",
            "cmcsc10",
            "cmmib10",
            "cmbsy10",
        }
        for root in (
            pathlib.Path("/usr/share/texlive/texmf-dist/fonts/tfm"),
            pathlib.Path("/usr/share/texmf/fonts/tfm"),
            pathlib.Path("/usr/local/texlive/texmf-dist/fonts/tfm"),
            pathlib.Path("C:/msys64/ucrt64/share/texmf-dist/fonts/tfm"),
        ):
            if not root.is_dir():
                continue
            for found in root.rglob("*.tfm"):
                if found.stem in required and found.parent not in dirs:
                    dirs.append(found.parent)
    return [path for path in dirs if path.is_dir()]


def prepare_work(latex_dir: pathlib.Path, work: pathlib.Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    # A site configuration file is normally installed beside LaTeX; an empty
    # one is the default and lets ltdirchk's own detection run.
    texsys = work / "texsys.cfg"
    if not texsys.exists():
        texsys.write_text("% default site configuration for the corpus gate\n", encoding="ascii")
    # LaTeX's hyphen.ltx reads `hyphen.tex`; the reference tree calls its
    # copy UShyphen.tex.
    hyphen = work / "hyphen.tex"
    if not hyphen.exists():
        source = SUPPORT / "UShyphen.tex"
        if source.exists():
            shutil.copyfile(source, hyphen)
        else:
            hyphen.write_text("% no patterns\n", encoding="ascii")


def build_format(
    binary: pathlib.Path,
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    inputs: list[pathlib.Path],
    fonts: list[pathlib.Path],
) -> bool:
    prepare_work(latex_dir, work)
    args = [
        "-ini",
        str(latex_dir / "latex.ltx"),
        "--output-directory",
        str(work),
        "--jobname",
        "latex",
    ]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    done = run(binary, args)
    fmt = work / "latex.fmt"
    if done.returncode != 0 or not fmt.exists():
        detail = (done.stdout + done.stderr).strip().splitlines()[:3]
        print(f"FAIL latex.fmt build: exit {done.returncode} {detail}")
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "latex-corpus"))
    parser.add_argument("--latex-dir", default=str(ROOT / "target" / "latex"))
    parser.add_argument("--font-dir", action="append", default=[])
    parser.add_argument("--no-build-format", action="store_true")
    args = parser.parse_args()

    if not CORPUS.is_dir():
        print(f"FAIL no LaTeX corpus at {CORPUS}")
        return 1
    documents = sorted(CORPUS.glob("*.tex"))
    if not documents:
        print(f"FAIL no documents in {CORPUS}")
        return 1

    latex_dir = pathlib.Path(args.latex_dir)
    if not (latex_dir / "latex.ltx").exists():
        formatter = ROOT / "tools" / "latex-format.py"
        if not formatter.exists():
            print(f"FAIL missing {formatter}")
            return 1
        generated = subprocess.run(
            [sys.executable, str(formatter), "--work", str(latex_dir)],
            capture_output=True,
            text=True,
        )
        if not (latex_dir / "latex.ltx").exists():
            line = (generated.stdout + generated.stderr).strip().splitlines()
            print(f"FAIL latex-format did not produce latex.ltx: {line[-1] if line else '?'}")
            return 1

    binary = cli(args.cli)
    if not binary.exists():
        print(f"FAIL no prelum binary at {binary}")
        return 1

    work = pathlib.Path(args.work)
    fonts = font_dirs(args.font_dir, work)
    if not fonts:
        print(
            "SKIP no TFM font tree found "
            "(install TeX Live fonts or pass --font-dir)"
        )
        return 0

    inputs = latex_inputs(latex_dir, work)
    fmt = work / "latex.fmt"
    if not args.no_build_format or not fmt.exists():
        if not build_format(binary, latex_dir, work, inputs, fonts):
            return 1

    outputs = work / "out"
    outputs.mkdir(parents=True, exist_ok=True)
    problems = []
    for document in documents:
        stem = document.stem
        renders = []
        for pass_number in (1, 2):
            job = f"{stem}-{pass_number}"
            args_list = [
                str(document),
                "--format",
                str(fmt),
                "--output-directory",
                str(outputs),
                "--jobname",
                job,
            ]
            for directory in inputs:
                args_list += ["--input-dir", str(directory)]
            for directory in fonts:
                args_list += ["--font-dir", str(directory)]
            done = run(binary, args_list)
            svg = outputs / f"{job}.svg"
            log = outputs / f"{job}.log"
            text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            marker = f"{stem.upper().replace('-', '')}-OK"
            if done.returncode != 0:
                detail = (done.stdout + done.stderr).strip().splitlines()[:2]
                problems.append(f"{stem}: exit {done.returncode} {detail}")
                break
            if marker not in text:
                problems.append(f"{stem}: the log has no {marker} marker")
                break
            if not svg.exists() or svg.stat().st_size <= EMPTY_PAGE:
                problems.append(f"{stem}: the SVG has no page content")
                break
            renders.append(svg.read_bytes())
        if len(renders) == 2 and renders[0] != renders[1]:
            problems.append(f"{stem}: the two SVG renders differ")

    if problems:
        print(f"FAIL latex corpus: {len(problems)} of {len(documents)}: {problems[0]}")
        return 1
    print(f"ok   latex corpus: {len(documents)} documents, 0 problems")
    return 0


if __name__ == "__main__":
    sys.exit(main())
