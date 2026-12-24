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
import os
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


# Standard TeX Live TDS roots for TFM metrics.  They are scanned generically
# (every directory holding a `.tfm` is passed to the engine), so fonts from
# AMS cmextra/symbols, LM/EC, and the other packages are found without a
# hand-maintained name list.
TFM_ROOTS = (
    "/usr/share/texlive/texmf-dist/fonts/tfm",
    "/usr/share/texmf/fonts/tfm",
    "/usr/local/texlive/texmf-dist/fonts/tfm",
    "C:/msys64/ucrt64/share/texmf-dist/fonts/tfm",
    "C:/msys64/mingw64/share/texmf-dist/fonts/tfm",
)


def kpsewhich_tfm_roots() -> list[pathlib.Path]:
    """Directories kpathsea searches for TFM files, when available."""
    kpse = shutil.which("kpsewhich")
    if kpse is None:
        return []
    try:
        done = subprocess.run(
            [kpse, "--show-path=tfm"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode != 0:
        return []
    roots = []
    for entry in done.stdout.strip().split(os.pathsep):
        entry = entry.strip().lstrip("!")
        if not entry or entry in (".", "./"):
            continue
        while entry.endswith("//"):
            entry = entry[:-2]
        entry = entry.rstrip("/\\")
        if not entry:
            continue
        path = pathlib.Path(os.path.expanduser(entry))
        if path.is_dir():
            roots.append(path.resolve())
    return roots


def tfm_font_dirs(
    given: list | tuple = (),
    roots: list | tuple | None = None,
) -> list[pathlib.Path]:
    """TFM directories: explicit ones, else every parent of a `.tfm` file.

    Scanning the roots rather than filtering for a fixed required-font list
    finds the AMS `cmextra`/`symbols` and LM/EC metric trees the reference
    suite loads.
    """
    dirs = [pathlib.Path(path).resolve() for path in given]
    if dirs:
        return [path for path in dirs if path.is_dir()]
    candidates: list[pathlib.Path] = []
    if roots is None:
        candidates = [pathlib.Path(path) for path in TFM_ROOTS]
        candidates.extend(kpsewhich_tfm_roots())
    else:
        candidates = [pathlib.Path(path) for path in roots]
    seen_roots = set()
    found: list[pathlib.Path] = []
    seen = set()
    for root in candidates:
        try:
            root = root.resolve()
        except OSError:
            continue
        if root in seen_roots or not root.is_dir():
            continue
        seen_roots.add(root)
        for tfm in sorted(root.rglob("*.tfm"), key=str):
            parent = tfm.parent.resolve()
            if parent in seen:
                continue
            seen.add(parent)
            found.append(parent)
    return found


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


_DATE = re.compile(r"\d{4}[/-]\d{2}[/-]\d{2}")
_VERSION = re.compile(r"v\d+\.\d+\.\d+[\w.+\-]*")
_CLASSIC_VERSION = re.compile(r"v\d+\.?\d?\d?\w?")
_OPEN_SEPARATORS = re.compile(r"\([\\/]+")
_LINE_RULES = [
    (re.compile(r"\bon input line \d+"), "on input line ..."),
    (re.compile(r"\binput line \d+"), "input line ..."),
    (re.compile(r"\bat lines \d+--\d+"), "at lines ..."),
    (re.compile(r"\bat line \d+"), "at line ..."),
    (re.compile(r"\bline \d+"), "line ..."),
]
# l3build's path pattern: a path ending in a file name with an extension is
# folded to `../name` (see build.lua/l3build-check.lua).  l3build's own log
# shows the test's work-directory files as `./name` (normalized to `name`)
# and dependency/system files through absolute paths (`../name`).  Prelum's
# engine logs every `--input-dir` file as `./name`, so the harness supplies
# the external (dependency/texmf) file names to restore that distinction.
_PATH_PATTERN = r"[A-Za-z0-9_]*:?/[^ <>]*/([^/()]*\.[A-Za-z0-9_]+)"
_PATH_RULES = [
    (re.compile(r"\(" + _PATH_PATTERN), r"(../\1"),
    (re.compile(r"<" + _PATH_PATTERN + r">"), r"<../\1>"),
    (re.compile(r"from " + _PATH_PATTERN + r"$"), r"from ../\1"),
    (re.compile(r": " + _PATH_PATTERN + r"\)"), r": ../\1)"),
    (re.compile(r"database loaded from " + _PATH_PATTERN + r"\)"),
     r"database loaded from ../\1)"),
    (re.compile(r'Root cache directory is "' + _PATH_PATTERN + r'"'),
     r'Root cache directory is ".../\1"'),
]
_EXTERNAL_OPEN = re.compile(r"\(([^\s()<>\\/]+)")
_EXTERNAL_IMAGE = re.compile(r"<([^\s<>\\/]+)>")


def _mark_external_paths(line: str, external_names: set[str]) -> str:
    """Fold bare file opens of external input files to l3build's `../name`."""
    if not external_names:
        return line

    def open_replacement(match: re.Match) -> str:
        name = match.group(1)
        return f"(../{name}" if name in external_names else match.group(0)

    def image_replacement(match: re.Match) -> str:
        name = match.group(1)
        return f"<../{name}>" if name in external_names else match.group(0)

    line = _EXTERNAL_OPEN.sub(open_replacement, line)
    line = _EXTERNAL_IMAGE.sub(image_replacement, line)
    return line
_XETEX_SPECIAL = re.compile(r"^\.+\\XeTeX.{0,3}file")
_ENC_PATH = re.compile(r"\{" + _PATH_PATTERN + r"\}")
_FD_LINE = re.compile(r"^ *\([./\w]+\.fd[^)]*$")
_REGISTER_TYPES = {
    "attribute",
    "box",
    "bytecode",
    "catcodetable",
    "count",
    "dimen",
    "insert",
    "language",
    "luabytecode",
    "luachunk",
    "luafunction",
    "marks",
    "muskip",
    "read",
    "skip",
    "toks",
    "whatsit",
    "write",
    "XeTeXcharclass",
}
_REGISTER_LINE = re.compile(r"^\\[^]]+=\\([A-Za-z]+)\d+$")
_BOX_LINE = re.compile(r"^> \\box\d+=(?:void)?$")
_SPECIAL_DROPS = [
    re.compile(r"^\.*\\special\{pdf: docinfo << /Creator"),
    re.compile(r"^\.*\\special\{ps: /setdistillerparams"),
    re.compile(r"^\.*\\special\{! <</.{8}UUID"),
    re.compile(r"^\.*\\special\{header="),
    re.compile(r"^\.*\\special\{dvipdfmx:config"),
    re.compile(r"^\.*\\special\{papersize"),
]
# l3build's default `maxprintline` (the reference suite sets
# `max_print_line` to this when it runs an engine).  A line of exactly this
# width is the first half of a wrapped log line unless TeX itself marked the
# truncation with `...`.  The parameter can be lowered for unit tests.
MAX_PRINT_LINE = 9999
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


def normalize_transcript(
    text: str,
    *,
    paths: list | tuple = (),
    external_names: list | tuple | set | frozenset = (),
    max_print_line: int | None = MAX_PRINT_LINE,
) -> str:
    """A transcript reduced to the behavior the suites compare.

    Host paths, dates, version numbers, line numbers and TeX's memory report
    are the things that change between runs and hosts; they are replaced by
    the same shapes the LaTeX2e `.tlg` files use (`....-..-..`, `v...`,
    `line ...`).  The transformation is applied to both sides of a
    comparison, so a pattern that already appears in a `.tlg` stays stable.
    The rules mirror l3build's `normalize_log` (the reference suite's own
    normalizer): `OMIT`/`TIMO` blocks are skipped, `.fd` trace blocks are
    dropped, `l.<N> ` becomes `l. ...`, wrapped lines are joined at
    `max_print_line`, and register allocations/box dumps are masked.
    `external_names` lists files resolved from external input directories
    (texmf/dependencies); Prelum logs those as `./name`, while l3build logs
    their absolute paths and normalizes them to `../name`.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    external = {str(name) for name in external_names if name}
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
    out: list[str] = []
    lastline = ""
    drop_fd = False
    skipping = False

    def flush(raw: str) -> str | None:
        """Normalize one logical line; None drops it."""
        nonlocal drop_fd
        if drop_fd:
            if ")" in raw:
                drop_fd = False
            return None
        line = raw.rstrip()
        if line.startswith("just a message  > "):
            line = line[len("just a message  > "):]
        # l3build strips the l.<N> line number before deciding on wrapping.
        line = re.sub(r"^l\.\d+ ", "l. ...", line)
        line = re.sub(r"^l\.\d+$", "l. ...", line)
        for prefix in prefixes:
            line = line.replace(prefix, "")
        line = _DATE.sub("....-..-..", line)
        line = _VERSION.sub("v...", line)
        line = _CLASSIC_VERSION.sub("v...", line)
        for pattern, replacement in _LINE_RULES:
            line = pattern.sub(replacement, line)
        # LaTeX wraps a continuation line as `(Font)             12.`.
        line = re.sub(r"^(\([A-Za-z0-9_]+\))(\s+)\d+\.$", r"\1\2....", line)
        line = line.replace("(./", "(").replace("(.\\", "(")
        for pattern, replacement in _PATH_RULES:
            line = pattern.sub(replacement, line)
        line = _mark_external_paths(line, external)
        if _XETEX_SPECIAL.match(line):
            path_re = re.compile(_PATH_PATTERN)
            line = path_re.sub(r"../\1", line)
        if ".enc}" in line:
            line = _ENC_PATH.sub("", line)
        line = _OPEN_SEPARATORS.sub("(", line)
        line = re.sub(r"^ *\[(\d)", r"[\1", line)
        line = re.sub(r"^ *\(", "(", line)
        if _FD_LINE.match(line):
            drop_fd = True
            return None
        line = line.replace(
            "cm, mm, dd, cc, bp, or sp", "cm, mm, dd, cc, nd, nc, bp, or sp"
        )
        line = line.replace(
            "em, ex, zw, zh, in, pt, pc,", "em, ex, in, pt, pc,"
        )
        line = line.replace(
            "cm, mm, dd, cc, bp, H, Q, or sp;",
            "cm, mm, dd, cc, nd, nc, bp, or sp;",
        )
        line = line.replace("\\csname\\endcsname ", "\\csname\\endcsname")
        if _REGISTER_LINE.match(line):
            kind = _REGISTER_LINE.match(line).group(1)
            if kind in _REGISTER_TYPES:
                line = re.sub(r"\d+$", "...", line)
        if _BOX_LINE.match(line):
            line = re.sub(r"\d+=", "...=", line)
        if any(pattern.match(line) for pattern in _SPECIAL_DROPS):
            return None
        # A few remaining l3build tidy-ups (Lua function ids, cache wording).
        if line.startswith("Lua function"):
            line = re.sub(r"= \d+$", "= ...", line)
            line = re.sub(r"= \d+\)", "= ...)", line)
        if "luacall" in line:
            line = re.sub(r"luacall \d+\.", "luacall ....", line)
        line = line.replace("save cache:", "load cache:")
        # Tidy control characters to TeX's ^^ notation.
        line = "".join(
            "^^" + chr(64 + ord(char))
            if ord(char) < 32
            else ("^^?" if ord(char) == 127 else char)
            for char in line
        )
        line = line.rstrip()
        if any(pattern.search(line) for pattern in _MEMORY_NOISE):
            return None
        return line

    for raw in lines:
        line = raw.rstrip("\r")
        if line == "END-TEST-LOG" or re.match(
            r"^Here is how much of .*TeX's memory you used:", line
        ):
            break
        if line in ("OMIT", "just a message  > OMIT"):
            skipping = True
            continue
        if line.startswith(")") and line[1:].strip() == "TIMO":
            skipping = False
            continue
        if line == "TIMO" or line == "just a message  > TIMO":
            skipping = False
            continue
        if skipping:
            continue
        if drop_fd:
            if ")" in line:
                drop_fd = False
            continue
        if line.startswith("just a message  > "):
            line = line[len("just a message  > "):]
        line = re.sub(r"^l\.\d+ ", "l. ...", line)
        line = re.sub(r"^l\.\d+$", "l. ...", line)
        # Wrap only the raw line, before date/path/register rewrites can
        # change its width (l3build's order).
        if (
            max_print_line
            and len(line) == max_print_line
            and not line.endswith("...")
        ):
            lastline = lastline + line
            continue
        if lastline:
            line = lastline + line
            lastline = ""
            # The pending prefix was already line-number normalized.
            pending = True
        else:
            pending = False
        normalized = flush(line)
        if normalized is not None:
            if normalized:
                out.append(normalized)
    if lastline:
        normalized = flush(lastline)
        if normalized:
            out.append(normalized)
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


def ledger_newline(path: pathlib.Path) -> str:
    """The existing ledger's line ending, so a rewrite keeps its bytes' style."""
    if not path.exists():
        return "\n"
    data = path.read_bytes()[:4096]
    if b"\r\n" in data:
        return "\r\n"
    if b"\r" in data:
        return "\r"
    return "\n"


def write_ledger(path: pathlib.Path, suite: str, cases) -> None:
    newline = ledger_newline(path)
    header = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("#"):
                break
            header.append(line)
    if not header:
        header = LEDGER_HEADER.format(suite=suite).rstrip("\n").split("\n")
    lines = header + sorted(set(cases))
    with path.open("w", encoding="utf-8", newline="") as out:
        out.write(newline.join(lines) + newline)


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
    explicit maintainer action that removes entries that now pass from an
    existing ledger; it never drops unrun entries and refuses to add a new
    failure (fix the engine or transcript instead).  A missing or empty
    ledger may still be seeded explicitly.  It is never the default.
    """
    extra = "".join(f"; {note}" for note in notes or [])
    if record:
        existing = set(load_ledger(ledger_path))
        new = sorted(set(failed) - existing)
        if existing and new:
            for case in new[:5]:
                print(f"   new failure {case}: {failed[case]}")
            print(
                f"FAIL {suite}: refusing to record {len(new)} new "
                f"failure{'s' if len(new) != 1 else ''}, first {new[0]}: "
                f"{failed[new[0]]}"
            )
            return 1
        updated = (existing - seen) | set(failed)
        write_ledger(ledger_path, suite, updated)
        passed = len(seen) - len(failed)
        removed = len(existing - updated) if existing else 0
        print(
            f"ok   {suite}: {passed} passed, {len(failed)} known failures recorded"
            f"{f', {removed} removed' if removed else ''}{extra}"
        )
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
