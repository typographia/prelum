#!/usr/bin/env python3
"""Generate the LaTeX base files from the reference sources.

The reference tree carries the `.dtx` sources and the installer `.ins`
files, not generated files such as `docstrip.tex`, `latex.ltx`, the
encoding definitions or the classes.  This gate runs the installers the way
the LaTeX distribution does, with this engine as the TeX: `docstrip.ins`
bootstraps `docstrip.tex` from `docstrip.dtx`, then the base installers run
docstrip over the `.dtx` sources.

The installers of the `required` bundle families the LaTeX2e test configs
load (`firstaid`, `amsmath`, `graphics`, `tools`, `latex-lab`) run in the
same work directory, so the generated tree holds both the base files and the
packages the testfiles runner loads.

The engine never writes files itself: `\\openout`/`\\write`/`\\closeout` hand
finished streams to the host, which writes them relative to
`--output-directory`.  The gate checks deterministic output -- two clean
runs must produce byte-identical files -- and, when a reference `latex.ltx`
can be found (`--reference-latex` or `kpsewhich latex.ltx`), that it is
byte-identical to the reference TeX's output.  A missing reference file is
reported explicitly, not passed off as byte parity.

Usage: tools/latex-format.py [--cli PATH] [--work DIR] [--reference-latex PATH]
"""

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"
LATEX_SRC = REFS / "macros/latex2e/base"
SUPPORT = REFS / "macros/latex2e/support"
PLAIN = ROOT / "crates" / "prelum-expand" / "plain.tex"

# The base installers a LaTeX format build needs: docstrip itself, the
# kernel, the encoding definitions, the standard classes and the Computer
# Modern font declarations.  Others in the same directory (Latex209, slides,
# ...) are packages the format does not input.
# `base/build.lua` unpacks the whole base distribution with `unpack.ins`;
# that script runs the individual installers itself, so one run produces the
# kernel, classes, every base package and the test fixtures such as
# `fltrace.sty` and `bezier.sty` (the latter from `latex209.ins`).
INSTALLERS = ["unpack.ins"]
KEY_OUTPUTS = [
    "latex.ltx",
    "docstrip.tex",
    "omlenc.def",
    "article.cls",
    "ot1cmr.fd",
    "t1cmr.fd",
    "alltt.sty",
    "ifthen.sty",
    "latexsym.sty",
    "letter.cls",
    "makeidx.sty",
    "bezier.sty",
    "fltrace.sty",
]

# The `required` bundle families the LaTeX2e test configs load.  Generating
# them in the same work directory lets the testfiles runner find the packages
# beside the generated base files without a system TeX installation.
REQUIRED_ROOT = REFS / "macros/latex2e/required"
REQUIRED_INSTALLERS = [
    "firstaid/firstaid.ins",
    "amsmath/amsbsy.ins",
    "amsmath/amscd.ins",
    "amsmath/amsgen.ins",
    "amsmath/amsmath.ins",
    "amsmath/amsopn.ins",
    "amsmath/amstext.ins",
    "amsmath/amsxtra.ins",
    "graphics/graphics-drivers.ins",
    "graphics/graphics.ins",
    "tools/tools.ins",
    "latex-lab/latex-lab.ins",
    "cyrillic/cyrlatex.ins",
]
REQUIRED_OUTPUTS = [
    "amsmath.sty",
    "graphicx.sty",
    "array.sty",
    "latex-lab-testphase-block.sty",
    "latex2e-first-aid-for-external-files.ltx",
    "ot2enc.def",
    "t2aenc.def",
]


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


def build_plain(binary: pathlib.Path, work: pathlib.Path) -> pathlib.Path | None:
    work.mkdir(parents=True, exist_ok=True)
    wrapper = work / "build-plain.tex"
    wrapper.write_text("\\input plain\n\\dump\n", encoding="ascii")
    done = run(
        binary,
        [
            "-ini",
            str(wrapper),
            "--input-dir",
            str(PLAIN.parent),
            "--output-directory",
            str(work),
            "--jobname",
            "plain",
        ],
    )
    fmt = work / "plain.fmt"
    if done.returncode != 0 or not fmt.exists():
        detail = (done.stdout + done.stderr).strip().splitlines()[:2]
        print(f"FAIL plain format build: exit {done.returncode} {detail}")
        return None
    return fmt


def run_installer(
    binary: pathlib.Path,
    plain: pathlib.Path,
    work: pathlib.Path,
    script: pathlib.Path,
    jobname: str,
    extra_inputs: list[pathlib.Path],
) -> subprocess.CompletedProcess:
    args = [
        str(script),
        "--format",
        str(plain),
        "--output-directory",
        str(work),
        "--jobname",
        jobname,
    ]
    for directory in extra_inputs:
        args += ["--input-dir", str(directory)]
    return run(binary, args)


def _installed_files(work: pathlib.Path) -> set[str]:
    return {
        entry.name
        for entry in work.iterdir()
        if entry.is_file() and not entry.name.startswith(".")
    }


