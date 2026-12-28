#!/usr/bin/env python3
"""The pdfTeX reference-test gate: `pdftexdir/tests` against the engine.

The reference tree's `pdftexdir/tests` holds small documents with the checks
its own shell scripts run: `cnfline.tex` checks long message wrapping,
`expanded.tex` compares its transcript with `expanded.txt`, `fileread.tex`
checks line-ending reading and font embedding, `mapnumber.tex` checks map
number parsing, and the `basic`-format PDF tests wait for fixtures and the PDF
writer (M8).  Each handler here mirrors the checks in the corresponding
`.test` script rather than inventing new ones.

A test whose input fixtures are absent from the sparse reference checkout is
skipped with the missing names; a test that fails is recorded in
`tools/pdftex-tests.baseline`, which may only shrink.

Usage: tools/pdftex-tests.py [--cli PATH] [--work DIR] [--timeout SECONDS]
                             [--record]
"""

from __future__ import annotations

import argparse
import functools
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

TESTS = texref.REFS / "engines/texlive-source/texk/web2c/pdftexdir/tests"
BASELINE = texref.ROOT / "tools" / "pdftex-tests.baseline"


def cli(given: str | None) -> pathlib.Path:
    if given:
        return texref.prelum_cli(given)
    exe = texref.ROOT / "target" / "debug" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    # Earlier gates rebuild the shared debug CLI with other feature sets
    # (for example lua only); the pdf tests need `pdf`, and asking for `lua`
    # too keeps the binary usable by the luatex gate that runs after this one.
    subprocess.run(
        ["cargo", "build", "-q", "-p", "prelum-cli", "--features", "lua,pdf"],
        cwd=texref.ROOT,
        check=False,
        capture_output=True,
    )
    return exe


def fresh_work(root: pathlib.Path, name: str) -> pathlib.Path:
    work = (root / name).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    return work


def copy_test(name: str, work: pathlib.Path) -> None:
    shutil.copy2(TESTS / name, work / name)


TDS_FONT_ROOTS = {
    "type1": (
        "/usr/share/texlive/texmf-dist/fonts/type1",
        "/usr/share/texmf/fonts/type1",
        "/usr/local/texlive/texmf-dist/fonts/type1",
        "C:/msys64/ucrt64/share/texmf-dist/fonts/type1",
        "C:/msys64/mingw64/share/texmf-dist/fonts/type1",
    ),
    "enc": (
        "/usr/share/texlive/texmf-dist/fonts/enc",
        "/usr/share/texmf/fonts/enc",
        "/usr/local/texlive/texmf-dist/fonts/enc",
        "C:/msys64/ucrt64/share/texmf-dist/fonts/enc",
        "C:/msys64/mingw64/share/texmf-dist/fonts/enc",
    ),
}


def dirs_with_suffix(roots, suffix: str) -> list[pathlib.Path]:
    """Every directory under `roots` that holds a file with `suffix`."""
    found: list[pathlib.Path] = []
    seen = set()
    for root in roots:
        path = pathlib.Path(root)
        if not path.is_dir():
            continue
        for file in path.rglob(f"*{suffix}"):
            parent = file.parent.resolve()
            if parent not in seen:
                seen.add(parent)
                found.append(parent)
    return found


@functools.cache
def font_args() -> tuple[str, ...]:
    """The font/encoding search paths the reference tests' system TeX has."""
    args: list[str] = []
    seen = set()
    for directory in (
        *texref.tfm_font_dirs(),
        *dirs_with_suffix(TDS_FONT_ROOTS["type1"], ".pfb"),
    ):
        directory = directory.resolve()
        if directory not in seen:
            seen.add(directory)
            args.extend(("--font-dir", str(directory)))
    for directory in dirs_with_suffix(TDS_FONT_ROOTS["enc"], ".enc"):
        args.extend(("--encoding-dir", str(directory)))
    return tuple(args)


def run_ini(binary: pathlib.Path, work: pathlib.Path, stem: str, timeout: float):
    return texref.run(
        binary,
        [
            "-ini",
            str(work / f"{stem}.tex"),
            "--output-directory",
            str(work),
            "--jobname",
            stem,
            # These are the pdfTeX driver tests: the document's own
            # `\pdfoutput=1` asks for a PDF, and the CLI's default target is
            # the scene.
            "-T",
            "pdf",
            *font_args(),
        ],
        cwd=work,
        timeout=timeout,
    )


def log_text(work: pathlib.Path, stem: str) -> str | None:
    log = work / f"{stem}.log"
    if not log.exists():
        return None
    return log.read_text(encoding="utf-8", errors="replace")


