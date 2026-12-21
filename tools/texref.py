#!/usr/bin/env python3
"""Shared harness for the reference-suite gates.

The reference-suite gates (`trip.py`, `pdftex-tests.py`, `xetex-tests.py`,
`luatex-tests.py`, `latex-testfiles.py`) all run one engine on reference
documents, normalize a transcript, compare it with the reference's own
expected transcript, and record known failures in a ledger that may only
shrink.  This module is the one place those pieces live so a normalizer or a
ledger rule is fixed once rather than per gate.

Everything that transforms text here is a pure function: the normalizers and
the ledger parser are covered by `tools/tests/test_texref.py`.
"""

from __future__ import annotations

import dataclasses
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = ROOT.parent / "refs"

LEDGER_HEADER = (
    "# Known failures for {suite}.\n"
    "# One case id per line; blank lines and lines starting with # are ignored.\n"
    "# The gate fails on a failure not listed here and reports entries that now\n"
    "# pass so they are removed in the same change: this ledger may only shrink.\n"
)


def prelum_cli(given: str | None = None) -> pathlib.Path:
    """The prelum binary, building the debug CLI when it is not there yet."""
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


def skip(reason: str) -> int:
    """Report a visible skip with its missing prerequisite."""
    print(f"SKIP {reason}")
    return 0


def fail(message: str) -> int:
    """Report a failure on the gate's final line."""
    print(f"FAIL {message}")
    return 1


def resolve_reference(explicit: str | None, name: str) -> pathlib.Path | None:
    """Locate a reference executable: an explicit flag path, else PATH."""
    if explicit:
        candidate = pathlib.Path(explicit)
        return candidate if candidate.is_file() else None
    found = shutil.which(name)
    if found:
        return pathlib.Path(found)
    # A local MSYS2 TeX tree is a normal reference installation too.
    for directory in (
        pathlib.Path("C:/msys64/ucrt64/bin"),
        pathlib.Path("C:/msys64/mingw64/bin"),
    ):
        plain = directory / name
        executable = directory / (name + ".exe")
        if plain.is_file():
            return plain
        if executable.is_file():
            return executable
    return None


@dataclasses.dataclass
class RunRecord:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


def run(
    binary: pathlib.Path,
    args: list,
    *,
    cwd: pathlib.Path | None = None,
    env: dict | None = None,
    timeout: float | None = None,
) -> RunRecord:
    """Run one command, capturing text streams; a timeout is a failed run."""
    command = [str(binary), *[str(argument) for argument in args]]
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return RunRecord(124, "", f"timed out after {timeout}s", True)
    return RunRecord(done.returncode, done.stdout, done.stderr)


_DATE_DASH = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DATE_SLASH = re.compile(r"\b\d{4}/\d{2}/\d{2}\b")
_VERSION = re.compile(r"(?<=[\s(\[])v\d+(?:\.\d+)+[A-Za-z]?")
_OPEN_SEPARATORS = re.compile(r"\([\\/]+")
_LINE_RULES = [
    (re.compile(r"\bon input line \d+\.?"), "on input line ...."),
    (re.compile(r"\binput line \d+\.?"), "input line ...."),
    (re.compile(r"\bat line \d+\.?"), "at line ...."),
    (re.compile(r"\bl\.\d+"), "l. ..."),
    (re.compile(r"\bline \d+\.?\b"), "line ...."),
]
_MEMORY_NOISE = [
    re.compile(r"^Output written on .*$"),
    re.compile(r"^No pages of output\.$"),
    re.compile(r"^Transcript written on .*$"),
    re.compile(r"^Here is how much of TeX's memory you used:.*$"),
    re.compile(r"\bstrings? out of\b"),
    re.compile(r"\bstring characters? out of\b"),
    re.compile(r"\bwords of memory out of\b"),
    re.compile(r"\bmultiletter control sequences out of\b"),
    re.compile(r"\bwords of font info for\b"),
    re.compile(r"\bhyphenation exceptions? out of\b"),
    re.compile(r"\bstack positions out of\b"),
]
_BANNER = [
    re.compile(r"^This is .*$"),
    re.compile(r"^entering extended mode$"),
    re.compile(r"^ restricted \\write18 enabled\.$"),
    re.compile(r"^ %&-line parsing enabled\.$"),
    re.compile(r"^\*\*.*$"),
]


def _strip_leading_banner(lines: list[str]) -> list[str]:
    """Drop the engine banner lines a raw transcript starts with."""
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if any(pattern.search(line) for pattern in _BANNER):
            index += 1
            continue
        break
    return lines[index:]


