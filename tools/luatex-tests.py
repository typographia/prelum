#!/usr/bin/env python3
"""The LuaTeX reference-test gate: `luatexdir/tests` against the engine.

The LuaTeX reference tests need the shared `web2c/tests` fixtures (the `basic`
format sources and the test images), which the sparse reference checkout does
not carry; `luatexdir/tests/luaimage.tex` also needs `1-4.jpg` and a LuaTeX
personality.  When a prerequisite is absent the test is skipped with the
missing names, and the gate prints a visible SKIP when nothing is runnable.
Failures are recorded in `tools/luatex-tests.baseline`, which may only shrink.

Usage: tools/luatex-tests.py [--cli PATH] [--work DIR] [--timeout SECONDS]
                             [--record]
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

WEB2C = texref.REFS / "engines/texlive-source/texk/web2c"
TESTS = WEB2C / "luatexdir/tests"
SHARED = WEB2C / "tests"
FIXTURES = texref.ROOT / "tools" / "fixtures" / "web2c-tests"
BASELINE = texref.ROOT / "tools" / "luatex-tests.baseline"


def fresh_work(root: pathlib.Path, name: str) -> pathlib.Path:
    work = (root / name).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    return work


def missing_fixtures(name: str) -> list[str]:
    missing = []
    sources = [
        path
        for path in (
            SHARED / "basic.tex",
            SHARED / "dump-basic.tex",
            FIXTURES / "basic.tex",
            FIXTURES / "dump-basic.tex",
        )
        if path.exists()
    ]
    if not sources:
        missing.append(str(SHARED / "dump-basic.tex"))
    text = (TESTS / name).read_text(encoding="utf-8", errors="replace")
    for match in re.finditer(r"\{([A-Za-z0-9_.-]+\.(?:jpg|jpeg|png|pdf))\}\s*$", text, re.MULTILINE):
        image = match.group(1)
        if not any((directory / image).exists() for directory in (TESTS, SHARED, FIXTURES)):
            missing.append(image)
    return missing


def run_luatex(binary: pathlib.Path, work: pathlib.Path, stem: str, args: list, timeout: float):
    return texref.run(binary, args, cwd=work, timeout=timeout)


def check_document(name: str, work: pathlib.Path, binary: pathlib.Path, timeout: float):
    missing = missing_fixtures(name)
    if missing:
        return "skipped", f"missing fixture {', '.join(missing)}"
    shutil.copy2(TESTS / name, work / name)
    stem = pathlib.Path(name).stem
    dirs = ["--input-dir", str(work), "--input-dir", str(TESTS), "--input-dir", str(SHARED), "--input-dir", str(FIXTURES)]
    first = run_luatex(
        binary,
        work,
        stem,
        [
            "--personality",
            "luatex",
            "-ini",
            "--lua",
            str(work / name),
            "--output-directory",
            str(work),
            "--jobname",
            stem,
            *dirs,
        ],
        timeout,
    )
    fmt = work / f"{stem}.fmt"
    if first.returncode != 0 or not fmt.exists():
        detail = (first.stdout + first.stderr).strip().splitlines()[:1]
        return "failed", f"format build: exit {first.returncode} {detail}"
    second = run_luatex(
        binary,
        work,
        stem,
        [
            "--personality",
            "luatex",
            "--lua",
            str(work / name),
            "--format",
            str(fmt),
            "--output-directory",
            str(work),
            "--jobname",
            stem,
            *dirs,
        ],
        timeout,
    )
    if second.returncode != 0:
        detail = (second.stdout + second.stderr).strip().splitlines()[:1]
        return "failed", f"run: exit {second.returncode} {detail}"
    return "passed", ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(texref.ROOT / "target" / "luatex-tests"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()

    if not TESTS.is_dir():
        return texref.skip(f"no luatex reference tests at {TESTS}")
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
        status, detail = check_document(name, fresh_work(work_root, name), binary, args.timeout)
        if status == "skipped":
            skipped[name] = detail
        else:
            seen.add(name)
            if status == "failed":
                failed[name] = detail
    if not seen:
        reasons = ", ".join(f"{name}: {reason}" for name, reason in sorted(skipped.items()))
        return texref.skip(f"no runnable luatex tests ({reasons})")

    notes = []
    if skipped:
        notes.append(
            f"{len(skipped)} skipped: "
            + ", ".join(f"{name} ({reason})" for name, reason in sorted(skipped.items()))
        )
    return texref.judge(
        "luatex-tests",
        seen,
        failed,
        BASELINE,
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
