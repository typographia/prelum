#!/usr/bin/env python3
"""Measure one or more Prelum builds: wall time, peak RSS, counters and sizes.

The benchmark is deliberately host-agnostic: it runs the release CLI on the
generated document plus the LaTeX article by default (or a document given
with --doc), repeats it
--runs times, and writes a JSON report with median/min/max wall seconds, peak
RSS from /usr/bin/time, output bytes/sha256 and optional engine counters from
PRELUM_TIMING.

Usage:
    tools/bench.py [--cli PATH] [--runs N] [--json FILE] [--timing]
                   [--baseline FILE] [--tolerance 0.05]
                   [--seconds-tolerance F] [--rss-tolerance F]
                   [--doc FILE] [--target svg|dvi|xdv] [--outlines]
                   [--font-dir DIR ...] [--input-dir DIR ...]
                   [--case NAME ...] [--print]

`--baseline` compares a new report with a schema-1 JSON baseline.  Output
bytes, output SHA-256 and engine counters must match exactly; the noisy
metrics median seconds and peak RSS may grow by a relative tolerance
(default 5%).  `--tolerance` overrides both noisy limits, while
`--seconds-tolerance`/`--rss-tolerance` override one metric; otherwise the
baseline's `tolerances` (per metric) or `tolerance` field is used.

Cases:
    generated-dvi   generated 1200-paragraph document, -T dvi
    generated-svg   same document, -T svg --outlines
    article-dvi     corpus/latex2e/article.tex with the generated latex.fmt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import statistics
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE_SCHEMA = 1
DEFAULT_TOLERANCE = 0.05
NOISY_METRICS = ("seconds.median", "rss_kb")
DEFAULT_FONTS = [
    pathlib.Path("/usr/share/texlive/texmf-dist/fonts/tfm/public/cm"),
    pathlib.Path("/usr/share/texlive/texmf-dist/fonts/type1/public/amsfonts/cm"),
]
TIME = pathlib.Path("/usr/bin/time")


def cli_path(given: str | None) -> pathlib.Path:
    if given:
        return pathlib.Path(given)
    exe = ROOT / "target" / "release" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--release", "-p", "prelum-cli", "--features", "lua"],
            cwd=ROOT,
            check=True,
        )
    return exe


def generated_document(work: pathlib.Path, paragraphs: int = 1200) -> pathlib.Path:
    work.mkdir(parents=True, exist_ok=True)
    doc = work / "bench-1200.tex"
    body = "".join("Hello world.\\par\n" for _ in range(paragraphs))
    doc.write_text(
        "\\font\\tenrm=cmr10 at 10pt\n"
        "\\tenrm\\baselineskip=12pt\\parindent=0pt\\hsize=300pt\n"
        + body
        + "\\end\n",
        encoding="utf-8",
    )
    return doc


def sha256(path: pathlib.Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_counters(text: str) -> dict[str, int] | None:
    """The last PRELUM_TIMING line, as integer counters."""
    match = re.search(
        r"prelum: (\d+) steps, .*? expanding, save (\d+), groups (\d+), "
        r"assigns (\d+), scanned (\d+)",
        text,
    )
    if not match:
        return None
    return {
        "steps": int(match.group(1)),
        "save": int(match.group(2)),
        "groups": int(match.group(3)),
        "assigns": int(match.group(4)),
        "scanned": int(match.group(5)),
    }


def run_once(
    command: list[str], cwd: pathlib.Path, timeout: float,
    extra_env: dict[str, str] | None = None,
) -> tuple[float, int | None, int, str]:
    """Run one build; return elapsed seconds, peak RSS kB, exit code, output."""
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    if TIME.exists() and os.name != "nt":
        import tempfile

        handle, name = tempfile.mkstemp(prefix="prelum-time-", suffix=".txt")
        os.close(handle)
        try:
            wrapped = [str(TIME), "-v", "-o", name, "--", *command]
            start = time.perf_counter()
            done = subprocess.run(
                wrapped,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            elapsed = time.perf_counter() - start
            text = pathlib.Path(name).read_text(encoding="utf-8", errors="replace")
            match = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
            rss = int(match.group(1)) if match else None
            return elapsed, rss, done.returncode, (done.stdout + done.stderr).strip()
        finally:
            pathlib.Path(name).unlink(missing_ok=True)
    start = time.perf_counter()
    done = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout
    )
    return (
        time.perf_counter() - start,
        None,
        done.returncode,
        (done.stdout + done.stderr).strip(),
    )


def make_command(
    binary: pathlib.Path,
    document: pathlib.Path,
    target: str,
    work: pathlib.Path,
    fonts: list[pathlib.Path],
    inputs: list[pathlib.Path],
    outlines: bool,
    format_path: pathlib.Path | None = None,
) -> tuple[list[str], pathlib.Path]:
    output = work / (document.stem + "." + target)
    command = [
        str(binary),
        str(document),
        "-T",
        target,
        "-o",
        str(output),
        "--output-directory",
        str(work),
    ]
    if outlines:
        command.append("--outlines")
    if format_path is not None:
        command += ["--format", str(format_path)]
    for directory in fonts:
        if directory.is_dir():
            command += ["--font-dir", str(directory)]
    for directory in inputs:
        if directory.is_dir():
            command += ["--input-dir", str(directory)]
    return command, output


def bench_case(
    name: str,
    binary: pathlib.Path,
    work: pathlib.Path,
    args: argparse.Namespace,
) -> dict:
    fonts = list(args.font_dir)
    inputs = list(args.input_dir)
    target = args.target
    outlines = args.outlines
    format_path = None
    if name == "generated-dvi":
        document = generated_document(work)
        target, outlines = "dvi", False
    elif name == "generated-svg":
        document = generated_document(work)
        target, outlines = "svg", True
    elif name == "article-dvi":
        document = ROOT / "corpus" / "latex2e" / "article.tex"
        target, outlines = "dvi", False
        candidate = ROOT / "target" / "latex-testfiles" / "latex.fmt"
        if not candidate.is_file():
            candidate = ROOT / "target" / "latex.fmt"
        if candidate.is_file():
            format_path = candidate
        else:
            return {"case": name, "skipped": f"missing latex format ({candidate})"}
        latex_root = ROOT.parent / "refs" / "macros" / "latex2e"
        for directory in (
            ROOT / "target" / "latex",
            latex_root / "base",
            latex_root / "support",
            latex_root / "texmf" / "tex" / "latex" / "l3kernel",
            latex_root / "texmf" / "tex" / "latex" / "l3packages",
            latex_root / "texmf" / "tex" / "latex" / "latexconfig",
            latex_root / "texmf" / "tex" / "generic" / "unicode-data",
        ):
            if directory.is_dir():
                inputs.append(directory)
    else:
        if args.doc is None:
            return {"case": name, "skipped": "use --doc for a custom case"}
        document = pathlib.Path(args.doc)
        target = args.target
        outlines = args.outlines
    if not document.is_file():
        return {"case": name, "skipped": f"missing document {document}"}
    if not fonts:
        fonts = [directory for directory in DEFAULT_FONTS if directory.is_dir()]
    work.mkdir(parents=True, exist_ok=True)
    command, output = make_command(
        binary, document, target, work, fonts, inputs, outlines, format_path
    )
    seconds: list[float] = []
    rss: list[int] = []
    codes: list[int] = []
    logs: list[str] = []
    counters = None
    extra_env = {"PRELUM_TIMING": "1"} if args.timing else None
    for _ in range(args.runs):
        output.unlink(missing_ok=True)
        elapsed, peak, code, text = run_once(command, work, args.timeout, extra_env)
        seconds.append(elapsed)
        if peak is not None:
            rss.append(peak)
        codes.append(code)
        logs.append(text[-400:])
        if args.timing:
            counters = parse_counters(text)
    status = 0 if all(code == 0 for code in codes) else 1
    result = {
        "case": name,
        "document": str(document),
        "target": target,
        "command": command,
        "runs": len(seconds),
        "seconds": {
            "median": round(statistics.median(seconds), 4),
            "min": round(min(seconds), 4),
            "max": round(max(seconds), 4),
        },
        "rss_kb": max(rss) if rss else None,
        "output_bytes": output.stat().st_size if output.is_file() else None,
        "output_sha256": sha256(output),
        "exit_code": status,
    }
    if counters is not None:
        result["counters"] = counters
    if status != 0:
        result["log_tail"] = logs[-1]
    return result


def engine_metadata(binary: pathlib.Path) -> dict:
    version = None
    try:
        done = subprocess.run(
            [str(binary), "--help"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        lines = (done.stdout + "\n" + done.stderr).splitlines()
        version = next((line.strip() for line in lines if line.strip()), None)
    except (OSError, subprocess.SubprocessError):
        pass
    return {
        "engine_sha256": sha256(binary),
        "engine_bytes": binary.stat().st_size,
        "engine_version": version,
    }


def validate_baseline(data: object, source: str = "baseline") -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{source}: must be a JSON object")
    if data.get("schema") != BASELINE_SCHEMA:
        raise ValueError(
            f"{source}: unsupported schema {data.get('schema')!r} "
            f"(expected {BASELINE_SCHEMA})"
        )
    results = data.get("results")
    if not isinstance(results, list):
        raise ValueError(f"{source}: results must be a list")
    for index, result in enumerate(results):
        if not isinstance(result, dict):
            raise ValueError(f"{source}: result {index} must be an object")
        if not isinstance(result.get("case"), str) or not result["case"]:
            raise ValueError(f"{source}: result {index} needs a case name")
    for field in ("tolerance",):
        value = data.get(field)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value < 0
        ):
            raise ValueError(f"{source}: {field} must be a non-negative number")
    tolerances = data.get("tolerances")
    if tolerances is not None:
        if not isinstance(tolerances, dict):
            raise ValueError(f"{source}: tolerances must be an object")
        for metric, value in tolerances.items():
            if metric not in NOISY_METRICS:
                raise ValueError(
                    f"{source}: tolerance for unknown or exact metric {metric!r}"
                )
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
            ):
                raise ValueError(
                    f"{source}: tolerance for {metric} must be a non-negative number"
                )
    return data


def load_baseline(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read baseline {path}: {exc}") from exc
    return validate_baseline(data, str(path))


def resolve_tolerance(
    baseline: dict,
    metric: str,
    tolerance: float | None = None,
    tolerances: dict[str, float] | None = None,
) -> float:
    if tolerances is not None and metric in tolerances:
        return tolerances[metric]
    if tolerance is not None:
        return tolerance
    named = baseline.get("tolerances")
    if isinstance(named, dict) and metric in named:
        return float(named[metric])
    if "tolerance" in baseline and baseline["tolerance"] is not None:
        return float(baseline["tolerance"])
    return DEFAULT_TOLERANCE


def compare_reports(
    current: dict,
    baseline: dict,
    tolerance: float | None = None,
    tolerances: dict[str, float] | None = None,
) -> list[str]:
    """Metric regressions of `current` against a recorded `baseline` report.

    Noisy metrics (`seconds.median`, `rss_kb`) regress when they grow by more
    than the resolved relative tolerance: a per-metric CLI override, the
    `tolerance` argument, the baseline's `tolerances[metric]` or its
    `tolerance`, else 5%.  Deterministic metrics must match exactly: output
    bytes, output SHA-256 and counters (when both reports carry them).  A
    zero time/RSS baseline requires current to stay zero.  Cases absent from
    either report are not failures.
    """
    old = {result.get("case"): result for result in baseline.get("results", [])}
    problems: list[str] = []
    for result in current.get("results", []):
        name = result.get("case")
        prior = old.get(name)
        if prior is None:
            continue
        if "skipped" in result:
            if "skipped" not in prior:
                problems.append(f"{name}: skipped now ({result['skipped']})")
            continue
        if "skipped" in prior:
            continue
        for metric, now, before in (
            ("seconds.median", result.get("seconds", {}).get("median"),
             prior.get("seconds", {}).get("median")),
            ("rss_kb", result.get("rss_kb"), prior.get("rss_kb")),
        ):
            if now is None or before is None:
                continue
            if before == 0:
                if now != 0:
                    problems.append(f"{name}: {metric} {before} -> {now}")
                continue
            growth = (now - before) / before
            limit = resolve_tolerance(baseline, metric, tolerance, tolerances)
            if growth > limit:
                problems.append(
                    f"{name}: {metric} {before} -> {now} (+{growth:.1%})"
                )
        before_bytes = prior.get("output_bytes")
        now_bytes = result.get("output_bytes")
        if before_bytes is not None and now_bytes != before_bytes:
            problems.append(f"{name}: output_bytes {before_bytes} -> {now_bytes}")
        before_sha = prior.get("output_sha256")
        now_sha = result.get("output_sha256")
        if before_sha is not None and now_sha != before_sha:
            problems.append(f"{name}: output_sha256 changed")
        if "counters" in result and "counters" in prior:
            prior_counters = prior["counters"]
            now_counters = result["counters"]
            for key in sorted(set(prior_counters) | set(now_counters)):
                before = prior_counters.get(key)
                now = now_counters.get(key)
                if now != before:
                    problems.append(f"{name}: counter {key} {before} -> {now}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "bench"))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--json")
    parser.add_argument("--timing", action="store_true",
                        help="set PRELUM_TIMING=1 and record the engine counters")
    parser.add_argument("--baseline", type=pathlib.Path, default=None,
                        help="compare the report with a recorded JSON baseline")
    parser.add_argument("--tolerance", type=float, default=None,
                        help="maximum relative regression for noisy metrics "
                             "(default 5%% or baseline tolerance; overrides baseline)")
    parser.add_argument("--seconds-tolerance", type=float, default=None,
                        help="override the median-seconds tolerance with --baseline")
    parser.add_argument("--rss-tolerance", type=float, default=None,
                        help="override the peak-RSS tolerance with --baseline")
    parser.add_argument("--doc")
    parser.add_argument("--target", choices=["svg", "dvi", "xdv"], default="dvi")
    parser.add_argument("--outlines", action="store_true")
    parser.add_argument("--font-dir", action="append", type=pathlib.Path, default=[])
    parser.add_argument("--input-dir", action="append", type=pathlib.Path, default=[])
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--print", dest="show", action="store_true",
                        help="print the JSON report to stdout as well")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    for flag, value in (
        ("--tolerance", args.tolerance),
        ("--seconds-tolerance", args.seconds_tolerance),
        ("--rss-tolerance", args.rss_tolerance),
    ):
        if value is not None and value < 0:
            parser.error(f"{flag} must be non-negative")
    binary = cli_path(args.cli)
    if not binary.is_file():
        print(f"bench: no prelum binary at {binary}", file=sys.stderr)
        return 2
    work = pathlib.Path(args.work).resolve()
    cases = args.case or (
        ["custom"]
        if args.doc
        else ["generated-dvi", "generated-svg", "article-dvi"]
    )
    results = [bench_case(name, binary, work, args) for name in cases]
    metadata = engine_metadata(binary)
    metadata["runs"] = args.runs
    metadata["timing_counters"] = bool(args.timing)
    report = {
        "schema": BASELINE_SCHEMA,
        "cli": str(binary),
        "metadata": metadata,
        "results": results,
    }
    if args.baseline is not None:
        if not args.baseline.is_file():
            print(f"bench: missing baseline {args.baseline}", file=sys.stderr)
            return 2
        try:
            baseline = load_baseline(args.baseline)
        except ValueError as exc:
            print(f"bench: {exc}", file=sys.stderr)
            return 2
        overrides: dict[str, float] = {}
        if args.seconds_tolerance is not None:
            overrides["seconds.median"] = args.seconds_tolerance
        if args.rss_tolerance is not None:
            overrides["rss_kb"] = args.rss_tolerance
        regressions = compare_reports(
            report, baseline, args.tolerance, overrides or None
        )
        report["regressions"] = regressions
        for line in regressions:
            print(f"REGRESSION {line}", file=sys.stderr)
    text = json.dumps(report, indent=2)
    if args.json:
        path = pathlib.Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    if args.show or not args.json:
        print(text)
    failed = [r for r in results if r.get("exit_code", 0) not in (0, None)]
    return 1 if failed or report.get("regressions") else 0


if __name__ == "__main__":
    sys.exit(main())