def error_line(record, work: pathlib.Path, stem: str) -> str:
    text = log_text(work, stem)
    if text:
        for line in text.splitlines():
            if line.startswith("!"):
                return line
    banner = (record.stdout + record.stderr).strip().splitlines()
    return banner[0] if banner else f"exit {record.returncode} wrote no log"


def check_cnfline(work: pathlib.Path, binary: pathlib.Path, timeout: float):
    copy_test("cnfline.tex", work)
    record = run_ini(binary, work, "cnfline", timeout)
    text = log_text(work, "cnfline")
    if text is None:
        return "failed", error_line(record, work, "cnfline")
    if "those hyphens are" not in text:
        return "failed", "the long message was lost or wrapped"
    lines = [line for line in text.splitlines() if "those hyphens are" in line]
    if not any(line.rstrip().endswith("underscores).") for line in lines):
        return "failed", "the long message was wrapped by max_print_line"
    return "passed", ""


def check_expanded(work: pathlib.Path, binary: pathlib.Path, timeout: float):
    copy_test("expanded.tex", work)
    record = run_ini(binary, work, "expanded", timeout)
    ours_text = log_text(work, "expanded")
    if ours_text is None:
        return "failed", error_line(record, work, "expanded")
    # `expanded.txt` is the test's own transcript: the reference harness
    # starts it at the document's `START` marker, so the input-file trace
    # before that marker is outside the comparison.
    lines = ours_text.splitlines()
    try:
        first = lines.index("START")
        # The document writes its own END marker; the file-close trace and
        # job statistics after it are outside the transcript being compared.
        end = lines.index("END", first)
    except ValueError:
        return "failed", "the log has no START/END markers"
    expected = (TESTS / "expanded.txt").read_text(encoding="utf-8", errors="replace")
    ours = texref.normalize_transcript("\n".join(lines[first : end + 1]), paths=[work])
    want = texref.normalize_transcript(expected)
    if ours != want:
        return "failed", texref.first_difference(ours, want)
    if record.returncode != 0:
        return "failed", error_line(record, work, "expanded")
    return "passed", ""


def check_fileread(work: pathlib.Path, binary: pathlib.Path, timeout: float):
    copy_test("fileread.tex", work)
    (work / "fileread-eol.tex").write_bytes(
        b"lf line\ncrlf line\r\ncr line\rtrailing spaces   \n"
        b"\r\n\rno final newline"
    )
    (work / "fileread.map").write_bytes(
        b"% comment\ncmr10 CMR10 <cmr10.pfb\n"
        b"texnansi-lmr10 LMRoman10-Regular <lm-texnansi.enc <lmr10.pfb\n"
    )
    record = run_ini(binary, work, "fileread", timeout)
    text = log_text(work, "fileread")
    if text is None:
        return "failed", error_line(record, work, "fileread")
    expected = [
        "[lf line]",
        "[crlf line]",
        "[cr line]",
        "[trailing spaces]",
        "[]",
        "[]",
        "[no final newline]",
        "[]",
    ]
    lines = text.splitlines()
    try:
        start = lines.index("START") + 1
        end = lines.index("END", start)
    except ValueError:
        return "failed", "the log has no START/END section"
    if lines[start:end] != expected:
        return "failed", f"line reading gave {lines[start:end][:3]}"
    if "pdfTeX warning" in text:
        return "failed", "the log carries a pdfTeX warning"
    pdf = work / "fileread.pdf"
    if not pdf.exists():
        return "failed", "no PDF file was written"
    data = pdf.read_bytes()
    if len(re.findall(rb"/FontFile ", data)) != 2:
        return "failed", "expected two embedded fonts"
    if not re.search(rb"/BaseFont\s*/[A-Z]*\+CMR10", data):
        return "failed", "missing embedded CMR10"
    if not re.search(rb"/BaseFont\s*/[A-Z]*\+LMRoman10-Regular", data):
        return "failed", "missing embedded LMRoman10-Regular"
    if b"/Differences" not in data:
        return "failed", "missing the re-encoded font differences"
    return "passed", ""


