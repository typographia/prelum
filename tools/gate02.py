#!/usr/bin/env python3
"""GATE-02 reference gate matrix: opt-in bundles and the J-item gates.

One command that surveys and runs the GATE-02 reference items through the
existing tools rather than duplicating them:

  bundle:firstaid        latex-testfiles.py required/firstaid (build, config-TU)
  bundle:latex-lab       latex-testfiles.py required/latex-lab (pdfTeX configs)
  bundle:cyrillic        latex-testfiles.py required/cyrillic (build)
  j2-trip-dvi            trip.py --dvi (two-pass trip DVI command stream)
  j7-pdf-oracle          pdf-oracle.py (Prelum SVG vs PDF pixels)
  j9-luatex-corpus       luatex-tests.py (reference LuaTeX tests)
  j9-lua-replay          lua-replay.py (recorded machine reads repeat)
  j10-xdv-parity         xdv-parity.py (Prelum XDV vs XeTeX XDV pixels)
  j11-images             image-corpus.py (bounded pdftex image fixtures + direct specials)
  j12-shaping            package-matrix.py fontspec/unicode-math/polyglossia
  j13-incremental-replay edit-replay.py --warm --check-final
  j14-fuzz               paragraph-fuzz.py deterministic seed/count

Every entry prints a visible SKIP with the missing prerequisite or a failure
line; any FAIL makes the command exit nonzero.  `--strict-skips` turns every
skip into a failure.  `--json PATH` writes a deterministic JSON report (`-`
writes it to stdout and human output to stderr).

Opt-in LaTeX bundles keep their own ledgers under
`tools/gate02-baselines/<name>.baseline`; record one explicitly with
`tools/latex-testfiles.py --bundle ... --baseline ... --record`.

Usage:
    tools/gate02.py [--only ID ...] [--list] [--json PATH] [--strict-skips]
                    [--cli PATH] [--work DIR] [--limit N] [--jobs N]
                    [--fuzz-seed N] [--fuzz-count N] [--xdv-mode MODE]
                    [--renderer NAME] [--dpi N] [--log-mode MODE]
                    [--latex-lab-config NAME ...] [--no-build-format]
                    [--timeout SECONDS] [--build-timeout SECONDS]
                    [--run-timeout SECONDS]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
TOOLS = ROOT / "tools"
REFS = texref.REFS
LATEX = REFS / "macros/latex2e"
BASELINE_DIR = TOOLS / "gate02-baselines"
DEFAULT_TIMEOUT = 1800.0
LUA_FEATURE_MESSAGE = "needs a build with the `lua` feature"
# The pdfTeX-backed latex-lab configs.  The luatex-only configs
# (config-math-luatex, config-OR-luatex, config-table-luatex) wait on the
# LuaTeX engine mapping in latex-testfiles.py and are reported by j9.
LATEX_LAB_CONFIGS = (
    "build",
    "config-OR",
    "config-math",
    "config-sec",
    "config-toc",
    "config-block",
    "config-graphic",
    "config-minipage",
    "config-float",
    "config-footnote",
    "config-bib",
    "config-LM-tagging",
    "config-table-pdftex",
    "config-title",
    "config-firstaid",
)
BUNDLES = (
    (
        "bundle:firstaid",
        "opt-in bundle required/firstaid (build + config-TU)",
        "required/firstaid",
        ("build", "config-TU"),
        "firstaid.baseline",
    ),
    (
        "bundle:latex-lab",
        "opt-in bundle required/latex-lab (pdfTeX configs)",
        "required/latex-lab",
        LATEX_LAB_CONFIGS,
        "latex-lab.baseline",
    ),
    (
        "bundle:cyrillic",
        "opt-in bundle required/cyrillic (build)",
        "required/cyrillic",
        ("build",),
        "cyrillic.baseline",
    ),
)


@dataclasses.dataclass(frozen=True)
class Entry:
    id: str
    label: str
    command: tuple[str, ...] = ()
    skip_reason: str | None = None
    requires_lua: bool = False
    lua_cli: str | None = None


@dataclasses.dataclass(frozen=True)
class Result:
    id: str
    label: str
    status: str
    command: tuple[str, ...]
    exit_code: int | None = None
    reason: str = ""
    skips: tuple[str, ...] = ()

    def as_json(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "status": self.status,
            "command": list(self.command),
            "exit_code": self.exit_code,
            "reason": self.reason,
            "skips": list(self.skips),
        }


def resolve_cli(given: str | None) -> pathlib.Path | None:
    if given:
        return pathlib.Path(given).resolve()
    for profile in ("release", "debug"):
        candidate = ROOT / "target" / profile / (
            "prelum.exe" if sys.platform == "win32" else "prelum"
        )
        if candidate.is_file():
            return candidate
    return None


def work_dir(base: str | None, name: str) -> pathlib.Path | None:
    if not base:
        return None
    return pathlib.Path(base).resolve() / name.replace(":", "-")


def lua_feature_reason(
    binary: pathlib.Path, timeout: float = 30.0
) -> str | None:
    """Why the CLI cannot run `--lua`, or None when the feature is present."""
    with tempfile.TemporaryDirectory(prefix="prelum-gate02-lua-") as scratch:
        probe = pathlib.Path(scratch) / "probe.tex"
        probe.write_text("\\end\n", encoding="ascii")
        record = texref.run(
            binary,
            [
                str(probe),
                "--lua",
                "--output-directory",
                scratch,
                "--jobname",
                "probe",
            ],
            timeout=timeout,
        )
    output = record.stdout + record.stderr
    if record.timed_out:
        return f"Prelum CLI `--lua` probe timed out after {timeout:g}s"
    if LUA_FEATURE_MESSAGE in output:
        return (
            f"Prelum CLI at {binary} lacks the `lua` feature "
            "(cargo build -p prelum-cli --features lua)"
        )
    if "unknown option" in output.lower() or "unrecognized" in output.lower():
        return f"Prelum CLI at {binary} does not accept `--lua`: {output.strip()[:120]}"
    return None


def bundle_prerequisite(bundle: str) -> str | None:
    directory = LATEX / bundle
    if not (directory / "build.lua").is_file():
        return f"no LaTeX bundle build.lua at {directory}"
    return None


def split_values(values: list[str]) -> list[str]:
    """Flatten repeatable/comma-separated option values, preserving order."""
    result: list[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in result:
                result.append(part)
    return result


def seconds(value: float) -> str:
    return f"{value:g}"


def build_entries(args) -> list[Entry]:
    entries: list[Entry] = []
    cli = resolve_cli(args.cli)
    baseline_root = (
        pathlib.Path(args.baseline_dir).resolve()
        if args.baseline_dir
        else BASELINE_DIR
    )
    latex_lab_configs = split_values(getattr(args, "latex_lab_config", None) or [])
    build_timeout = getattr(args, "build_timeout", None)
    run_timeout = getattr(args, "run_timeout", None)

    for ident, label, bundle, configs, baseline_name in BUNDLES:
        if ident == "bundle:latex-lab" and latex_lab_configs:
            configs = tuple(latex_lab_configs)
        command = [
            sys.executable,
            str(TOOLS / "latex-testfiles.py"),
            "--bundle",
            bundle,
        ]
        for config in configs:
            command += ["--config", config]
        command += ["--baseline", str(baseline_root / baseline_name)]
        if cli is not None:
            command += ["--cli", str(cli)]
        if args.limit:
            command += ["--limit", str(args.limit)]
        if args.jobs:
            command += ["--jobs", str(args.jobs)]
        if args.no_build_format:
            command += ["--no-build-format"]
        if build_timeout is not None:
            command += ["--build-timeout", seconds(build_timeout)]
        if run_timeout is not None:
            command += ["--run-timeout", seconds(run_timeout)]
        work = work_dir(args.work, ident)
        if work is not None:
            command += ["--work", str(work)]
        entries.append(
            Entry(ident, label, tuple(command), bundle_prerequisite(bundle))
        )

    trip_command = [sys.executable, str(TOOLS / "trip.py"), "--dvi"]
    if cli is not None:
        trip_command += ["--cli", str(cli)]
    if run_timeout is not None:
        trip_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j2-trip-dvi")
    if work is not None:
        trip_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j2-trip-dvi",
            "J2 trip DVI command parity against pdftex",
            tuple(trip_command),
        )
    )

    oracle_command = [sys.executable, str(TOOLS / "pdf-oracle.py")]
    if cli is not None:
        oracle_command += ["--cli", str(cli)]
    if args.renderer:
        oracle_command += ["--renderer", args.renderer]
    dpi = getattr(args, "dpi", None)
    if dpi:
        oracle_command += ["--dpi", str(dpi)]
    if run_timeout is not None:
        oracle_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j7-pdf-oracle")
    if work is not None:
        oracle_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j7-pdf-oracle",
            "J7 PDF/SVG pixel oracle on one deterministic Scene",
            tuple(oracle_command),
        )
    )

    luatex_command = [sys.executable, str(TOOLS / "luatex-tests.py")]
    if cli is not None:
        luatex_command += ["--cli", str(cli)]
    if run_timeout is not None:
        luatex_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j9-luatex-corpus")
    if work is not None:
        luatex_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j9-luatex-corpus",
            "J9 LuaTeX reference corpus (luatex-tests; config-TU via latex-testfiles --luatex)",
            tuple(luatex_command),
            None,
            True,
            str(cli) if cli is not None else None,
        )
    )

    lua_replay_command = [sys.executable, str(TOOLS / "lua-replay.py")]
    if cli is not None:
        lua_replay_command += ["--cli", str(cli)]
    work = work_dir(args.work, "j9-lua-replay")
    if work is not None:
        lua_replay_command += ["--work", str(work)]
    lua_replay_skip = (
        None
        if cli is not None
        else "no prelum binary at target/release/prelum (build prelum-cli --features lua)"
    )
    entries.append(
        Entry(
            "j9-lua-replay",
            "J9 LuaTeX replay determinism (needs CLI --features lua)",
            tuple(lua_replay_command),
            lua_replay_skip,
            True,
            str(cli) if cli is not None else None,
        )
    )

    xdv_command = [
        sys.executable,
        str(TOOLS / "xdv-parity.py"),
        "--mode",
        args.xdv_mode,
    ]
    if cli is not None:
        xdv_command += ["--cli", str(cli)]
    if args.renderer:
        xdv_command += ["--renderer", args.renderer]
    if dpi:
        xdv_command += ["--dpi", str(dpi)]
    if run_timeout is not None:
        xdv_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j10-xdv-parity")
    if work is not None:
        xdv_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j10-xdv-parity",
            "J10 Prelum XDV vs XeTeX XDV rendered pages",
            tuple(xdv_command),
        )
    )

    image_command = [sys.executable, str(TOOLS / "image-corpus.py")]
    if cli is not None:
        image_command += ["--cli", str(cli)]
    if args.baseline_dir:
        image_command += ["--baseline", str(baseline_root / "images.baseline")]
    if run_timeout is not None:
        image_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j11-images")
    if work is not None:
        image_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j11-images",
            "J11 image corpus (bounded pdftex fixtures + direct specials)",
            tuple(image_command),
        )
    )

    shaping_command = [
        sys.executable,
        str(TOOLS / "package-matrix.py"),
        "--file",
        "fontspec",
        "--file",
        "unicode-math",
        "--file",
        "polyglossia",
        "--personality",
        "xetex",
        "--personality",
        "luatex",
        "--compare",
        "log",
        "--baseline",
        str(baseline_root / "shaping.baseline"),
        "--lua",
    ]
    if cli is not None:
        shaping_command += ["--cli", str(cli)]
    if args.limit:
        shaping_command += ["--limit", str(args.limit)]
    if args.jobs:
        shaping_command += ["--jobs", str(args.jobs)]
    if args.no_build_format:
        shaping_command += ["--no-build-format"]
    log_mode = getattr(args, "log_mode", None)
    if log_mode:
        shaping_command += ["--log-mode", log_mode]
    if run_timeout is not None:
        shaping_command += ["--timeout", seconds(run_timeout)]
    work = work_dir(args.work, "j12-shaping")
    if work is not None:
        shaping_command += ["--work", str(work)]
    shaping_skip = None
    if not (ROOT / "corpus/packages/fontspec.tex").is_file():
        shaping_skip = "no shaping documents under corpus/packages/"
    entries.append(
        Entry(
            "j12-shaping",
            "J12 shaping/OTF matrix (fontspec, unicode-math, polyglossia)",
            tuple(shaping_command),
            shaping_skip,
            True,
            str(cli) if cli is not None else None,
        )
    )

    if cli is None:
        replay_skip = "no prelum binary at target/release/prelum (build prelum-cli)"
        replay_command: list[str] = []
    else:
        replay_skip = None
        replay_command = [
            sys.executable,
            str(TOOLS / "edit-replay.py"),
            "--cli",
            str(cli),
            "--target",
            "dvi",
            "--warm",
            "--check-final",
        ]
        if run_timeout is not None:
            replay_command += ["--timeout", seconds(run_timeout)]
        work = work_dir(args.work, "j13-incremental-replay")
        if work is not None:
            replay_command += ["--work", str(work)]
    entries.append(
        Entry(
            "j13-incremental-replay",
            "J13 incremental edit replay (cold/warm/final)",
            tuple(replay_command),
            replay_skip,
        )
    )

    fuzz_skip = None
    if cli is None:
        fuzz_skip = "no prelum binary at target/release/prelum (build prelum-cli)"
    elif texref.resolve_reference(None, "pdftex") is None:
        fuzz_skip = "pdftex not found on PATH"
    elif texref.resolve_reference(None, "dvitype") is None:
        fuzz_skip = "dvitype not found on PATH"
    fuzz_command = (
        sys.executable,
        str(TOOLS / "paragraph-fuzz.py"),
        str(args.fuzz_seed),
        str(args.fuzz_count),
    )
    entries.append(
        Entry(
            "j14-fuzz",
            f"J14 paragraph fuzz (seed {args.fuzz_seed}, {args.fuzz_count} docs)",
            fuzz_command,
            fuzz_skip,
        )
    )
    return entries


def select_entries(entries: list[Entry], only: list[str]) -> list[Entry]:
    if not only:
        return entries
    wanted: set[str] = set()
    for value in only:
        for part in str(value).split(","):
            part = part.strip()
            if part:
                wanted.add(part)
    known = {entry.id for entry in entries}
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"unknown gate id(s): {', '.join(unknown)}")
    return [entry for entry in entries if entry.id in wanted]


def classify(entry: Entry, returncode: int | None, output: str, timed_out: bool) -> Result:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    skips = tuple(line for line in lines if line.startswith("SKIP "))
    if entry.skip_reason:
        return Result(entry.id, entry.label, "SKIP", entry.command, None, entry.skip_reason)
    if timed_out:
        return Result(
            entry.id,
            entry.label,
            "FAIL",
            entry.command,
            returncode,
            "timed out",
            skips,
        )
    if returncode == 43:
        reason = skips[0][5:].strip() if skips else "skipped (exit 43)"
        return Result(entry.id, entry.label, "SKIP", entry.command, returncode, reason, skips)
    if returncode == 0:
        if lines and lines[-1].startswith("SKIP "):
            return Result(
                entry.id,
                entry.label,
                "SKIP",
                entry.command,
                returncode,
                lines[-1][5:].strip(),
                skips,
            )
        detail = lines[-1] if lines else ""
        if skips:
            detail = f"{detail} ({len(skips)} skipped)".strip()
        return Result(entry.id, entry.label, "PASS", entry.command, returncode, detail, skips)
    fail_lines = [line for line in lines if line.startswith("FAIL ")]
    reason = fail_lines[-1][5:].strip() if fail_lines else (lines[-1] if lines else f"exit {returncode}")
    return Result(entry.id, entry.label, "FAIL", entry.command, returncode, reason, skips)


def run_entry(entry: Entry, timeout: float) -> Result:
    if entry.skip_reason:
        return classify(entry, None, "", False)
    if not entry.command:
        return Result(
            entry.id,
            entry.label,
            "SKIP",
            entry.command,
            None,
            "no command configured",
        )
    if entry.requires_lua and entry.lua_cli:
        reason = lua_feature_reason(
            pathlib.Path(entry.lua_cli), timeout=min(timeout, 30.0)
        )
        if reason is not None:
            return Result(
                entry.id,
                entry.label,
                "SKIP",
                entry.command,
                None,
                reason,
            )
    try:
        done = subprocess.run(
            list(entry.command),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        output = ""
        if error.stdout:
            output += error.stdout if isinstance(error.stdout, str) else error.stdout.decode("utf-8", "replace")
        if error.stderr:
            output += "\n" + (error.stderr if isinstance(error.stderr, str) else error.stderr.decode("utf-8", "replace"))
        return classify(entry, None, output, True)
    except OSError as error:
        return Result(entry.id, entry.label, "FAIL", entry.command, None, str(error))
    return classify(entry, done.returncode, done.stdout + "\n" + done.stderr, False)


def build_report(results: list[Result]) -> dict:
    passed = sum(1 for result in results if result.status == "PASS")
    failed = sum(1 for result in results if result.status == "FAIL")
    skipped = sum(1 for result in results if result.status == "SKIP")
    return {
        "tool": "gate02",
        "version": 1,
        "summary": {
            "total": len(results),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
        },
        "entries": [result.as_json() for result in results],
    }


def write_json(report: dict, destination: str) -> None:
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if destination == "-":
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    path = pathlib.Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", default=[], metavar="ID")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--json", dest="json_report", default=None)
    parser.add_argument("--strict-skips", action="store_true")
    parser.add_argument("--cli")
    parser.add_argument("--work", default=None)
    parser.add_argument("--baseline-dir", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=0)
    parser.add_argument("--fuzz-seed", type=int, default=3)
    parser.add_argument("--fuzz-count", type=int, default=2)
    parser.add_argument("--xdv-mode", choices=["rules", "text", "both"], default="both")
    parser.add_argument("--renderer", choices=["poppler", "mupdf", "torcular"], default=None)
    parser.add_argument("--dpi", type=int, default=None)
    parser.add_argument(
        "--log-mode", choices=["auto", "full", "markers"], default=None
    )
    parser.add_argument(
        "--latex-lab-config",
        action="append",
        default=[],
        metavar="NAME",
        help="override the latex-lab configs run by bundle:latex-lab",
    )
    parser.add_argument("--no-build-format", action="store_true")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--build-timeout", type=float, default=None)
    parser.add_argument("--run-timeout", type=float, default=None)
    args = parser.parse_args(argv)
    for name in ("timeout", "build_timeout", "run_timeout"):
        value = getattr(args, name)
        if value is not None and value <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.dpi is not None and args.dpi <= 0:
        parser.error("--dpi must be positive")

    human = sys.stderr if args.json_report == "-" else sys.stdout
    entries = build_entries(args)
    try:
        selected = select_entries(entries, args.only)
    except ValueError as error:
        print(f"FAIL {error}", file=human)
        return 1
    if args.list:
        for entry in selected:
            if entry.skip_reason:
                print(f"{entry.id}: SKIP {entry.skip_reason}", file=human)
            else:
                print(f"{entry.id}: {' '.join(entry.command)}", file=human)
        return 0

    results = [run_entry(entry, args.timeout) for entry in selected]
    width = max((len(result.id) for result in results), default=0)
    for result in results:
        detail = result.reason
        print(f"{result.status:5} {result.id:<{width}}  {detail}", file=human)
    report = build_report(results)
    summary = report["summary"]
    print(
        f"\n{summary['passed']} passed, {summary['skipped']} skipped, "
        f"{summary['failed']} failed",
        file=human,
    )
    if args.json_report:
        write_json(report, args.json_report)
    if summary["failed"]:
        return 1
    skip_lines = [line for result in results for line in result.skips]
    if args.strict_skips and (summary["skipped"] or skip_lines):
        print("--strict-skips: a skipped gate is a failure", file=human)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
