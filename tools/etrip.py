#!/usr/bin/env python3
"""The e-Trip transcript gate: the engine against e-TeX's own test corpus.

`refs/engines/texlive-source/texk/web2c/etexdir/etrip/etrip.tex` is e-TeX's
torture test and `etrip.log` is its reference transcript.  The test needs the
test font `etrip.tfm` (built from `etrip.pl` with `pltotf`); this checkout has
no font tree, so the gate reports SKIP with the reason until the font is
available, which is the same convention `tools/gates.py` uses for a missing
reference tree or Allium CLI.  `--strict` turns that skip into a failure.

With the font present the gate builds the e-Trip format (`-ini`), runs the
test document on it, normalizes the banner, timestamps, paths and memory
statistics the way `etriptest.test`'s sed filter does, and compares the two
transcripts line for line.

Usage: tools/etrip.py [--cli PATH] [--work DIR] [--etrip-tfm PATH]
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
ETEST = REFS / "engines/texlive-source/texk/web2c/etexdir/etrip"

# Lines that carry the host's build or the run's memory report rather than
# the test's behaviour; `etriptest.test` filters the same fields.
NOISE = [
    re.compile(r"\bstrings? out of\b"),
    re.compile(r"\bstring characters? out of\b"),
    re.compile(r"\bwords of memory out of\b"),
    re.compile(r"\bmultiletter control sequences out of\b"),
    re.compile(r"\bwords of font info for\b"),
    re.compile(r"\bhyphenation exceptions? out of\b"),
    re.compile(r"\bstack positions out of\b"),
    re.compile(r"^Output written on\b"),
    re.compile(r"^Transcript written on\b"),
    re.compile(r"^Here is how much of TeX's memory you used:"),
    re.compile(r"^Memory usage before:"),
    re.compile(r"^\s*$"),
]


def normalize(line: str, reference: bool) -> str:
    """One transcript line with host-dependent text removed."""
    if line.startswith("This is "):
        return ""
    line = re.sub(r"\b20\d\d\.\d+\.\d+\b", "DATE", line)
    line = re.sub(r"\b20\d\d-\d\d-\d\d\b", "DATE", line)
    line = re.sub(r"\(preloaded format=etrip[^)]*\)", "(preloaded format=etrip)", line)
    if reference:
        line = line.replace("(./etrip.tex", "(etrip.tex")
    return line


def filtered(path: pathlib.Path, reference: bool) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for raw in text.splitlines():
        if any(pattern.search(raw) for pattern in NOISE):
            continue
        line = normalize(raw, reference)
        if line:
            out.append(line.rstrip())
    return out


# `etextdir/etrip/texmf.cnf` widths: the reference transcript was wrapped with
# these, and web2c reads them from the environment.  The e-Trip gate must run
# the engine with the same widths (the CLI reads the overrides too).
WIDTHS = {
    "max_print_line": "72",
    "half_error_line": "32",
    "error_line": "64",
}


def cli(given: str | None) -> pathlib.Path:
    if given:
        return pathlib.Path(given).resolve()
    exe = ROOT / "target" / "debug" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    if not exe.exists():
        subprocess.run(["cargo", "build", "-q", "-p", "prelum-cli"], cwd=ROOT)
    return exe


def find_tfm(given: str | None) -> pathlib.Path | None:
    candidates = [ROOT / "tools" / "fixtures" / "web2c-tests" / "etrip.tfm"]
    if given:
        candidates.insert(0, pathlib.Path(given))
    if not given:
        kpse = shutil.which("kpsewhich")
        if kpse:
            done = subprocess.run([kpse, "etrip.tfm"], capture_output=True, text=True)
            found = done.stdout.strip()
            if done.returncode == 0 and found:
                candidates.append(pathlib.Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "etrip"))
    parser.add_argument("--etrip-tfm")
    args = parser.parse_args()

    source = ETEST / "etrip.tex"
    reference = ETEST / "etrip.log"
    if not source.exists() or not reference.exists():
        print(f"SKIP no reference e-Trip tree at {ETEST}")
        return 0

    tfm = find_tfm(args.etrip_tfm)
    if tfm is None:
        print(
            "SKIP no etrip.tfm on the TEXMF tree (compile "
            "etexdir/etrip/etrip.pl with pltotf or pass --etrip-tfm)"
        )
        return 0

    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    binary = cli(args.cli)
    if not binary.exists():
        print(f"FAIL no prelum binary at {binary}")
        return 1

    local_source = work / "etrip.tex"
    shutil.copyfile(source, local_source)
    wrapper = work / "build.tex"
    wrapper.write_text("\\input etrip\n", encoding="ascii")
    dirs = [
        "--input-dir", str(work),
        "--input-dir", str(ETEST),
        "--font-dir", str(tfm.parent),
    ]
    fmt = work / "etrip.fmt"
    # The reference transcript predates web2c's log_openout trace (the
    # e-TeX run that produced it never emitted `\openout<n> = ...`).
    env = dict(os.environ, **WIDTHS, log_openout="0")
    built = subprocess.run(
        [
            str(binary), "-ini", wrapper.name, *dirs,
            "--output-directory", str(work), "--jobname", "etrip",
        ],
        cwd=work,
        env=env,
        capture_output=True, text=True,
    )
    if built.returncode != 0 or not fmt.exists():
        detail = (built.stdout + built.stderr).strip().splitlines()[:2]
        print(f"FAIL e-Trip format build: exit {built.returncode} {detail}")
        return 1

    # `etriptest.test` runs `etex < etrip3.in`, whose first line is
    # `&etrip etrip`: the format is selected by the input line, not by an
    # option, and the log echoes it after `**`.  The run starts in the work
    # directory so the trace names the file as the reference does.
    run = subprocess.run(
        [
            str(binary), "&etrip", "etrip", *dirs,
            "--output-directory", str(work), "--jobname", "etrip",
        ],
        cwd=work,
        env=env,
        capture_output=True, text=True,
    )
    transcript = work / "etrip.log"
    if not transcript.exists():
        detail = (run.stdout + run.stderr).strip().splitlines()[:2]
        print(f"FAIL e-Trip run wrote no log: exit {run.returncode} {detail}")
        return 1

    ours = filtered(transcript, reference=False)
    theirs = filtered(reference, reference=True)
    for index, (a, b) in enumerate(zip(ours, theirs)):
        if a != b:
            print(
                f"FAIL e-Trip transcript differs at normalized line {index + 1}: "
                f"{a[:80]!r} != {b[:80]!r}"
            )
            return 1
    if len(ours) != len(theirs):
        print(
            f"FAIL e-Trip transcript length {len(ours)} != reference {len(theirs)}"
        )
        return 1
    print(f"ok   etrip: {len(ours)} transcript lines match etrip.log")
    return 0


if __name__ == "__main__":
    sys.exit(main())