def check_mapnumber(work: pathlib.Path, binary: pathlib.Path, timeout: float):
    copy_test("mapnumber.tex", work)
    (work / "mapnumber.map").write_text(
        'cmr10 CMR10 ".167 SlantFont" <cmr10.pfb\n'
        'cmr7 CMR10 "0.5ExtendFont" <cmr10.pfb\n'
        'cmr8 CMR10 " -.1 SlantFont 1.2 ExtendFont " <cmr10.pfb\n',
        encoding="ascii",
    )
    record = run_ini(binary, work, "mapnumber", timeout)
    text = log_text(work, "mapnumber")
    if text is None:
        return "failed", error_line(record, work, "mapnumber")
    if "pdfTeX warning" in text:
        return "failed", "the log carries a pdfTeX warning"
    pdf = work / "mapnumber.pdf"
    if not pdf.exists():
        return "failed", "no PDF file was written"
    data = pdf.read_bytes()
    for pattern, label in (
        (rb"/BaseFont\s*/[A-Z]*\+CMR10-Slant_167", "Slant_167 font name"),
        (rb"/BaseFont\s*/[A-Z]*\+CMR10-Extend_500", "Extend_500 font name"),
        (rb"/BaseFont\s*/[A-Z]*\+CMR10-Slant_-100-Extend_1200", "combined font name"),
        (rb"/FontMatrix\s*\[0\.001 0 0\.000167 0\.001 0 0\s*\]", "slant FontMatrix"),
        (rb"/FontMatrix\s*\[0\.0005 0 0 0\.001 0 0\s*\]", "extend FontMatrix"),
        (rb"/FontMatrix\s*\[0\.0012 0 -0\.00012 0\.001 0 0\s*\]", "combined FontMatrix"),
    ):
        if not re.search(pattern, data, re.MULTILINE):
            return "failed", f"missing {label}"
    return "passed", ""


BASIC_FIXTURES = {
    "pdfimage.tex": ["basic.tex", "1-4.jpg", "B.pdf", "lily-ledger-broken.png"],
    "pdfobjfile.tex": [
        "basic.tex",
        "pdfobjfile-empty.bin",
        "pdfobjfile-noeol.bin",
        "pdfobjfile-eol.bin",
        "pdfobjfile-data.bin",
    ],
    "jpgcopy.tex": ["basic.tex", "1-4.jpg"],
    "pdfreuse.tex": ["pdfreuse-x.pdf", "pdfreuse-a.pdf", "pdfreuse-b.pdf"],
}


def simple_test(name: str):
    def run(work: pathlib.Path, binary: pathlib.Path, timeout: float):
        for fixture in BASIC_FIXTURES.get(name, []):
            if not (TESTS / fixture).exists() and not (work / fixture).exists():
                return "skipped", f"missing fixture {fixture}"
        copy_test(name, work)
        stem = pathlib.Path(name).stem
        record = run_ini(binary, work, stem, timeout)
        text = log_text(work, stem)
        if text is None:
            return "failed", error_line(record, work, stem)
        if record.returncode != 0:
            return "failed", error_line(record, work, stem)
        return "passed", ""

    return run


HANDLERS = {
    "cnfline.tex": check_cnfline,
    "expanded.tex": check_expanded,
    "fileread.tex": check_fileread,
    "mapnumber.tex": check_mapnumber,
    "pdfimage.tex": simple_test("pdfimage.tex"),
    "pdfobjfile.tex": simple_test("pdfobjfile.tex"),
    "jpgcopy.tex": simple_test("jpgcopy.tex"),
    "pdfreuse.tex": simple_test("pdfreuse.tex"),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(texref.ROOT / "target" / "pdftex-tests"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()

    if not TESTS.is_dir():
        return texref.skip(f"no pdftex reference tests at {TESTS}")

    binary = cli(args.cli)
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")

    work_root = pathlib.Path(args.work)
    names = sorted(path.name for path in TESTS.glob("*.tex"))
    if not names:
        return texref.skip(f"no test documents in {TESTS}")

    seen = set()
    failed = {}
    skipped = {}
    for name in names:
        handler = HANDLERS.get(name)
        if handler is None:
            failed[name] = "no handler for this reference test"
            seen.add(name)
            continue
        status, detail = handler(fresh_work(work_root, name), binary, args.timeout)
        if status == "skipped":
            skipped[name] = detail
        else:
            seen.add(name)
            if status == "failed":
                failed[name] = detail
    if not seen:
        first = next(iter(skipped.values()), "no fixtures")
        return texref.skip(f"no runnable pdftex tests: {first}")

    notes = []
    if skipped:
        notes.append(
            f"{len(skipped)} skipped: "
            + ", ".join(f"{name} ({reason})" for name, reason in sorted(skipped.items()))
        )
    return texref.judge(
        "pdftex-tests",
        seen,
        failed,
        BASELINE,
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