def normalize_transcript(text: str, *, paths: list | tuple = ()) -> str:
    """A transcript reduced to the behavior the suites compare.

    Host paths, dates, version numbers, line numbers and TeX's memory report
    are the things that change between runs and hosts; they are replaced by
    the same shapes the LaTeX2e `.tlg` files use (`....-..-..`, `v...`,
    `line ....`).  The transformation is applied to both sides of a
    comparison, so a pattern that already appears in a `.tlg` stays stable.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    stripped = set()
    for path in paths:
        if not path:
            continue
        raw = str(path)
        stripped.add(raw)
        stripped.add(raw.replace("\\", "/"))
        stripped.add(raw.replace("/", "\\"))
    prefixes = sorted(stripped, key=len, reverse=True)
    lines = _strip_leading_banner(text.split("\n"))
    out = []
    for raw in lines:
        line = raw.rstrip()
        if any(pattern.search(line) for pattern in _MEMORY_NOISE):
            continue
        for prefix in prefixes:
            line = line.replace(prefix, "")
        line = _DATE_SLASH.sub("....-..-..", _DATE_DASH.sub("....-..-..", line))
        line = _VERSION.sub("v...", line)
        for pattern, replacement in _LINE_RULES:
            line = pattern.sub(replacement, line)
        line = line.replace("(./", "(").replace("(.\\", "(")
        line = _OPEN_SEPARATORS.sub("(", line)
        line = line.rstrip()
        if line:
            out.append(line)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def extract_test_body(text: str) -> str:
    """The part of a LaTeX `.lvt` log or `.tlg` between its header markers.

    `test2e.tex` writes `START-TEST-LOG`, a three-line banner ending in
    `Don't change this file in any respect.` and ends at `END-TEST-LOG`.  A
    `.tlg` carries the banner without the markers, so the same slice is
    taken from both.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = None
    for index, line in enumerate(lines):
        if "START-TEST-LOG" in line:
            start = index + 1
            break
    if start is not None:
        for index in range(start, len(lines)):
            if "Don't change this file in any respect." in lines[index]:
                start = index + 1
                break
        end = len(lines)
        for index in range(start, len(lines)):
            if "END-TEST-LOG" in lines[index]:
                end = index
                break
        return "\n".join(lines[start:end]).strip("\n")
    for index, line in enumerate(lines):
        if "Don't change this file in any respect." in line:
            return "\n".join(lines[index + 1:]).strip("\n")
    return text.strip("\n")


def first_difference(left: str, right: str) -> str:
    """A short description of where two normalized transcripts disagree."""
    a = left.split("\n")
    b = right.split("\n")
    for index in range(max(len(a), len(b))):
        got = a[index] if index < len(a) else "<end>"
        want = b[index] if index < len(b) else "<end>"
        if got != want:
            return f"line {index + 1}: {got[:70]!r} != {want[:70]!r}"
    return "no difference"


def load_ledger(path: pathlib.Path) -> list[str]:
    """Sorted unique case ids from a known-failure ledger."""
    if not path.exists():
        return []
    cases = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cases.add(line)
    return sorted(cases)


def write_ledger(path: pathlib.Path, suite: str, cases) -> None:
    lines = [LEDGER_HEADER.format(suite=suite).rstrip("\n")]
    lines.extend(sorted(set(cases)))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def judge(
    suite: str,
    seen: set[str],
    failed: dict[str, str],
    ledger_path: pathlib.Path,
    *,
    record: bool = False,
    notes: list[str] | None = None,
) -> int:
    """Compare one suite's observed failures with its ledger.

    `seen` is every case the run attempted; `failed` maps a failed case id to
    a short reason.  A failure absent from the ledger is a new failure and
    fails the gate; a ledger entry that now passes is reported so it can be
    deleted from the ledger in the same change.  `record=True` is the
    explicit maintainer action that writes the observed failures as the new
    ledger; it is never the default.
    """
    extra = "".join(f"; {note}" for note in notes or [])
    if record:
        write_ledger(ledger_path, suite, failed.keys())
        passed = len(seen) - len(failed)
        print(f"ok   {suite}: {passed} passed, {len(failed)} known failures recorded{extra}")
        return 0
    known = set(load_ledger(ledger_path))
    new = sorted(set(failed) - known)
    stale = sorted((known & seen) - set(failed))
    passed = len(seen) - len(failed)
    if new:
        for case in new[:5]:
            print(f"   new failure {case}: {failed[case]}")
        print(
            f"FAIL {suite}: {len(new)} new failure{'s' if len(new) != 1 else ''}, "
            f"first {new[0]}: {failed[new[0]]}"
        )
        return 1
    if stale:
        for case in stale[:25]:
            print(f"   now passing (remove from ledger): {case}")
        if len(stale) > 25:
            print(f"   ... and {len(stale) - 25} more")
        print(
            f"ok   {suite}: {passed} passed, {len(failed)} known failures; "
            f"ledger can shrink by {len(stale)}{extra}"
        )
        return 0
    print(f"ok   {suite}: {passed} passed, {len(failed)} known failures{extra}")
    return 0
