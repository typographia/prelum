#!/usr/bin/env python3
"""GATE-03 focused matrix: microtype/protrusion and PDF-package features.

Runs the focused GATE-03 documents under `corpus/packages/` through the Prelum
CLI and the matching reference engine (`pdflatex`, `xelatex` or `lualatex`):

  microtype group   microtype, protrusion
  pdf group         hyperref, graphics
  all group         every document above

Each case compares the normalized transcript markers (or the whole normalized
log with `--log-mode full`) and, by default, pixels (`Prelum SVG` against the
reference PDF through `tools/svg-pixels.py`).  Failures keep the first log
error context and Rust panic line instead of collapsing to a backtrace note,
so undefined primitives and crashes stay visible.  `--dvi` additionally runs
Prelum with `-T dvi` and checks the DVI against the SVG with
`tools/svg-dvi.py` when `dvitype` is available.

Missing reference engines, packages/classes, reference sources, fonts or
rasterisers are visible `SKIP`s, never silent passes.  Known failures live in
`tools/gate03-baselines/gate03.baseline` (override with `--baseline`); the
ledger may only shrink and `--record` writes the observed failures.

Usage:
    tools/gate03.py [--cli PATH] [--work DIR] [--corpus DIR]
                    [--latex-dir DIR] [--font-dir DIR]
                    [--group all|microtype|pdf] [--file NAME]...
                    [--personality pdftex|xetex|luatex]... [--limit N]
                    [--jobs N] [--compare both|log|pixels] [--dpi N]
                    [--log-mode auto|full|markers] [--dvi]
                    [--baseline PATH] [--record] [--json PATH]
                    [--strict-skips] [--no-build-format] [--lua]
                    [--timeout SECONDS] [--list]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import importlib.util
import json
import os
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref


def _load_package_matrix():
    path = pathlib.Path(__file__).resolve().parent / "package-matrix.py"
    spec = importlib.util.spec_from_file_location("_gate03_package_matrix", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pm = _load_package_matrix()

ROOT = texref.ROOT
TOOLS = ROOT / "tools"
CORPUS = ROOT / "corpus" / "packages"
BASELINE_DIR = TOOLS / "gate03-baselines"
DEFAULT_BASELINE = BASELINE_DIR / "gate03.baseline"
SVG_PIXELS = TOOLS / "svg-pixels.py"
SVG_DVI = TOOLS / "svg-dvi.py"

GROUPS = {
    "microtype": ("microtype", "protrusion"),
    "pdf": ("hyperref", "graphics"),
    "all": ("microtype", "protrusion", "hyperref", "graphics"),
}
DEFAULT_GROUP = "all"
PERSONALITIES = pm.PERSONALITIES
REFERENCE_ENGINE = pm.REFERENCE_ENGINE


@dataclasses.dataclass
class CaseResult:
    case_id: str
    document: str
    personality: str
    reference: str
    status: str = "fail"
    reason: str = ""
    checks: dict = dataclasses.field(default_factory=dict)
    missing_packages: list = dataclasses.field(default_factory=list)
    missing_classes: list = dataclasses.field(default_factory=list)
    known_failure: bool = False
    new_failure: bool = False
    panic: str = ""
    first_error: str = ""
    stderr_detail: str = ""
    reference_markers: str | None = None

    @classmethod
    def from_case(cls, case) -> "CaseResult":
        return cls(
            case_id=case.id,
            document=case.document.stem,
            personality=case.personality,
            reference=case.reference,
        )

    def as_json(self) -> dict:
        return {
            "id": self.case_id,
            "document": self.document,
            "personality": self.personality,
            "reference": self.reference,
            "status": self.status,
            "reason": self.reason,
            "checks": self.checks,
            "missing_packages": list(self.missing_packages),
            "missing_classes": list(self.missing_classes),
            "known_failure": self.known_failure,
            "new_failure": self.new_failure,
            "panic": self.panic,
            "first_error": self.first_error,
            "stderr_detail": self.stderr_detail,
            "reference_markers": self.reference_markers,
        }


def run_command(
    command: list,
    *,
    cwd: pathlib.Path | None = None,
    env: dict | None = None,
    timeout: float | None = None,
) -> texref.RunRecord:
    binary = pathlib.Path(str(command[0]))
    return texref.run(
        binary,
        [str(part) for part in command[1:]],
        cwd=cwd,
        env=env,
        timeout=timeout,
    )


def read_text(path: pathlib.Path) -> str | None:
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def clean_dir(path: pathlib.Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def extract_panic(record: texref.RunRecord) -> str:
    lines = [
        line.strip()
        for stream in (record.stderr, record.stdout)
        for line in stream.splitlines()
        if line.strip()
    ]
    for index, line in enumerate(lines):
        marker = "panicked at "
        if marker not in line:
            continue
        head = line[line.index(marker) :]
        message = ""
        for following in lines[index + 1 :]:
            if following.startswith(("stack backtrace:", "note:")):
                break
            message = following
            break
        return f"{head} {message}".strip()[:300]
    return ""


def diagnostic_detail(record: texref.RunRecord) -> str:
    panic = extract_panic(record)
    if panic:
        return panic
    lines = [
        line.strip()
        for stream in (record.stderr, record.stdout)
        for line in stream.splitlines()
        if line.strip()
    ]
    for line in lines:
        if not line.startswith("note:"):
            return line[:240]
    return f"exit {record.returncode}"


def first_log_error(text: str) -> str:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("!"):
            continue
        parts = [stripped]
        for following in lines[index + 1 : index + 5]:
            piece = following.strip()
            if not piece:
                continue
            if piece.startswith("!"):
                break
            parts.append(piece)
            if len(parts) >= 3:
                break
        return " | ".join(parts)[:320]
    return ""


def compare_transcripts(
    ours_text: str,
    reference_text: str,
    *,
    paths: list | tuple = (),
    mode: str = "auto",
) -> tuple[bool, str]:
    return pm.compare_transcripts(ours_text, reference_text, paths=paths, mode=mode)


def reference_markers(
    reference_text: str,
    *,
    paths: list | tuple = (),
) -> str | None:
    normalized = texref.normalize_transcript(reference_text, paths=paths)
    return pm.extract_marked_region(normalized)


def font_program_args() -> list[str]:
    """The map and encoding files a TeX Live font program name needs.

    A font the map names can live under a different file name
    (`rm-lmr10` -> `lmr10.pfb`) and carry an encoding (`lm-rm.enc`); the
    reference engines read the system map through kpathsea, while Prelum
    takes the same map and encoding directories as the pgf gates do.
    """
    args: list[str] = []
    for mapping in (
        "/var/lib/texmf/fonts/map/pdftex/updmap/pdftex.map",
        "/usr/share/texlive/texmf-dist/fonts/map/dvips/tetex/psfonts.map",
        "/usr/share/texmf/fonts/map/dvips/lm/lm.map",
    ):
        if pathlib.Path(mapping).is_file():
            args += ["--map-file", mapping]
            break
    seen: set[pathlib.Path] = set()
    for root_name in (
        "/usr/share/texmf/fonts/enc",
        "/usr/share/texlive/texmf-dist/fonts/enc",
        "/usr/local/texlive/texmf-dist/fonts/enc",
    ):
        root = pathlib.Path(root_name)
        if not root.is_dir():
            continue
        for file in sorted(root.rglob("*.enc"), key=str):
            parent = file.parent.resolve()
            if parent in seen:
                continue
            seen.add(parent)
            args += ["--encoding-dir", str(parent)]
    return args


def prelum_args(
    document,
    personality: str,
    fmt: pathlib.Path,
    outdir: pathlib.Path,
    inputs: list | tuple,
    fonts: list | tuple,
    *,
    lua: bool = False,
    output: str = "svg",
) -> list[str]:
    args = pm.prelum_args(
        document, personality, fmt, outdir, inputs, fonts, lua=lua
    )
    args += font_program_args()
    if output != "svg":
        index = args.index("-T")
        args[index + 1] = output
        if output == "dvi" and "--outlines" in args:
            args.remove("--outlines")
    return args


def pixel_prerequisites() -> str | None:
    if not (shutil.which("resvg") or shutil.which("inkscape")):
        return "no SVG rasteriser (install resvg or inkscape)"
    if not shutil.which("pdftoppm"):
        return "no PDF rasteriser (install pdftoppm)"
    return None


def compare_pixels(
    ours_svg: pathlib.Path,
    reference_pdf: pathlib.Path,
    *,
    dpi: int,
    report_dir: pathlib.Path,
    timeout: float | None,
) -> tuple[str, str]:
    if not ours_svg.is_file():
        return "fail", f"the Prelum run wrote no SVG {ours_svg.name}"
    if not reference_pdf.is_file():
        return "skip", f"the reference run wrote no PDF {reference_pdf.name}"
    prerequisite = pixel_prerequisites()
    if prerequisite is not None:
        return "skip", prerequisite
    if not SVG_PIXELS.is_file():
        return "fail", f"missing pixel comparator at {SVG_PIXELS}"
    command = [
        sys.executable,
        str(SVG_PIXELS),
        str(ours_svg),
        "--reference-pdf",
        str(reference_pdf),
        "--dpi",
        str(dpi),
        "--report",
        str(report_dir),
    ]
    record = run_command(command, timeout=timeout)
    if record.timed_out:
        return "fail", f"pixel comparison timed out after {timeout:g}s"
    lines = [
        line.strip()
        for line in (record.stdout + "\n" + record.stderr).splitlines()
        if line.strip()
    ]
    if record.returncode == 0:
        return "pass", ""
    if record.returncode == 43 or any(line.startswith("SKIP ") for line in lines):
        reason = next((line[5:].strip() for line in lines if line.startswith("SKIP ")), "")
        return "skip", reason or "the reference cannot judge this page"
    reason = lines[-1] if lines else f"exit {record.returncode}"
    return "fail", reason


def dvi_prerequisites() -> str | None:
    if not shutil.which("dvitype"):
        return "no dvitype (install TeX Live)"
    return None


def compare_dvi(
    dvi: pathlib.Path,
    svg: pathlib.Path,
    *,
    timeout: float | None,
) -> tuple[str, str]:
    if not dvi.is_file():
        return "fail", f"the Prelum run wrote no DVI {dvi.name}"
    if not svg.is_file():
        return "fail", f"the Prelum run wrote no SVG {svg.name}"
    prerequisite = dvi_prerequisites()
    if prerequisite is not None:
        return "skip", prerequisite
    if not SVG_DVI.is_file():
        return "fail", f"missing DVI comparator at {SVG_DVI}"
    record = run_command(
        [sys.executable, str(SVG_DVI), str(dvi), str(svg)], timeout=timeout
    )
    if record.timed_out:
        return "fail", f"DVI comparison timed out after {timeout:g}s"
    if record.returncode == 0:
        return "pass", ""
    lines = [
        line.strip()
        for line in (record.stdout + "\n" + record.stderr).splitlines()
        if line.strip()
    ]
    reason = lines[-1] if lines else f"exit {record.returncode}"
    return "fail", reason


def run_case(
    case,
    *,
    binary: pathlib.Path,
    fmt: pathlib.Path,
    reference: pathlib.Path,
    inputs: tuple[pathlib.Path, ...],
    fonts: tuple[pathlib.Path, ...],
    work: pathlib.Path,
    timeout: float,
    compare: str,
    dpi: int,
    lua: bool,
    env: dict,
    log_mode: str = "auto",
    check_dvi: bool = False,
) -> CaseResult:
    result = CaseResult.from_case(case)
    case_root = work / "cases" / case.document.stem / case.personality
    pre_out = case_root / "prelum"
    ref_out = case_root / "reference"
    clean_dir(pre_out)
    clean_dir(ref_out)
    reference_name = case.reference

    ref_record = run_command(
        [str(reference), *pm.reference_args(case.document, ref_out)],
        cwd=ref_out,
        env=env,
        timeout=timeout,
    )
    ref_log = read_text(ref_out / f"{case.document.stem}.log")
    if ref_log is not None:
        result.reference_markers = reference_markers(ref_log, paths=[ref_out])
    if ref_record.timed_out:
        reason = f"reference {reference_name} timed out after {timeout:g}s"
        result.status = "skip"
        result.reason = reason
        result.checks["reference"] = {"status": "skip", "reason": reason}
        return result
    if ref_record.returncode != 0 or ref_log is None:
        detail = first_log_error(ref_log or "") or diagnostic_detail(ref_record)
        if ref_log is None:
            reason = (
                f"reference {reference_name} wrote no log "
                f"(exit {ref_record.returncode}): {detail}"
            )
        else:
            reason = (
                f"reference {reference_name} failed "
                f"(exit {ref_record.returncode}): {detail}"
            )
        result.status = "skip"
        result.reason = reason
        result.checks["reference"] = {"status": "skip", "reason": reason}
        return result

    pre_args = prelum_args(
        case.document,
        case.personality,
        fmt,
        pre_out,
        inputs,
        fonts,
        lua=lua,
    )
    record = run_command(
        [str(binary), *pre_args],
        cwd=pre_out,
        env=env,
        timeout=timeout,
    )
    pre_log = read_text(pre_out / f"{case.document.stem}.log")
    result.panic = extract_panic(record)
    result.stderr_detail = (
        diagnostic_detail(record)
        if record.returncode != 0 or result.panic or record.stderr.strip()
        else ""
    )
    if pre_log is not None:
        result.first_error = first_log_error(pre_log)
    if record.timed_out:
        reason = f"prelum timed out after {timeout:g}s"
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    if record.returncode != 0:
        detail = (
            result.panic
            or result.first_error
            or result.stderr_detail
            or diagnostic_detail(record)
        )
        if result.panic and result.first_error:
            detail = f"{result.panic}; first log error: {result.first_error}"
        reason = f"prelum exit {record.returncode}: {detail}"
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    if pre_log is None:
        detail = result.panic or result.stderr_detail
        reason = "prelum wrote no log" + (f": {detail}" if detail else "")
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    result.checks["run"] = {"status": "pass", "reason": ""}
    if result.first_error:
        result.checks["diagnostics"] = {
            "status": "fail",
            "reason": result.first_error,
        }
    else:
        result.checks["diagnostics"] = {"status": "pass", "reason": ""}

    paths = [pre_out, ref_out, work, case.document.path.parent]
    if compare in ("both", "log"):
        passed, reason = compare_transcripts(
            pre_log,
            ref_log,
            paths=paths,
            mode=log_mode,
        )
        result.checks["log"] = {
            "status": "pass" if passed else "fail",
            "reason": "" if passed else reason,
        }
    if compare in ("both", "pixels"):
        status, reason = compare_pixels(
            pre_out / f"{case.document.stem}.svg",
            ref_out / f"{case.document.stem}.pdf",
            dpi=dpi,
            report_dir=case_root / "report",
            timeout=timeout,
        )
        result.checks["pixels"] = {"status": status, "reason": reason}
    if check_dvi:
        dvi_out = case_root / "prelum-dvi"
        clean_dir(dvi_out)
        dvi_args = prelum_args(
            case.document,
            case.personality,
            fmt,
            dvi_out,
            inputs,
            fonts,
            lua=lua,
            output="dvi",
        )
        dvi_record = run_command(
            [str(binary), *dvi_args],
            cwd=dvi_out,
            env=env,
            timeout=timeout,
        )
        if dvi_record.timed_out:
            dvi_status, dvi_reason = (
                "fail",
                f"prelum DVI run timed out after {timeout:g}s",
            )
        elif dvi_record.returncode != 0:
            dvi_detail = (
                extract_panic(dvi_record)
                or first_log_error(read_text(dvi_out / f"{case.document.stem}.log") or "")
                or diagnostic_detail(dvi_record)
            )
            dvi_status, dvi_reason = (
                "fail",
                f"prelum DVI exit {dvi_record.returncode}: {dvi_detail}",
            )
        else:
            dvi_status, dvi_reason = compare_dvi(
                dvi_out / f"{case.document.stem}.dvi",
                pre_out / f"{case.document.stem}.svg",
                timeout=timeout,
            )
        result.checks["dvi"] = {"status": dvi_status, "reason": dvi_reason}

    check_values = list(result.checks.values())
    failures = [check for check in check_values if check["status"] == "fail"]
    skips = [check for check in check_values if check["status"] == "skip"]
    if failures:
        result.status = "fail"
        result.reason = failures[0]["reason"]
    elif skips:
        result.status = "skip"
        result.reason = skips[0]["reason"]
    else:
        result.status = "pass"
        result.reason = ""
    return result


def select_documents(
    corpus: pathlib.Path,
    group: str = DEFAULT_GROUP,
    files: list[str] | tuple[str, ...] = (),
):
    if files:
        return pm.discover_documents(corpus, files)
    if group not in GROUPS:
        raise pm.MatrixError(
            f"unknown group {group!r} (expected one of {', '.join(GROUPS)})"
        )
    documents = pm.discover_documents(corpus, None)
    allowed = set(GROUPS[group])
    return [document for document in documents if document.stem in allowed]


def select_cases(documents, personalities=None):
    return pm.select_cases(documents, personalities)


def resolve_kpsewhich(given: str | None = None) -> pathlib.Path | None:
    return pm.resolve_kpsewhich(given)


def resolve_document_dependencies(document, locator):
    return pm.resolve_document_dependencies(document, locator)


def find_reference(name: str) -> pathlib.Path | None:
    return texref.resolve_reference(None, name)


def find_cli(given: str | None) -> pathlib.Path:
    if given:
        path = pathlib.Path(given)
        if not path.is_absolute():
            path = path.resolve()
        return path
    return texref.prelum_cli(None).resolve()


def font_dirs(given: list[str]) -> list[pathlib.Path]:
    return pm.font_dirs(given)


def ensure_latex_dir(latex_dir: pathlib.Path) -> bool:
    return pm.ensure_latex_dir(latex_dir)


def prepare_formats(*args, **kwargs):
    return pm.prepare_formats(*args, **kwargs)


def latex_inputs(*args, **kwargs):
    return pm.latex_inputs(*args, **kwargs)


def judge_results(
    results: list[CaseResult],
    baseline_path: pathlib.Path,
    *,
    record: bool = False,
) -> tuple[list[str], list[str]]:
    failed_ids = {result.case_id for result in results if result.status == "fail"}
    if record:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        texref.write_ledger(baseline_path, "gate03", failed_ids)
        for result in results:
            if result.status == "fail":
                result.known_failure = True
        return [], []
    known = set(texref.load_ledger(baseline_path))
    new_ids = sorted(failed_ids - known)
    observed = {result.case_id for result in results if result.status != "skip"}
    stale_ids = sorted((known & observed) - failed_ids)
    for result in results:
        if result.status == "fail":
            result.known_failure = result.case_id in known
            result.new_failure = result.case_id not in known
    return new_ids, stale_ids


def build_report(
    results: list[CaseResult],
    *,
    corpus: pathlib.Path,
    group: str,
    personalities: tuple[str, ...] | list[str],
    baseline_path: pathlib.Path,
    new_ids: list[str],
    stale_ids: list[str],
) -> dict:
    cases = [result.as_json() for result in results]
    passed = sum(1 for result in results if result.status == "pass")
    failed = sum(1 for result in results if result.status == "fail")
    skipped = sum(1 for result in results if result.status == "skip")
    known = sum(
        1 for result in results if result.status == "fail" and result.known_failure
    )
    new = sum(
        1 for result in results if result.status == "fail" and result.new_failure
    )
    missing_packages = sorted(
        {name for result in results for name in result.missing_packages}
    )
    missing_classes = sorted(
        {name for result in results for name in result.missing_classes}
    )
    skips = [
        {"id": result.case_id, "reason": result.reason}
        for result in results
        if result.status == "skip"
    ]
    return {
        "tool": "gate03",
        "version": 1,
        "corpus": str(corpus),
        "group": group,
        "personalities": list(personalities),
        "baseline": str(baseline_path),
        "summary": {
            "total": len(results),
            "passed": passed,
            "failed": failed,
            "known_failures": known,
            "new_failures": new,
            "skipped": skipped,
            "panics": sum(1 for result in results if result.panic),
            "missing_packages": missing_packages,
            "missing_classes": missing_classes,
        },
        "new_failures": sorted(new_ids),
        "stale_baseline_entries": sorted(stale_ids),
        "skips": skips,
        "cases": cases,
    }


def write_json_report(report: dict, destination: str) -> None:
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
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "gate03"))
    parser.add_argument("--corpus", default=str(CORPUS))
    parser.add_argument("--latex-dir", default=str(ROOT / "target" / "latex"))
    parser.add_argument("--font-dir", action="append", default=[])
    parser.add_argument(
        "--personality",
        action="append",
        default=[],
        metavar="NAME",
        help="pdftex, xetex or luatex (repeatable or comma-separated)",
    )
    parser.add_argument("--group", choices=sorted(GROUPS), default=DEFAULT_GROUP)
    parser.add_argument("--file", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument(
        "--compare",
        choices=["both", "log", "pixels"],
        default="both",
    )
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument(
        "--log-mode", choices=["auto", "full", "markers"], default="auto"
    )
    parser.add_argument(
        "--dvi",
        action="store_true",
        help="also run Prelum with -T dvi and check DVI against SVG",
    )
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--json", dest="json_report", default=None)
    parser.add_argument("--strict-skips", action="store_true")
    parser.add_argument("--no-build-format", action="store_true")
    parser.add_argument("--lua", action="store_true")
    parser.add_argument("--kpsewhich", default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)

    human = sys.stderr if args.json_report == "-" else sys.stdout

    if not pm.REFS.is_dir():
        print(
            f"SKIP reference sources unavailable at {pm.REFS} "
            "(check refs/ availability)",
            file=human,
        )
        return 0

    try:
        requested = pm.parse_personality_values(args.personality)
        corpus = pathlib.Path(args.corpus)
        documents = select_documents(corpus, args.group, args.file)
    except pm.MatrixError as error:
        print(f"FAIL {error}", file=human)
        return 1
    if not documents:
        print(
            f"SKIP no GATE-03 documents for group {args.group} in {corpus}",
            file=human,
        )
        return 0

    try:
        cases = select_cases(documents, requested)
    except pm.MatrixError as error:
        print(f"FAIL {error}", file=human)
        return 1
    if not cases:
        print(
            f"SKIP no GATE-03 cases selected for personalities "
            f"{list(requested or PERSONALITIES)}",
            file=human,
        )
        return 0
    if args.limit > 0:
        cases = cases[: args.limit]
    if args.list:
        for case in cases:
            print(case.id, file=human)
        return 0

    baseline = (
        pathlib.Path(args.baseline)
        if args.baseline is not None
        else DEFAULT_BASELINE
    )
    work = pathlib.Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)

    locator = pm.PackageLocator(kpse=resolve_kpsewhich(args.kpsewhich))
    dependency_cache = {}
    for document in documents:
        if any(case.document.stem == document.stem for case in cases):
            dependency_cache[document.stem] = resolve_document_dependencies(
                document, locator
            )

    results_by_id: dict[str, CaseResult] = {}
    runnable = []
    for case in cases:
        result = CaseResult.from_case(case)
        resolution = dependency_cache[case.document.stem]
        result.missing_packages = list(resolution.missing_packages)
        result.missing_classes = list(resolution.missing_classes)
        if resolution.missing_packages or resolution.missing_classes:
            result.status = "skip"
            result.reason = pm.missing_reason(
                resolution.missing_packages, resolution.missing_classes
            )
            results_by_id[case.id] = result
            continue
        reference = find_reference(case.reference)
        if reference is None:
            result.status = "skip"
            result.reason = (
                f"missing reference engine {case.reference} "
                f"(personality {case.personality})"
            )
            results_by_id[case.id] = result
            continue
        runnable.append((case, result, resolution, reference))

    if runnable:
        binary = find_cli(args.cli)
        fonts = tuple(font_dirs(args.font_dir))
        latex_dir = pathlib.Path(args.latex_dir).resolve()
        if not binary.exists():
            for case, result, _, _ in runnable:
                result.status = "fail"
                result.reason = f"no prelum binary at {binary}"
                result.checks["run"] = {"status": "fail", "reason": result.reason}
                results_by_id[case.id] = result
        elif not fonts:
            for case, result, _, _ in runnable:
                result.status = "skip"
                result.reason = (
                    "no TFM font tree found "
                    "(install TeX Live fonts or pass --font-dir)"
                )
                results_by_id[case.id] = result
        elif not ensure_latex_dir(latex_dir):
            for case, result, _, _ in runnable:
                result.status = "fail"
                result.reason = (
                    f"latex-format did not produce latex.ltx in {latex_dir}"
                )
                result.checks["run"] = {"status": "fail", "reason": result.reason}
                results_by_id[case.id] = result
        else:
            personalities = [
                name
                for name in PERSONALITIES
                if any(case.personality == name for case, _, _, _ in runnable)
            ]
            formats, format_errors = prepare_formats(
                personalities,
                binary=binary,
                latex_dir=latex_dir,
                work=work,
                fonts=fonts,
                timeout=args.timeout,
                no_build_format=args.no_build_format,
                lua=args.lua,
            )
            fmt_inputs_base = tuple(latex_inputs(latex_dir, work, [pm.SUPPORT]))
            env = pm.create_env()
            jobs = []
            for case, result, resolution, reference in runnable:
                fmt = formats.get(case.personality)
                if fmt is None:
                    result.status = "fail"
                    result.reason = format_errors.get(
                        case.personality,
                        f"no format for {case.personality}",
                    )
                    result.checks["format"] = {
                        "status": "fail",
                        "reason": result.reason,
                    }
                    results_by_id[case.id] = result
                    continue
                inputs = tuple(
                    dict.fromkeys(
                        [
                            case.document.path.parent,
                            *resolution.input_dirs,
                            *fmt_inputs_base,
                        ]
                    )
                )
                jobs.append((case, result, reference, fmt, inputs))

            def run_job(job):
                case, result, reference, fmt, inputs = job
                return run_case(
                    case,
                    binary=binary,
                    fmt=fmt,
                    reference=reference,
                    inputs=inputs,
                    fonts=fonts,
                    work=work,
                    timeout=args.timeout,
                    compare=args.compare,
                    dpi=args.dpi,
                    lua=args.lua,
                    env=env,
                    log_mode=args.log_mode,
                    check_dvi=args.dvi,
                )

            if args.jobs > 1 and len(jobs) > 1:
                with concurrent.futures.ThreadPoolExecutor(
                    max_workers=args.jobs
                ) as pool:
                    ran = list(pool.map(run_job, jobs))
            else:
                ran = [run_job(job) for job in jobs]
            for result in ran:
                results_by_id[result.case_id] = result

    results = [
        results_by_id.get(case.id)
        or CaseResult(
            case_id=case.id,
            document=case.document.stem,
            personality=case.personality,
            reference=case.reference,
            status="fail",
            reason="case did not run",
        )
        for case in cases
    ]

    new_ids, stale_ids = judge_results(results, baseline, record=args.record)
    if args.record:
        print(
            f"ok   gate03: recorded "
            f"{sum(1 for result in results if result.status == 'fail')} known failures "
            f"to {baseline}",
            file=human,
        )
    else:
        for result in results:
            if result.status == "pass":
                print(f"ok   {result.case_id}", file=human)
            elif result.status == "skip":
                print(f"SKIP {result.case_id}: {result.reason}", file=human)
            elif result.known_failure:
                print(
                    f"FAIL {result.case_id} (known): {result.reason}",
                    file=human,
                )
            else:
                print(f"FAIL {result.case_id} (new): {result.reason}", file=human)
        for case_id in stale_ids:
            print(
                f"   now passing (remove from baseline): {case_id}",
                file=human,
            )
        if new_ids:
            print(
                f"FAIL gate03: {len(new_ids)} new failure"
                f"{'s' if len(new_ids) != 1 else ''}: {', '.join(new_ids)}",
                file=human,
            )
        passed = sum(1 for result in results if result.status == "pass")
        failed = sum(1 for result in results if result.status == "fail")
        skipped = sum(1 for result in results if result.status == "skip")
        known = sum(
            1
            for result in results
            if result.status == "fail" and result.known_failure
        )
        print(
            f"--- gate03: {len(results)} cases, {passed} passed, "
            f"{failed} failed ({known} known, {len(new_ids)} new), "
            f"{skipped} skipped",
            file=human,
        )
        if stale_ids:
            print(
                f"    baseline can shrink by {len(stale_ids)}",
                file=human,
            )

    report = build_report(
        results,
        corpus=corpus,
        group=args.group,
        personalities=requested or PERSONALITIES,
        baseline_path=baseline,
        new_ids=new_ids,
        stale_ids=stale_ids,
    )
    if args.json_report:
        write_json_report(report, args.json_report)

    if args.record:
        return 0
    if new_ids:
        return 1
    if args.strict_skips and any(result.status == "skip" for result in results):
        print("--strict-skips: a skipped case is a failure", file=human)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
