#!/usr/bin/env python3
"""The XeTeX reference-test gate: `xetexdir/tests` against the engine.

The reference tree pairs each small document with the log XeTeX writes for
it (or, for `badbmp.tex`, with a required diagnostic message).  The tests that
build their own `basic` format need the shared `web2c/tests` fixtures, which
the sparse reference checkout does not carry; those tests are skipped with the
missing fixture named.  Failures are recorded in
`tools/xetex-tests.baseline`, which may only shrink.

Usage: tools/xetex-tests.py [--cli PATH] [--work DIR] [--timeout SECONDS]
                            [--record]
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

WEB2C = texref.REFS / "engines/texlive-source/texk/web2c"
TESTS = WEB2C / "xetexdir/tests"
SHARED = WEB2C / "tests"
FIXTURES = texref.ROOT / "tools" / "fixtures" / "web2c-tests"
BASELINE = texref.ROOT / "tools" / "xetex-tests.baseline"


def fresh_work(root: pathlib.Path, name: str) -> pathlib.Path:
    work = (root / name).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    return work


def error_line(record, work: pathlib.Path, stem: str) -> str:
    log = work / f"{stem}.log"
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("!"):
                return line
    streams = (record.stdout + record.stderr).strip().splitlines()
    if streams:
        return streams[0]
    return f"exit {record.returncode} wrote no log"


def run_xetex(binary: pathlib.Path, work: pathlib.Path, stem: str, jobname: str, timeout: float):
    return texref.run(
        binary,
        [
            "--personality",
            "xetex",
            "-ini",
            # The file trace prints the name as the run opens it; the
            # reference logs show `(filedump.tex`, so the run starts in the
            # work directory and names it the way the test does.
            f"{stem}.tex",
            "--output-directory",
            str(work),
            "--jobname",
            jobname,
            "--input-dir",
            str(work),
            "--input-dir",
            str(SHARED),
            "--input-dir",
            str(FIXTURES),
        ],
        cwd=work,
        timeout=timeout,
    )


def check_log_comparison(name: str, work: pathlib.Path, binary: pathlib.Path, timeout: float):
    shutil.copy2(TESTS / name, work / name)
    stem = pathlib.Path(name).stem
    record = run_xetex(binary, work, stem, stem, timeout)
    log = work / f"{stem}.log"
    if not log.exists():
        return "failed", error_line(record, work, stem)
    expected = (TESTS / f"{stem}.log").read_text(encoding="utf-8", errors="replace")
    ours = texref.normalize_transcript(
        log.read_text(encoding="utf-8", errors="replace"), paths=[work]
    )
    want = texref.normalize_transcript(expected)
    if ours != want:
        return "failed", texref.first_difference(ours, want)
    return "passed", ""


def check_badbmp(work: pathlib.Path, binary: pathlib.Path, timeout: float):
    for fixture in ("badbmp.tex", "badbmp.bmp"):
        shutil.copy2(TESTS / fixture, work / fixture)
    record = run_xetex(binary, work, "badbmp", "xe-badbmp", timeout)
    log = work / "xe-badbmp.log"
    message = "Unable to load picture or PDF file 'badbmp.bmp'"
    text = ""
    if log.exists():
        text = log.read_text(encoding="utf-8", errors="replace")
    if message in text:
        return "passed", ""
    return "failed", error_line(record, work, "xe-badbmp")


def run_format(
    binary: pathlib.Path,
    work: pathlib.Path,
    source: str,
    jobname: str,
    fmt: pathlib.Path,
    timeout: float,
):
    return texref.run(
        binary,
        [
            "--personality",
            "xetex",
            str(work / source),
            "--format",
            str(fmt),
            "--output-directory",
            str(work),
            "--jobname",
            jobname,
            "--input-dir",
            str(work),
            "--input-dir",
            str(SHARED),
            "--input-dir",
            str(FIXTURES),
        ],
        cwd=work,
        timeout=timeout,
    )


def check_basic_format(name: str, work: pathlib.Path, binary: pathlib.Path, timeout: float):
    fixtures = [
        path
        for path in (
            SHARED / "dump-basic.tex",
            SHARED / "basic.tex",
            FIXTURES / "dump-basic.tex",
            FIXTURES / "basic.tex",
            TESTS / "dump-basic.tex",
        )
        if path.exists()
    ]
    if not fixtures:
        return "skipped", f"missing basic format fixture under {SHARED} or {FIXTURES}"
    if name == "bug73.tex":
        shutil.copy2(TESTS / name, work / name)
        first = run_xetex(binary, work, "bug73", "bug73", timeout)
        fmt = work / "bug73.fmt"
        if not fmt.exists():
            return "failed", error_line(first, work, "bug73")
        second = run_format(binary, work, "bug73.tex", "bug73", fmt, timeout)
        log = work / "bug73.log"
        if not log.exists():
            return "failed", error_line(second, work, "bug73")
    else:
        dump = FIXTURES / "dump-basic.tex"
        if not dump.exists():
            dump = SHARED / "dump-basic.tex"
        shutil.copy2(dump, work / "xe-basic.tex")
        first = run_xetex(binary, work, "xe-basic", "xe-basic", timeout)
        fmt = work / "xe-basic.fmt"
        if not fmt.exists():
            return "failed", error_line(first, work, "xe-basic")
        shutil.copy2(TESTS / name, work / "xe-ctrlsym.tex")
        second = run_format(binary, work, "xe-ctrlsym.tex", "xe-ctrlsym", fmt, timeout)
        log = work / "xe-ctrlsym.log"
        if not log.exists():
            return "failed", error_line(second, work, "xe-ctrlsym")
    expected = (TESTS / f"{pathlib.Path(name).stem}.log").read_text(
        encoding="utf-8", errors="replace"
    )
    ours = texref.normalize_transcript(
        log.read_text(encoding="utf-8", errors="replace"), paths=[work]
    )
    want = texref.normalize_transcript(expected)
    if ours != want:
        return "failed", texref.first_difference(ours, want)
    return "passed", ""


HANDLERS = {
    "filedump.tex": lambda work, binary, timeout: check_log_comparison(
        "filedump.tex", work, binary, timeout
    ),
    "badbmp.tex": check_badbmp,
    "bug73.tex": lambda work, binary, timeout: check_basic_format(
        "bug73.tex", work, binary, timeout
    ),
    "ctrlsym.tex": lambda work, binary, timeout: check_basic_format(
        "ctrlsym.tex", work, binary, timeout
    ),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(texref.ROOT / "target" / "xetex-tests"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()

    if not TESTS.is_dir():
        return texref.skip(f"no xetex reference tests at {TESTS}")
    names = sorted(path.name for path in TESTS.glob("*.tex"))
    if not names:
        return texref.skip(f"no test documents in {TESTS}")

    binary = texref.prelum_cli(args.cli)
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")

    work_root = pathlib.Path(args.work)
    seen = set()
    failed = {}
    skipped = {}
    for name in names:
        handler = HANDLERS.get(name)
        if handler is None:
            seen.add(name)
            failed[name] = "no handler for this reference test"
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
        return texref.skip(f"no runnable xetex tests: {first}")

    notes = []
    if skipped:
        notes.append(
            f"{len(skipped)} skipped: "
            + ", ".join(f"{name} ({reason})" for name, reason in sorted(skipped.items()))
        )
    return texref.judge(
        "xetex-tests",
        seen,
        failed,
        BASELINE,
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
