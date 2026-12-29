#!/usr/bin/env python3
"""The LaTeX package/class matrix gate.

Runs tiny deterministic documents under `corpus/packages/` through the Prelum
CLI and compares each against the matching reference engine (`pdflatex`,
`xelatex` or `lualatex`): the normalized transcript (the marked region when
the document emits `MATRIX-OUTPUT-BEGIN` / `MATRIX-OUTPUT-END`, otherwise the
whole normalized log) and, by default, pixels through `tools/svg-pixels.py`
(Prelum SVG against the reference PDF).

A document may restrict the personalities it belongs to with a comment
directive:

    % package-matrix: personalities=xetex,luatex

Without the directive all three personalities (`pdftex`, `xetex`, `luatex`)
are selected.  Packages and classes named by `\\usepackage`/`\\RequirePackage`
and `\\documentclass` are located with `kpsewhich`; a missing package/class or
a missing reference engine is reported as a visible `SKIP` and in the JSON
report, never as a silent pass.

Known failures live in a ledger (`corpus/packages/baseline.txt` by default;
`--baseline PATH` overrides it).  The ledger may only shrink: a failure not in
it is a new failure and fails the gate; entries that now pass are reported.
`--record` writes the observed failures when maintaining the ledger.

Usage:
    tools/package-matrix.py [--cli PATH] [--work DIR] [--corpus DIR]
                            [--latex-dir DIR] [--font-dir DIR]
                            [--personality pdftex|xetex|luatex]...
                            [--file NAME]... [--limit N] [--jobs N]
                            [--compare both|log|pixels] [--dpi N]
                            [--baseline PATH] [--record] [--json PATH]
                            [--strict-skips] [--no-build-format] [--lua]
                            [--timeout SECONDS] [--list]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFS = texref.REFS
LATEX_SRC = REFS / "macros/latex2e"
LATEX_TEX = LATEX_SRC / "texmf/tex"
SUPPORT = LATEX_SRC / "support"
CORPUS = ROOT / "corpus" / "packages"
DEFAULT_BASELINE_NAME = "baseline.txt"
SVG_PIXELS = ROOT / "tools" / "svg-pixels.py"

PERSONALITIES = ("pdftex", "xetex", "luatex")
REFERENCE_ENGINE = {
    "pdftex": "pdflatex",
    "xetex": "xelatex",
    "luatex": "lualatex",
}
FORMAT_STEMS = {
    "pdftex": "latex",
    "xetex": "latex-xetex",
    "luatex": "latex-luatex",
}
FORMAT_MAGIC = b"PRELUMFMT"
PERSONALITY_BYTES = {0: "pdftex", 1: "xetex", 2: "luatex"}

MARKER_BEGIN = "MATRIX-OUTPUT-BEGIN"
MARKER_END = "MATRIX-OUTPUT-END"

DIRECTIVE = re.compile(
    r"^\s*%\s*package-matrix\s*:\s*([A-Za-z-]+)\s*=\s*(.*?)\s*$",
    re.IGNORECASE,
)
COMMENT = re.compile(r"(?<!\\)%.*$", re.MULTILINE)
PACKAGE_RE = re.compile(
    r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{([^}]*)\}"
)
CLASS_RE = re.compile(r"\\documentclass\s*(?:\[[^\]]*\]\s*)?\{([^}]*)\}")
PACKAGE_OPTIONS_RE = re.compile(
    r"\\(?:usepackage|RequirePackage)\s*\[([^\]]*)\]\s*\{([^}]*)\}"
)
LANGUAGE_RE = re.compile(
    r"\\(?:setdefaultlanguage|setotherlanguage|setmainlanguage)"
    r"\s*(?:\[[^\]]*\]\s*)?\{([^}]*)\}"
)
DEPENDENCY_RE = re.compile(
    r"\\(?:(?P<package>usepackage|RequirePackage|RequirePackageWithOptions"
    r"|LoadClass|LoadClassWithOptions)\s*(?:\[[^\]]*\]\s*)?\{(?P<names>[^}]*)\}"
    r"|(?P<input>input)\s*\{?(?P<file>[A-Za-z0-9_./:+@\-]+)\}?)"
)
FILENAME_RE = re.compile(
    r"(?<![\w./-])([A-Za-z0-9_][A-Za-z0-9_./-]*"
    r"\.(?:def|sty|cfg|clo|fd|ltx|tex|ldf|ini))"
)


class MatrixError(Exception):
    """A configuration or corpus layout problem, reported as a failure."""


@dataclasses.dataclass(frozen=True)
class Document:
    path: pathlib.Path
    stem: str
    packages: tuple[str, ...]
    classes: tuple[str, ...]
    personalities: tuple[str, ...] = PERSONALITIES
    resources: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Case:
    document: Document
    personality: str

    @property
    def id(self) -> str:
        return f"{self.document.stem}:{self.personality}"

    @property
    def reference(self) -> str:
        return REFERENCE_ENGINE[self.personality]


@dataclasses.dataclass(frozen=True)
class DependencyResolution:
    input_dirs: tuple[pathlib.Path, ...]
    missing_packages: tuple[str, ...]
    missing_classes: tuple[str, ...]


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

    @classmethod
    def from_case(cls, case: Case) -> "CaseResult":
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
        }


@dataclasses.dataclass
class PackageLocator:
    """Looks package/class names up with kpsewhich, caching the answers."""

    kpse: pathlib.Path | None
    cache: dict = dataclasses.field(default_factory=dict)
    parsed: dict = dataclasses.field(default_factory=dict)

    def find(self, name: str) -> pathlib.Path | None:
        if name in self.cache:
            return self.cache[name]
        found = None
        if self.kpse is not None:
            try:
                record = run_command([str(self.kpse), name], timeout=10)
            except OSError:
                record = texref.RunRecord(127, "", str(self.kpse))
            lines = [line.strip() for line in record.stdout.splitlines() if line.strip()]
            if record.returncode == 0 and lines:
                found = pathlib.Path(lines[0])
        self.cache[name] = found
        return found

    def dependencies(self, path: pathlib.Path) -> tuple[str, ...]:
        if path in self.parsed:
            return self.parsed[path]
        names: list[str] = []
        try:
            if path.stat().st_size <= 2_000_000:
                text = COMMENT.sub("", path.read_text(encoding="utf-8", errors="replace"))
                for match in DEPENDENCY_RE.finditer(text):
                    if match.group("names") is not None:
                        command = match.group("package") or ""
                        suffix = ".cls" if command.startswith("LoadClass") else ".sty"
                        for part in match.group("names").split(","):
                            name = part.strip()
                            if not name or any(ch in name for ch in "\\#{}\"'"):
                                continue
                            if not pathlib.Path(name).suffix:
                                name += suffix
                            names.append(name)
                    else:
                        name = (match.group("file") or "").strip()
                        if name and "\\" not in name and "#" not in name:
                            names.append(name)
                for match in FILENAME_RE.finditer(text):
                    name = match.group(1)
                    if name not in names:
                        names.append(name)
        except OSError:
            pass
        self.parsed[path] = tuple(names)
        return self.parsed[path]

    def input_dirs(self, roots: list[pathlib.Path]) -> set[pathlib.Path]:
        dirs: set[pathlib.Path] = set()
        seen: set[pathlib.Path] = set()
        queue = list(roots)
        while queue:
            path = queue.pop()
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            dirs.add(path.parent)
            for name in self.dependencies(path):
                candidates = [name]
                if not pathlib.Path(name).suffix:
                    candidates = [name, name + ".tex"]
                for candidate in candidates:
                    found = self.find(candidate)
                    if found is not None:
                        if found not in seen:
                            queue.append(found)
                        break
        return dirs


def default_font_definition_dirs(locator: PackageLocator) -> list[pathlib.Path]:
    """Directories holding LaTeX's default font-definition and format files.

    NFSS loads `<encoding><family>.fd` under a name it builds at run time, so
    the dependency walker cannot see the reference (for example the Latin
    Modern `ot1lmss.fd` beamer's sans family asks for).  Similarly the format
    picks up the system `hyphen.cfg` (babel's, which defines `\\adddialect`)
    through kpathsea before the reference tree's minimal support file.  The
    reference engine finds all of these through kpathsea; resolve them so
    Prelum searches the same directories before its fallback support tree.
    """
    dirs: list[pathlib.Path] = []
    for name in ("lmodern.sty", "ot1lmss.fd", "hyphen.cfg"):
        found = locator.find(name)
        if found is not None and found.parent not in dirs:
            dirs.append(found.parent)
    return dirs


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


def strip_tex_comments(text: str) -> str:
    return COMMENT.sub("", text)


def parse_personalities(text: str, source: str = "document") -> tuple[str, ...]:
    selected: list[str] | None = None
    for line in text.splitlines():
        match = DIRECTIVE.match(line)
        if not match:
            continue
        key = match.group(1).lower()
        if key not in ("personality", "personalities", "engines"):
            continue
        names = [
            part.strip().lower()
            for part in re.split(r"[\s,]+", match.group(2).strip())
            if part.strip()
        ]
        invalid = [name for name in names if name not in PERSONALITIES]
        if invalid:
            raise MatrixError(
                f"{source}: unknown personality {invalid[0]!r} "
                f"(expected one of {', '.join(PERSONALITIES)})"
            )
        selected = [name for name in PERSONALITIES if name in names]
    return tuple(selected) if selected is not None else PERSONALITIES


def parse_references(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    body = strip_tex_comments(text)
    packages: set[str] = set()
    classes: set[str] = set()
    for match in CLASS_RE.finditer(body):
        for part in match.group(1).split(","):
            name = part.strip()
            if not name:
                continue
            if not pathlib.Path(name).suffix:
                name += ".cls"
            classes.add(name)
    for match in PACKAGE_RE.finditer(body):
        for part in match.group(1).split(","):
            name = part.strip()
            if not name:
                continue
            if not pathlib.Path(name).suffix:
                name += ".sty"
            packages.add(name)
    return tuple(sorted(packages)), tuple(sorted(classes))


def discover_resources(
    text: str,
    packages: tuple[str, ...],
) -> tuple[str, ...]:
    """Resource files a package asks for by name, not by a literal input call.

    babel and polyglossia choose language files from package/doc options
    (`english.ldf`, `babel-english.tex`), so a literal dependency scan cannot
    see them.  Resolving those names through kpsewhich puts the language data
    directories on the engine's input path without guessing TeX Live layout.
    """
    resources: set[str] = set()
    body = strip_tex_comments(text)
    if "babel.sty" in packages:
        for match in PACKAGE_OPTIONS_RE.finditer(body):
            option_names = [
                part.strip()
                for part in match.group(2).split(",")
            ]
            if "babel" not in option_names:
                continue
            for part in match.group(1).split(","):
                option = part.strip()
                if not option:
                    continue
                if "=" in option:
                    key, value = option.split("=", 1)
                    if key.strip().lower() not in ("main", "provide"):
                        continue
                    option = value.strip()
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", option):
                    continue
                language = option.lower()
                resources.add(f"babel-{language}.tex")
                resources.add(f"{language}.ldf")
    if "polyglossia.sty" in packages:
        for match in LANGUAGE_RE.finditer(body):
            language = match.group(1).strip().lower()
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", language):
                resources.add(f"gloss-{language}.ldf")
                resources.add(f"{language}.ldf")
                resources.add(f"babel-{language}.tex")
    return tuple(sorted(resources))


def discover_documents(
    corpus: pathlib.Path,
    files: list[str] | tuple[str, ...] | None = None,
) -> list[Document]:
    corpus = pathlib.Path(corpus)
    if not corpus.is_dir():
        raise MatrixError(f"no matrix corpus at {corpus}")
    wanted: set[str] | None = None
    if files:
        wanted = set()
        for value in files:
            for part in str(value).split(","):
                part = part.strip()
                if part:
                    wanted.add(part)
                    if part.endswith(".tex"):
                        wanted.add(part[:-4])
    documents: list[Document] = []
    for path in sorted(corpus.glob("*.tex"), key=lambda item: item.name):
        if wanted is not None and path.stem not in wanted and path.name not in wanted:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        packages, classes = parse_references(text)
        personalities = parse_personalities(text, str(path))
        resources = discover_resources(text, packages)
        documents.append(
            Document(
                path=path.resolve(),
                stem=path.stem,
                packages=packages,
                classes=classes,
                personalities=personalities,
                resources=resources,
            )
        )
    if wanted is not None:
        found = {doc.stem for doc in documents} | {doc.path.name for doc in documents}
        missing = sorted(
            name for name in wanted if name not in found and f"{name}.tex" not in found
        )
        if missing:
            raise MatrixError(f"no matrix document named {', '.join(missing)} in {corpus}")
    return documents


def parse_personality_values(values: list[str] | None) -> tuple[str, ...] | None:
    if not values:
        return None
    requested: set[str] = set()
    for value in values:
        for part in str(value).split(","):
            name = part.strip().lower()
            if not name:
                continue
            if name not in PERSONALITIES:
                raise MatrixError(
                    f"unknown personality {name!r} "
                    f"(expected one of {', '.join(PERSONALITIES)})"
                )
            requested.add(name)
    if not requested:
        return None
    return tuple(name for name in PERSONALITIES if name in requested)


def select_cases(
    documents: list[Document],
    personalities: tuple[str, ...] | list[str] | None = None,
) -> list[Case]:
    requested = (
        tuple(personalities)
        if personalities is not None
        else PERSONALITIES
    )
    invalid = [name for name in requested if name not in PERSONALITIES]
    if invalid:
        raise MatrixError(f"unknown personality {invalid[0]!r}")
    ordered = tuple(name for name in PERSONALITIES if name in set(requested))
    cases: list[Case] = []
    for document in sorted(documents, key=lambda item: item.stem):
        allowed = [name for name in ordered if name in document.personalities]
        for personality in allowed:
            cases.append(Case(document=document, personality=personality))
    return cases


def resolve_document_dependencies(
    document: Document,
    locator: PackageLocator,
) -> DependencyResolution:
    missing_packages = []
    missing_classes = []
    roots: list[pathlib.Path] = []
    for name in document.classes:
        found = locator.find(name)
        if found is None:
            missing_classes.append(name)
        else:
            roots.append(found)
    for name in document.packages:
        found = locator.find(name)
        if found is None:
            missing_packages.append(name)
        else:
            roots.append(found)
    for name in document.resources:
        found = locator.find(name)
        if found is not None:
            roots.append(found)
    dirs = locator.input_dirs(roots) if roots else set()
    dirs.update(default_font_definition_dirs(locator))
    return DependencyResolution(
        input_dirs=tuple(sorted(dirs, key=str)),
        missing_packages=tuple(sorted(missing_packages)),
        missing_classes=tuple(sorted(missing_classes)),
    )


def missing_reason(missing_packages, missing_classes) -> str:
    parts = []
    if missing_packages:
        parts.append(f"missing package(s): {', '.join(missing_packages)}")
    if missing_classes:
        parts.append(f"missing class(es): {', '.join(missing_classes)}")
    return "; ".join(parts)


def create_env() -> dict:
    env = dict(os.environ)
    env.update(
        {
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
            "SOURCE_DATE_EPOCH": "0",
            "FORCE_SOURCE_DATE": "1",
            "max_print_line": str(texref.MAX_PRINT_LINE),
            "error_line": "254",
            "half_error_line": "238",
        }
    )
    return env


def extract_marked_region(text: str, begin: str = MARKER_BEGIN, end: str = MARKER_END) -> str | None:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == begin:
            start = index + 1
            break
    if start is None:
        return None
    for index in range(start, len(lines)):
        if lines[index].strip() == end:
            return "\n".join(lines[start:index])
    return None


def compare_transcripts(
    ours_text: str,
    reference_text: str,
    *,
    paths: list | tuple = (),
    mode: str = "auto",
) -> tuple[bool, str]:
    ours = texref.normalize_transcript(ours_text, paths=paths)
    reference = texref.normalize_transcript(reference_text, paths=paths)
    if mode not in ("auto", "full", "markers"):
        raise ValueError(f"unknown transcript comparison mode {mode!r}")
    if mode in ("auto", "markers"):
        ours_region = extract_marked_region(ours)
        reference_region = extract_marked_region(reference)
        if mode == "markers" or ours_region is not None or reference_region is not None:
            if ours_region is None:
                return False, f"no {MARKER_BEGIN}/{MARKER_END} markers in the Prelum log"
            if reference_region is None:
                return False, f"no {MARKER_BEGIN}/{MARKER_END} markers in the reference log"
            ours, reference = ours_region, reference_region
    if ours == reference:
        return True, ""
    return False, texref.first_difference(ours, reference)


def first_log_problem(text: str) -> str:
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
        return " | ".join(parts)[:240]
    return ""


def diagnostic_detail(record: texref.RunRecord) -> str:
    """The first useful failure line, preferring a Rust panic over its note.

    A panic prints the thread line, the message, a backtrace and a final
    `note: run with RUST_BACKTRACE=1`; taking the last line hid the actual
    failure (`there is always a level`).  Keep the path and the message.
    """
    lines = [
        line.strip()
        for stream in (record.stderr, record.stdout)
        for line in stream.splitlines()
        if line.strip()
    ]
    for index, line in enumerate(lines):
        marker = "panicked at "
        if marker in line:
            head = line[line.index(marker) :]
            message = ""
            for following in lines[index + 1 :]:
                if following.startswith(("stack backtrace:", "note:")):
                    break
                message = following
                break
            detail = f"{head} {message}".strip()
            return detail[:240]
    for line in lines:
        if not line.startswith("note:"):
            return line[:240]
    return f"exit {record.returncode}"


def last_record_line(record: texref.RunRecord) -> str:
    return diagnostic_detail(record)


def reference_args(document: Document, outdir: pathlib.Path) -> list[str]:
    return [
        str(document.path),
        "-interaction=nonstopmode",
        "-no-shell-escape",
        "-output-directory",
        str(outdir),
    ]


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
    document: Document,
    personality: str,
    fmt: pathlib.Path,
    outdir: pathlib.Path,
    inputs: list | tuple,
    fonts: list | tuple,
    *,
    lua: bool = False,
) -> list[str]:
    args = [
        str(document.path),
        "--format",
        str(fmt),
        "--output-directory",
        str(outdir),
        "--jobname",
        document.stem,
    ]
    if personality != "pdftex":
        args += ["--personality", personality]
    if personality == "luatex" and lua:
        args += ["--lua"]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    args += font_program_args()
    args += ["--outlines", "-T", "svg"]
    return args


def clean_dir(path: pathlib.Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def read_text(path: pathlib.Path) -> str | None:
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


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


def run_case(
    case: Case,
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
) -> CaseResult:
    result = CaseResult.from_case(case)
    case_root = work / "cases" / case.document.stem / case.personality
    pre_out = case_root / "prelum"
    ref_out = case_root / "reference"
    clean_dir(pre_out)
    clean_dir(ref_out)
    reference_name = case.reference

    ref_record = run_command(
        [str(reference), *reference_args(case.document, ref_out)],
        cwd=ref_out,
        env=env,
        timeout=timeout,
    )
    ref_log = read_text(ref_out / f"{case.document.stem}.log")
    if ref_record.timed_out:
        reason = f"reference {reference_name} timed out after {timeout:g}s"
        result.status = "skip"
        result.reason = reason
        result.checks["reference"] = {"status": "skip", "reason": reason}
        return result
    luaotfload_missing = (
        reference_name == "lualatex"
        and ref_log is not None
        and (
            "module 'luaotfload-main' not found" in ref_log
            or "Error in luaotfload" in ref_log
        )
    )
    if luaotfload_missing:
        reason = (
            f"reference {reference_name} environment lacks luaotfload "
            "(cannot load OpenType fonts)"
        )
        result.status = "skip"
        result.reason = reason
        result.checks["reference"] = {"status": "skip", "reason": reason}
        return result
    if ref_record.returncode != 0 or ref_log is None:
        detail = first_log_problem(ref_log or "") or last_record_line(ref_record)
        if ref_log is None:
            reason = f"reference {reference_name} wrote no log (exit {ref_record.returncode}): {detail}"
        else:
            reason = f"reference {reference_name} failed (exit {ref_record.returncode}): {detail}"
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
    if record.timed_out:
        reason = f"prelum timed out after {timeout:g}s"
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    if record.returncode != 0:
        detail = first_log_problem(pre_log or "") or last_record_line(record)
        reason = f"prelum exit {record.returncode}: {detail}"
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    if pre_log is None:
        reason = "prelum wrote no log"
        result.status = "fail"
        result.reason = reason
        result.checks["run"] = {"status": "fail", "reason": reason}
        return result
    result.checks["run"] = {"status": "pass", "reason": ""}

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


def find_cli(given: str | None) -> pathlib.Path:
    if given:
        path = pathlib.Path(given)
        if not path.is_absolute():
            path = path.resolve()
        return path
    return texref.prelum_cli(None).resolve()


def find_reference(name: str) -> pathlib.Path | None:
    return texref.resolve_reference(None, name)


def resolve_kpsewhich(given: str | None = None) -> pathlib.Path | None:
    if given:
        candidate = pathlib.Path(given)
        return candidate if candidate.is_file() else None
    return texref.resolve_reference(None, "kpsewhich")


EXTRA_FONT_ROOTS = (
    "/usr/share/texlive/texmf-dist/fonts/type1",
    "/usr/share/texmf/fonts/type1",
    "/usr/local/texlive/texmf-dist/fonts/type1",
    "/usr/share/texlive/texmf-dist/fonts/opentype",
    "/usr/share/texmf/fonts/opentype",
    "/usr/local/texlive/texmf-dist/fonts/opentype",
    "C:/msys64/ucrt64/share/texmf-dist/fonts/type1",
    "C:/msys64/ucrt64/share/texmf-dist/fonts/opentype",
    "C:/msys64/mingw64/share/texmf-dist/fonts/type1",
    "C:/msys64/mingw64/share/texmf-dist/fonts/opentype",
)


def font_dirs(given: list[str]) -> list[pathlib.Path]:
    """TFM directories plus Type1/OpenType program directories.

    The format and metrics come from TFM trees (`texref.tfm_font_dirs`); the
    SVG writer also needs the outlines, which TeX Live keeps in separate
    `fonts/type1` and `fonts/opentype` trees.  An explicit `--font-dir`
    replaces the search, as in the other corpus gates.
    """
    if given:
        return texref.tfm_font_dirs(given)
    dirs = list(texref.tfm_font_dirs([]))
    seen = set(dirs)
    for root_name in EXTRA_FONT_ROOTS:
        root = pathlib.Path(root_name)
        if not root.is_dir():
            continue
        for extension in ("*.pfb", "*.otf"):
            for file in sorted(root.rglob(extension), key=str):
                parent = file.parent.resolve()
                if parent in seen:
                    continue
                seen.add(parent)
                dirs.append(parent)
    return dirs


def format_path(work: pathlib.Path, personality: str) -> pathlib.Path:
    stem = FORMAT_STEMS.get(personality, f"latex-{personality}")
    return pathlib.Path(work) / f"{stem}.fmt"


def format_personality(path: pathlib.Path) -> str | None:
    try:
        with pathlib.Path(path).open("rb") as handle:
            header = handle.read(22)
    except OSError:
        return None
    if len(header) < 22 or header[: len(FORMAT_MAGIC)] != FORMAT_MAGIC:
        return None
    return PERSONALITY_BYTES.get(header[21])


def format_is_current(
    path: pathlib.Path,
    personality: str,
    sources: list | tuple = (),
) -> bool:
    if not path.is_file() or format_personality(path) != personality:
        return False
    try:
        built = path.stat().st_mtime_ns
    except OSError:
        return False
    for source in sources:
        try:
            if pathlib.Path(source).stat().st_mtime_ns > built:
                return False
        except OSError:
            continue
    return True


def ensure_latex_dir(latex_dir: pathlib.Path) -> bool:
    if (latex_dir / "latex.ltx").exists():
        return True
    formatter = ROOT / "tools" / "latex-format.py"
    if not formatter.exists():
        return False
    subprocess.run(
        [sys.executable, str(formatter), "--work", str(latex_dir)],
        capture_output=True,
        text=True,
    )
    return (latex_dir / "latex.ltx").exists()


def latex_inputs(
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    extra: list | tuple = (),
) -> list[pathlib.Path]:
    dirs = [pathlib.Path(work), pathlib.Path(latex_dir)]
    for rel in (
        "latex/l3kernel",
        "latex/l3packages",
        "latex/latexconfig",
        "generic/tex-ini-files",
        "generic/unicode-data",
    ):
        candidate = LATEX_TEX / rel
        if candidate.is_dir():
            dirs.append(candidate)
    for candidate in extra:
        candidate = pathlib.Path(candidate)
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def prologue_input_dirs(locator: PackageLocator) -> tuple[pathlib.Path, ...]:
    """The dvips prologue directory, which pgf's `ps:` specials need.

    A PostScript special in the DVI path is written against the names in
    dvips's `tex.pro` (`a` for `moveto`, for instance).  Prelum's scene reads
    those prologue files from the engine's input path, so the directory that
    holds them has to be passed alongside the LaTeX packages.
    """
    found = locator.find("tex.pro")
    return (found.parent,) if found is not None else ()


def prepare_format_work(work: pathlib.Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    texsys = work / "texsys.cfg"
    if not texsys.exists():
        texsys.write_text("% default site configuration for the matrix gate\n", encoding="ascii")
    hyphen = work / "hyphen.tex"
    if not hyphen.exists():
        source = SUPPORT / "UShyphen.tex"
        if source.exists():
            shutil.copyfile(source, hyphen)
        else:
            hyphen.write_text("% no patterns\n", encoding="ascii")


def format_source(
    latex_dir: pathlib.Path, work: pathlib.Path, personality: str
) -> pathlib.Path:
    """The ini source a reference engine loads for this personality.

    pdflatex's format is built from ``pdflatex.ini``, which inputs
    ``pdftexconfig.tex`` (PDF output, A4 paper, PDF 1.7) before
    ``latex.ltx``.  Prelum's format has to start from the same state, or the
    default ``\\pdfpagewidth``/``\\pdfpageheight`` stay zero and tight page
    boxes replace the reference A4 media box.  XeLaTeX and LuaLaTeX input
    ``latex.ltx`` directly (LuaLaTeX prepends ``luatexconfig.tex``, handled by
    the CLI's lua personality).
    """
    latex = latex_dir / "latex.ltx"
    if personality != "pdftex":
        return latex
    config = LATEX_TEX / "generic" / "tex-ini-files" / "pdftexconfig.tex"
    if not config.is_file():
        return latex
    target = work / "pdftexconfig.tex"
    if not target.exists() or target.read_bytes() != config.read_bytes():
        shutil.copyfile(config, target)
    wrapper = work / "pdflatex.ini"
    content = (
        "% generated from pdftexconfig.tex + latex.ltx\n"
        "\\input pdftexconfig.tex\n"
        "\\input latex.ltx\n"
        "\\endinput\n"
    )
    if not wrapper.exists() or wrapper.read_text(encoding="ascii") != content:
        wrapper.write_text(content, encoding="ascii")
    return wrapper


def build_format(
    binary: pathlib.Path,
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    inputs: list[pathlib.Path],
    fonts: list[pathlib.Path],
    personality: str,
    timeout: float,
    *,
    lua: bool = False,
) -> tuple[bool, str]:
    prepare_format_work(work)
    fmt = format_path(work, personality)
    try:
        fmt.unlink()
    except FileNotFoundError:
        pass
    args: list[str] = []
    if personality != "pdftex":
        args += ["--personality", personality]
    if personality == "luatex" and lua:
        args += ["--lua"]
    args += [
        "-ini",
        str(format_source(latex_dir, work, personality)),
        "--output-directory",
        str(work),
        "--jobname",
        fmt.stem,
    ]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    record = run_command([str(binary), *args], cwd=work, timeout=timeout)
    if not fmt.exists() or format_personality(fmt) != personality:
        detail = first_log_problem(read_text(work / f"{fmt.stem}.log") or "")
        detail = detail or last_record_line(record)
        return False, f"{fmt.name} build failed (exit {record.returncode}): {detail}"
    return True, ""


def prepare_formats(
    personalities: list[str] | tuple[str, ...],
    *,
    binary: pathlib.Path,
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    fonts: list[pathlib.Path] | tuple[pathlib.Path, ...],
    timeout: float,
    no_build_format: bool,
    lua: bool,
    extra_inputs: list[pathlib.Path] | tuple[pathlib.Path, ...] = (),
) -> tuple[dict[str, pathlib.Path], dict[str, str]]:
    inputs = latex_inputs(latex_dir, work, [*extra_inputs, SUPPORT])
    formats: dict[str, pathlib.Path] = {}
    errors: dict[str, str] = {}
    for personality in personalities:
        fmt = format_path(work, personality)
        if no_build_format and fmt.exists():
            formats[personality] = fmt
            continue
        format_source(latex_dir, work, personality)
        sources = [
            latex_dir / "latex.ltx",
            binary,
            work / "pdflatex.ini",
            work / "pdftexconfig.tex",
        ]
        if format_is_current(fmt, personality, sources):
            formats[personality] = fmt
            continue
        built, reason = build_format(
            binary,
            latex_dir,
            work,
            inputs,
            fonts,
            personality,
            timeout,
            lua=lua,
        )
        if built:
            formats[personality] = fmt
        else:
            errors[personality] = reason
    return formats, errors


def judge_results(
    results: list[CaseResult],
    baseline_path: pathlib.Path,
    *,
    record: bool = False,
) -> tuple[list[str], list[str]]:
    failed_ids = {result.case_id for result in results if result.status == "fail"}
    if record:
        existing = set(texref.load_ledger(baseline_path))
        new_ids = sorted(failed_ids - existing)
        for result in results:
            if result.status == "fail":
                result.known_failure = result.case_id in existing
                result.new_failure = result.case_id not in existing
        if existing and new_ids:
            # The ledger may only shrink: an unlisted failure is an engine or
            # transcript regression to fix, not a baseline entry to add.
            return new_ids, []
        observed = {result.case_id for result in results if result.status != "skip"}
        updated = (existing - observed) | failed_ids if existing else failed_ids
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        texref.write_ledger(baseline_path, "package-matrix", updated)
        for result in results:
            if result.status == "fail":
                result.known_failure = True
                result.new_failure = False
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
    personalities: tuple[str, ...] | list[str],
    baseline_path: pathlib.Path,
    new_ids: list[str],
    stale_ids: list[str],
) -> dict:
    cases = [result.as_json() for result in results]
    passed = sum(1 for result in results if result.status == "pass")
    failed = sum(1 for result in results if result.status == "fail")
    skipped = sum(1 for result in results if result.status == "skip")
    known = sum(1 for result in results if result.status == "fail" and result.known_failure)
    new = sum(1 for result in results if result.status == "fail" and result.new_failure)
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
        "tool": "package-matrix",
        "version": 1,
        "corpus": str(corpus),
        "personalities": list(personalities),
        "baseline": str(baseline_path),
        "summary": {
            "total": len(results),
            "passed": passed,
            "failed": failed,
            "known_failures": known,
            "new_failures": new,
            "skipped": skipped,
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
    parser.add_argument("--work", default=str(ROOT / "target" / "package-matrix"))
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
    parser.add_argument("--file", action="append", default=[], metavar="NAME")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument(
        "--compare",
        choices=["both", "log", "pixels"],
        default="both",
    )
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--log-mode", choices=["auto", "full", "markers"], default="auto")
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

    try:
        requested = parse_personality_values(args.personality)
        corpus = pathlib.Path(args.corpus)
        documents = discover_documents(corpus, args.file)
    except MatrixError as error:
        print(f"FAIL {error}", file=human)
        return 1
    if not documents:
        print(f"SKIP no matrix documents in {corpus}", file=human)
        return 0

    try:
        cases = select_cases(documents, requested)
    except MatrixError as error:
        print(f"FAIL {error}", file=human)
        return 1
    if not cases:
        print(f"SKIP no matrix cases selected for personalities {list(requested or PERSONALITIES)}", file=human)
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
        else corpus / DEFAULT_BASELINE_NAME
    )
    work = pathlib.Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)

    locator = PackageLocator(kpse=resolve_kpsewhich(args.kpsewhich))
    dependency_cache: dict[str, DependencyResolution] = {}
    for document in documents:
        if any(case.document.stem == document.stem for case in cases):
            dependency_cache[document.stem] = resolve_document_dependencies(document, locator)

    results_by_id: dict[str, CaseResult] = {}
    runnable: list[tuple[Case, CaseResult, DependencyResolution, pathlib.Path]] = []
    for case in cases:
        result = CaseResult.from_case(case)
        resolution = dependency_cache[case.document.stem]
        result.missing_packages = list(resolution.missing_packages)
        result.missing_classes = list(resolution.missing_classes)
        if resolution.missing_packages or resolution.missing_classes:
            result.status = "skip"
            result.reason = missing_reason(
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
                result.reason = f"latex-format did not produce latex.ltx in {latex_dir}"
                result.checks["run"] = {"status": "fail", "reason": result.reason}
                results_by_id[case.id] = result
        else:
            personalities = [
                name for name in PERSONALITIES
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
                extra_inputs=default_font_definition_dirs(locator),
            )
            fmt_inputs_base = tuple(
                dict.fromkeys(
                    [
                        *latex_inputs(
                            latex_dir,
                            work,
                            [*default_font_definition_dirs(locator), SUPPORT],
                        ),
                        *prologue_input_dirs(locator),
                    ]
                )
            )
            env = create_env()
            jobs = []
            for case, result, resolution, reference in runnable:
                fmt = formats.get(case.personality)
                if fmt is None:
                    result.status = "fail"
                    result.reason = format_errors.get(
                        case.personality, f"no format for {case.personality}"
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
                )

            if args.jobs > 1 and len(jobs) > 1:
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
                    ran = list(pool.map(run_job, jobs))
            else:
                ran = [run_job(job) for job in jobs]
            for result in ran:
                results_by_id[result.case_id] = result

    results = [
        results_by_id.get(case.id) or CaseResult(case_id=case.id, document=case.document.stem, personality=case.personality, reference=case.reference, status="fail", reason="case did not run")
        for case in cases
    ]

    new_ids, stale_ids = judge_results(results, baseline, record=args.record)
    if args.record:
        if new_ids:
            by_id = {result.case_id: result for result in results}
            for case_id in new_ids[:5]:
                print(
                    f"   new failure {case_id}: {by_id[case_id].reason}",
                    file=human,
                )
            print(
                f"FAIL package-matrix: refusing to record {len(new_ids)} new "
                f"failure{'s' if len(new_ids) != 1 else ''}, first {new_ids[0]}: "
                f"{by_id[new_ids[0]].reason}",
                file=human,
            )
        else:
            print(
                f"ok   package-matrix: recorded "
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
                print(f"FAIL {result.case_id} (known): {result.reason}", file=human)
            else:
                print(f"FAIL {result.case_id} (new): {result.reason}", file=human)
        for case_id in stale_ids:
            print(f"   now passing (remove from baseline): {case_id}", file=human)
        if new_ids:
            print(
                f"FAIL package-matrix: {len(new_ids)} new failure"
                f"{'s' if len(new_ids) != 1 else ''}: {', '.join(new_ids)}",
                file=human,
            )
        passed = sum(1 for result in results if result.status == "pass")
        failed = sum(1 for result in results if result.status == "fail")
        skipped = sum(1 for result in results if result.status == "skip")
        known = sum(1 for result in results if result.status == "fail" and result.known_failure)
        print(
            f"--- package-matrix: {len(results)} cases, {passed} passed, "
            f"{failed} failed ({known} known, {len(new_ids)} new), {skipped} skipped",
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
        personalities=requested or PERSONALITIES,
        baseline_path=baseline,
        new_ids=new_ids,
        stale_ids=stale_ids,
    )
    if args.json_report:
        write_json_report(report, args.json_report)

    if args.record:
        return 1 if new_ids else 0
    if new_ids:
        return 1
    if args.strict_skips and any(result.status == "skip" for result in results):
        print("--strict-skips: a skipped case is a failure", file=human)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