def generate(binary: pathlib.Path, work: pathlib.Path) -> bool:
    """Run the bootstrapping installer and the base installers into work."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    plain = build_plain(binary, work)
    if plain is None:
        return False

    bootstrap = run_installer(
        binary,
        plain,
        work,
        LATEX_SRC / "docstrip.ins",
        "docstrip",
        [LATEX_SRC],
    )
    if bootstrap.returncode != 0 or not (work / "docstrip.tex").exists():
        detail = (bootstrap.stdout + bootstrap.stderr).strip().splitlines()[:3]
        print(f"FAIL docstrip.ins: exit {bootstrap.returncode} {detail}")
        return False

    for installer in INSTALLERS:
        script = LATEX_SRC / installer
        if not script.exists():
            print(f"FAIL missing installer source {script}")
            return False
        done = run_installer(
            binary,
            plain,
            work,
            script,
            pathlib.Path(installer).stem,
            [work, LATEX_SRC],
        )
        if done.returncode != 0:
            detail = (done.stdout + done.stderr).strip().splitlines()[:3]
            print(f"FAIL {installer}: exit {done.returncode} {detail}")
            return False

    owners = {name: "base" for name in _installed_files(work)}
    for relative in REQUIRED_INSTALLERS:
        script = REQUIRED_ROOT / relative
        if not script.exists():
            print(f"FAIL missing required installer source {script}")
            return False
        package_dir = script.parent
        before = _installed_files(work)
        done = run_installer(
            binary,
            plain,
            work,
            script,
            pathlib.Path(relative).stem,
            [work, LATEX_SRC, package_dir, SUPPORT],
        )
        if done.returncode != 0:
            detail = (done.stdout + done.stderr).strip().splitlines()[:3]
            print(f"FAIL required {relative}: exit {done.returncode} {detail}")
            return False
        package = pathlib.Path(relative).parts[0]
        for name in _installed_files(work) - before:
            owners[name] = package

    # `tools/build.lua` renames the generated base file for tools tests to
    # `.tex` (a valid empty-ish file name on systems that allow it); the
    # verbatim tests input it as `.tex`.
    rename = work / "rename-to-empty-base.tex"
    if rename.exists():
        rename.replace(work / ".tex")
    owners.pop("rename-to-empty-base.tex", None)
    if (work / ".tex").exists():
        owners[".tex"] = "tools"
    (work / ".latex-manifest.json").write_text(
        json.dumps(owners, indent=0, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    missing = [name for name in KEY_OUTPUTS if not (work / name).exists()]
    if not missing:
        missing = [name for name in REQUIRED_OUTPUTS if not (work / name).exists()]
    if missing:
        print(f"FAIL the installers did not produce {missing}")
        return False
    return True


def reference_latex(given: str | None) -> pathlib.Path | None:
    if given:
        path = pathlib.Path(given)
        return path if path.is_file() else None
    kpse = shutil.which("kpsewhich")
    if kpse is None:
        return None
    done = subprocess.run([kpse, "latex.ltx"], capture_output=True, text=True)
    found = done.stdout.strip()
    if done.returncode == 0 and found:
        path = pathlib.Path(found)
        if path.is_file():
            return path
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "latex"))
    parser.add_argument("--reference-latex")
    args = parser.parse_args()

    if not LATEX_SRC.is_dir() or not (LATEX_SRC / "docstrip.ins").exists():
        print(f"SKIP no LaTeX source tree at {LATEX_SRC}")
        return 0
    if not PLAIN.exists():
        print(f"FAIL no plain format source at {PLAIN}")
        return 1

    binary = cli(args.cli)
    if not binary.exists():
        print(f"FAIL no prelum binary at {binary}")
        return 1

    work = pathlib.Path(args.work)
    if not generate(binary, work):
        return 1
    latex = work / "latex.ltx"

    # Determinism: a clean second build must produce the same bytes.
    second = work / "second"
    if not generate(binary, second):
        return 1
    for name in KEY_OUTPUTS + REQUIRED_OUTPUTS:
        if (second / name).read_bytes() != (work / name).read_bytes():
            print(f"FAIL {name} is not reproducible across two runs")
            return 1

    reference = reference_latex(args.reference_latex)
    if reference is not None:
        if args.reference_latex:
            compare = True
        else:
            # A system TeX Live tree can be older than the pinned sources.
            # Compare bytes only when both carry the same \fmtversion;
            # otherwise say why parity was not checked.
            generated_version = re.search(
                rb"\\edef\\fmtversion\s*\{([^}]*)\}", latex.read_bytes()
            )
            reference_version = re.search(
                rb"\\edef\\fmtversion\s*\{([^}]*)\}", reference.read_bytes()
            )
            compare = (
                generated_version is not None
                and reference_version is not None
                and generated_version.group(1) == reference_version.group(1)
            )
            if not compare:
                detail = (
                    f"reference {reference} has a different version; "
                    "byte parity SKIPPED"
                )
        if compare:
            if reference.read_bytes() != latex.read_bytes():
                first = next(
                    (
                        index + 1
                        for index, (a, b) in enumerate(
                            zip(reference.read_bytes().splitlines(), latex.read_bytes().splitlines())
                        )
                        if a != b
                    ),
                    0,
                )
                print(
                    f"FAIL latex.ltx differs from reference {reference} "
                    f"(first differing line {first})"
                )
                return 1
            detail = f"byte-identical to reference {reference}"
    else:
        detail = "reference latex.ltx not found; byte parity SKIPPED"

    print(
        f"ok   latex-format: {latex.stat().st_size} bytes, "
        f"reproducible, {detail}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
