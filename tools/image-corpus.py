#!/usr/bin/env python3
"""J11 image corpus: a bounded set of image inclusion fixtures and probes.

The reference tree carries pdfTeX's image tests under
`texk/web2c/pdftexdir/tests` (`jpgcopy`, `pdfimage`, `pdfobjfile`, `pdfreuse`)
and their assets under `texk/web2c/tests` (`1-4.jpg`, `B.pdf`,
`lily-ledger-broken.png`); `tools/fixtures/web2c-tests` is the local fallback
for the shared `basic` format sources and assets.  Each case copies what it
needs into its own work directory, builds the fixture's `basic` format with
the Prelum CLI, and runs the second pass with `--input-dir`/`--font-dir` and
the target the fixture asks for.  The checks mirror the reference `.test`
scripts: `jpgcopy` looks for the JPEG bytes in the PDF, `pdfobjfile` checks
its empty/marker/binary PDF objects, `pdfreuse` compares the `same` and
`copies` PDFs, and `pdfimage` requires a written PDF.

The bounded set also probes direct driver paths with small deterministic
documents:

  special:psfile-eps      a Photoshop-style EPS wrapper around a tiny valid
                          PNG, placed by `\\special{psfile=...}`; DVI keeps
                          the special, PDF and SVG --outlines contain an image
  special:psfile-raw      raw PNG/JPEG passed to `\\special{psfile=...}`; DVI
                          keeps the special and PDF contains an image XObject
  special:psfile-pdf      a tiny valid PDF page passed to
                          `\\special{psfile=...}`; DVI keeps the special, PDF
                          embeds a Form XObject, and SVG --outlines has an
                          application/pdf data URI
  special:epsfile-eps     `\\special{epsfile=...}` with an EPS wrapper; PDF
                          contains an image XObject
  special:xdv-image       `\\special{pdf:image ...}` in an XDV, converted by
                          `xdvipdfmx` to an image XObject
  special:xetex-picfile   `\\XeTeXpicfile` (currently `! not implemented yet`)

Missing host fixtures or a missing `xdvipdfmx` are visible SKIPs; a Prelum
failure is always reported as a failure (and a new failure fails the gate).
Known failures live in `tools/gate02-baselines/images.baseline`; `--record`
updates it using the shared shrink-only ledger rule (`tools/texref.py`).

Usage:
    tools/image-corpus.py [--cli PATH] [--work DIR] [--baseline FILE]
                          [--record] [--only CASE ...] [--font-dir DIR]
                          [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import pathlib
import re
import shutil
import struct
import sys
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
TOOLS = ROOT / "tools"
WEB2C = texref.REFS / "engines/texlive-source/texk/web2c"
PDFTEX_TESTS = WEB2C / "pdftexdir/tests"
SHARED_TESTS = WEB2C / "tests"
LOCAL_FIXTURES = TOOLS / "fixtures" / "web2c-tests"
BASELINE = TOOLS / "gate02-baselines" / "images.baseline"
DEFAULT_TIMEOUT = 120.0
PDF_FEATURE_MESSAGE = "needs a build with the `pdf` feature"


@dataclasses.dataclass(frozen=True)
class Case:
    id: str
    kind: str
    fixture: str | None = None
    assets: tuple[str, ...] = ()
    description: str = ""


@dataclasses.dataclass(frozen=True)
class CaseResult:
    case_id: str
    status: str
    detail: str


CASES = (
    Case(
        "pdftex:jpgcopy",
        "pdftex",
        "jpgcopy.tex",
        ("1-4.jpg",),
        "pdfTeX jpgcopy: JPEG bytes survive in the PDF",
    ),
    Case(
        "pdftex:pdfimage",
        "pdftex",
        "pdfimage.tex",
        ("1-4.jpg", "B.pdf", "lily-ledger-broken.png"),
        "pdfTeX pdfimage: JPEG, PDF and PNG inclusion",
    ),
    Case(
        "pdftex:pdfobjfile",
        "pdftex",
        "pdfobjfile.tex",
        (),
        "pdfTeX pdfobjfile: raw and stream file objects",
    ),
    Case(
        "pdftex:pdfreuse",
        "pdftex",
        "pdfreuse.tex",
        (),
        "pdfTeX pdfreuse: same PDF reused/copied across pages",
    ),
    Case(
        "special:psfile-eps",
        "psfile-eps",
        description="direct psfile= with an embedded-PNG EPS wrapper",
    ),
    Case(
        "special:psfile-raw",
        "psfile-raw",
        assets=("1-4.jpg",),
        description="direct psfile= with raw PNG/JPEG (not an EPS wrapper)",
    ),
    Case(
        "special:psfile-pdf",
        "psfile-pdf",
        description="direct psfile= with a raw PDF page (Form XObject / application/pdf SVG image)",
    ),
    Case(
        "special:epsfile-eps",
        "epsfile",
        description="direct epsfile= with an EPS wrapper",
    ),
    Case(
        "special:xdv-image",
        "xdv-image",
        description="XDV pdf:image special converted by xdvipdfmx",
    ),
    Case(
        "special:xetex-picfile",
        "xetex-picfile",
        description="XeTeXpicfile primitive",
    ),
)


def search_dirs(dirs: tuple[pathlib.Path, ...] | list[pathlib.Path] | None = None):
    if dirs is not None:
        return tuple(pathlib.Path(directory) for directory in dirs)
    return (PDFTEX_TESTS, SHARED_TESTS, LOCAL_FIXTURES)


def locate_fixture(name: str, dirs=None) -> pathlib.Path | None:
    """The first directory holding `name`, preferring the reference tree."""
    for directory in search_dirs(dirs):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def missing_fixtures(case: Case, dirs=None) -> list[str]:
    """Fixture/asset names a case needs and this host does not have."""
    missing: list[str] = []
    if case.fixture and locate_fixture(case.fixture, dirs) is None:
        missing.append(case.fixture)
    if case.kind == "pdftex" and case.fixture != "pdfreuse.tex":
        if locate_fixture("basic.tex", dirs) is None:
            missing.append("basic.tex")
    for asset in case.assets:
        if locate_fixture(asset, dirs) is None:
            missing.append(asset)
    return missing


def fresh_work(work: pathlib.Path) -> pathlib.Path:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    return work


def copy_inputs(case: Case, work: pathlib.Path, dirs=None) -> None:
    if case.kind == "pdftex":
        for name in ("basic.tex", "dump-basic.tex"):
            source = locate_fixture(name, dirs)
            if source is not None:
                shutil.copy2(source, work / name)
    if case.fixture:
        source = locate_fixture(case.fixture, dirs)
        if source is not None:
            shutil.copy2(source, work / case.fixture)
    for asset in case.assets:
        source = locate_fixture(asset, dirs)
        if source is not None:
            shutil.copy2(source, work / asset)


def write_pdfobjfile_assets(work: pathlib.Path) -> None:
    """The files `pdfobjfile.test` creates before running pdfTeX."""
    (work / "pdfobjfile-empty.bin").write_bytes(b"")
    (work / "pdfobjfile-noeol.bin").write_bytes(b"NOEOL-MARKER")
    (work / "pdfobjfile-eol.bin").write_bytes(b"WITHEOL-MARKER\n")
    (work / "pdfobjfile-data.bin").write_bytes(bytes(range(256)) * 80)


def prepare_pdfreuse_assets(work: pathlib.Path, timeout: float) -> tuple[str, str]:
    """Build `pdfreuse-a/b.pdf` with the reference pdfTeX.

    `pdfreuse.test` generates its own input PDFs; a host without pdfTeX cannot
    produce them, which is a visible skip, not a Prelum failure.
    """
    pdftex = texref.resolve_reference(None, "pdftex")
    if pdftex is None:
        return "skipped", "pdftex not found on PATH (needed for pdfreuse input PDFs)"
    commands = (
        (["-ini", "-interaction=batchmode", "pdfreuse"], "pdfreuse.log"),
        (
            ["-fmt=pdfreuse", "-interaction=batchmode", "-jobname=pdfreuse-a", "pdfreuse"],
            "pdfreuse-a.log",
        ),
        (
            ["-fmt=pdfreuse", "-interaction=batchmode", "-jobname=pdfreuse-b", "pdfreuse"],
            "pdfreuse-b.log",
        ),
    )
    for arguments, log_name in commands:
        record = texref.run(pdftex, arguments, cwd=work, timeout=timeout)
        if record.timed_out or record.returncode != 0:
            detail = failure_detail(record, work / log_name)
            return "skipped", f"reference pdftex could not generate pdfreuse assets: {detail}"
    for name in ("pdfreuse.fmt", "pdfreuse-a.pdf", "pdfreuse-b.pdf"):
        if not (work / name).is_file():
            return "skipped", f"reference pdftex wrote no {name}"
    for name in ("x", "y", "z"):
        shutil.copy2(work / "pdfreuse-a.pdf", work / f"pdfreuse-{name}.pdf")
    return "ok", ""


def prelum_command(
    binary: pathlib.Path,
    document: pathlib.Path,
    *,
    target: str | None,
    output_directory: pathlib.Path,
    jobname: str,
    input_dirs=(),
    font_dirs=(),
    format_path: pathlib.Path | None = None,
    ini: bool = False,
    personality: str | None = None,
    outlines: bool = False,
) -> list[str]:
    """The Prelum CLI invocation for one case step."""
    command = [str(binary)]
    if personality:
        command += ["--personality", personality]
    if ini:
        command.append("-ini")
    command.append(str(document))
    if format_path is not None:
        command += ["--format", str(format_path)]
    if target is not None:
        command += ["-T", target]
    if outlines:
        command.append("--outlines")
    command += [
        "--output-directory",
        str(output_directory),
        "--jobname",
        jobname,
    ]
    for directory in input_dirs:
        command += ["--input-dir", str(directory)]
    for directory in font_dirs:
        command += ["--font-dir", str(directory)]
    return command


def parse_failure(stdout: str, stderr: str, log_text: str = "") -> str:
    """The most specific `! ...` line from Prelum's output or log."""
    output_lines = [line.strip() for line in (stdout + "\n" + stderr).splitlines()]
    log_lines = [line.strip() for line in log_text.splitlines()]
    specific = (
        "Undefined control sequence:",
        "not implemented yet",
        "Missing number",
        "Illegal",
        "Missing $",
        "Extra ",
    )
    for line in output_lines:
        if line.startswith("!") and any(word in line for word in specific):
            return line
    for line in output_lines:
        if line.startswith("!"):
            return line
    for line in log_lines:
        if line.startswith("!"):
            return line
    for line in output_lines:
        if line.startswith("prelum:"):
            return line
    lines = [line for line in output_lines if line]
    return lines[0] if lines else ""


def pdf_feature_missing(record: texref.RunRecord) -> bool:
    """Whether a PDF run was refused only because the CLI lacks `pdf`."""
    return PDF_FEATURE_MESSAGE in (record.stdout + record.stderr)


def pdf_feature_skip_reason() -> str:
    return (
        "Prelum CLI was built without the `pdf` feature "
        "(cargo build -p prelum-cli --features pdf)"
    )


def failure_detail(record: texref.RunRecord, log_path: pathlib.Path | None = None) -> str:
    log_text = ""
    if log_path is not None and log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
    if record.timed_out:
        return "timed out"
    detail = parse_failure(record.stdout, record.stderr, log_text)
    if detail:
        return detail
    return f"exit {record.returncode} wrote no diagnostic"


def pdf_has_image(path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    return re.search(rb"/Subtype\s*/Image", path.read_bytes()) is not None


def pdf_has_form(path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    return re.search(rb"/Subtype\s*/Form", path.read_bytes()) is not None


def svg_has_image(path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    return "<image" in text and "data:image/" in text


def svg_has_pdf_image(path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    return "<image" in text and "data:application/pdf;base64," in text


def tiny_png() -> bytes:
    """A deterministic 2x2 RGB PNG used by the direct-special probes."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = (
        bytes([255, 0, 0, 0, 255, 0]),
        bytes([0, 0, 255, 255, 255, 0]),
    )
    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def eps_wrapper(png: bytes) -> str:
    """A minimal Photoshop-style EPS wrapper around `png` (ASCII85)."""
    body = base64.a85encode(png).decode("ascii")
    return (
        "%!PS-Adobe-3.0 EPSF-3.0\n"
        "%%BoundingBox: 0 0 2 2\n"
        f"%%BeginBinary: {len(body)}\n"
        "beginimage\n"
        f"{body}~>\n"
        "%%EndBinary\n"
        "showpage\n"
    )


def tiny_pdf() -> bytes:
    """A deterministic one-page PDF (12x8bp) used by the direct PDF probe."""
    content = b"0.8 0.2 0.1 rg 0 0 12 8 re f\n"
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 12 8] /Contents 4 0 R >>",
        b"<< /Length "
        + str(len(content)).encode("ascii")
        + b" >>\nstream\n"
        + content
        + b"endstream",
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("ascii")
        out += body
        out += b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(out)


def write_special_assets(work: pathlib.Path) -> None:
    png = tiny_png()
    (work / "tiny.png").write_bytes(png)
    (work / "tiny.eps").write_text(eps_wrapper(png), encoding="ascii")
    (work / "tiny.pdf").write_bytes(tiny_pdf())


def input_dirs_for(work: pathlib.Path, dirs=None) -> list[pathlib.Path]:
    directories = [work]
    for directory in search_dirs(dirs):
        if directory.is_dir() and directory not in directories:
            directories.append(directory)
    return directories


def run_prelum_step(
    binary: pathlib.Path,
    document: pathlib.Path,
    *,
    work: pathlib.Path,
    target: str | None,
    jobname: str,
    input_dirs,
    font_dirs,
    timeout: float,
    format_path: pathlib.Path | None = None,
    ini: bool = False,
    personality: str | None = None,
    outlines: bool = False,
) -> tuple[texref.RunRecord, str]:
    command = prelum_command(
        binary,
        document,
        target=target,
        output_directory=work,
        jobname=jobname,
        input_dirs=input_dirs,
        font_dirs=font_dirs,
        format_path=format_path,
        ini=ini,
        personality=personality,
        outlines=outlines,
    )
    record = texref.run(binary, command[1:], cwd=work, timeout=timeout)
    return record, failure_detail(record, work / f"{jobname}.log")


def run_pdftex_case(
    case: Case,
    work: pathlib.Path,
    binary: pathlib.Path,
    timeout: float,
    extra_font_dirs=(),
    dirs=None,
) -> CaseResult:
    if case.fixture is None:
        return CaseResult(case.id, "failed", "no fixture configured")
    fixture = work / case.fixture
    stem = fixture.stem
    input_dirs = input_dirs_for(work, dirs)
    font_dirs = [work, *[pathlib.Path(d) for d in extra_font_dirs]]

    if case.fixture == "pdfobjfile.tex":
        write_pdfobjfile_assets(work)
    if case.fixture == "pdfreuse.tex":
        status, detail = prepare_pdfreuse_assets(work, timeout)
        if status != "ok":
            return CaseResult(case.id, "skipped", detail)

    record, detail = run_prelum_step(
        binary,
        fixture,
        work=work,
        target=None,
        jobname=stem,
        input_dirs=input_dirs,
        font_dirs=font_dirs,
        timeout=timeout,
        ini=True,
    )
    fmt = work / f"{stem}.fmt"
    if record.timed_out or record.returncode != 0 or not fmt.is_file():
        return CaseResult(case.id, "failed", f"format build: {detail}")

    if case.fixture == "pdfreuse.tex":
        outputs = {}
        for jobname, mode in (
            ("pdfreuse-same", "same"),
            ("pdfreuse-copies", "copies"),
        ):
            record, detail = run_prelum_step(
                binary,
                fixture,
                work=work,
                target="pdf",
                jobname=jobname,
                input_dirs=input_dirs,
                font_dirs=font_dirs,
                timeout=timeout,
                format_path=fmt,
            )
            pdf = work / f"{jobname}.pdf"
            if pdf_feature_missing(record):
                return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
            if record.timed_out or record.returncode != 0 or not pdf.is_file():
                return CaseResult(case.id, "failed", f"run {mode}: {detail}")
            outputs[mode] = pdf.read_bytes()
        if outputs["same"] != outputs["copies"]:
            return CaseResult(case.id, "failed", "pdfreuse same/copies PDFs differ")
        return CaseResult(case.id, "passed", "same and copies PDFs are identical")

    jobname = stem
    record, detail = run_prelum_step(
        binary,
        fixture,
        work=work,
        target="pdf",
        jobname=jobname,
        input_dirs=input_dirs,
        font_dirs=font_dirs,
        timeout=timeout,
        format_path=fmt,
    )
    pdf = work / f"{jobname}.pdf"
    if pdf_feature_missing(record):
        return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
    if record.timed_out or record.returncode != 0 or not pdf.is_file():
        return CaseResult(case.id, "failed", f"run: {detail}")
    if case.fixture == "jpgcopy.tex":
        jpeg = (work / "1-4.jpg").read_bytes()
        if jpeg not in pdf.read_bytes():
            return CaseResult(case.id, "failed", "JPEG data not found in PDF")
        return CaseResult(case.id, "passed", "JPEG bytes found in PDF")
    if case.fixture == "pdfobjfile.tex":
        data = pdf.read_bytes()
        if re.search(rb"\d+ 0 obj\nendobj\n", data) is None:
            return CaseResult(case.id, "failed", "empty PDF object changed")
        if b"NOEOL-MARKER\nendobj\n" not in data:
            return CaseResult(case.id, "failed", "missing final newline")
        if b"WITHEOL-MARKER\nendobj\n" not in data:
            return CaseResult(case.id, "failed", "extra final newline")
        if (work / "pdfobjfile-data.bin").read_bytes() not in data:
            return CaseResult(case.id, "failed", "binary stream data changed")
        return CaseResult(case.id, "passed", "PDF file objects match the reference checks")
    if pdf.stat().st_size == 0:
        return CaseResult(case.id, "failed", "PDF is empty")
    return CaseResult(case.id, "passed", "PDF written")


def run_special_case(
    case: Case,
    work: pathlib.Path,
    binary: pathlib.Path,
    timeout: float,
    extra_font_dirs=(),
    dirs=None,
) -> CaseResult:
    write_special_assets(work)
    input_dirs = input_dirs_for(work, dirs)
    font_dirs = [work, *[pathlib.Path(d) for d in extra_font_dirs]]

    def run_doc(
        name: str,
        text: str,
        *,
        target: str,
        jobname: str,
        personality: str | None = None,
        outlines: bool = False,
    ) -> tuple[pathlib.Path, texref.RunRecord, str]:
        document = work / f"{name}.tex"
        document.write_text(text, encoding="ascii")
        record, detail = run_prelum_step(
            binary,
            document,
            work=work,
            target=target,
            jobname=jobname,
            input_dirs=input_dirs,
            font_dirs=font_dirs,
            timeout=timeout,
            personality=personality,
            outlines=outlines,
        )
        return document, record, detail

    def page_doc(special: str) -> str:
        return (
            "\\shipout\\vbox to 120bp{\\vskip 20bp"
            "\\hbox to 120bp{\\special{" + special + "}"
            "\\vrule width 10pt height 10pt\\hfil}\\vfil}\n"
            "\\end\n"
        )

    if case.kind == "psfile-eps":
        text = page_doc('psfile="tiny.eps" rwi=400 rhi=400')
        _, record, detail = run_doc(
            "psfile-eps", text, target="dvi", jobname="psfile-dvi"
        )
        dvi = work / "psfile-dvi.dvi"
        if record.timed_out or record.returncode != 0 or not dvi.is_file():
            return CaseResult(case.id, "failed", f"dvi: {detail}")
        if b"psfile=" not in dvi.read_bytes():
            return CaseResult(case.id, "failed", "DVI lost the psfile= special")
        _, record, detail = run_doc(
            "psfile-eps", text, target="pdf", jobname="psfile-pdf"
        )
        pdf = work / "psfile-pdf.pdf"
        if pdf_feature_missing(record):
            return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
        if record.timed_out or record.returncode != 0 or not pdf_has_image(pdf):
            return CaseResult(case.id, "failed", f"pdf: {detail or 'no image XObject'}")
        _, record, detail = run_doc(
            "psfile-eps",
            text,
            target="svg",
            jobname="psfile-svg",
            outlines=True,
        )
        svg = work / "psfile-svg.svg"
        if record.timed_out or record.returncode != 0 or not svg_has_image(svg):
            return CaseResult(case.id, "failed", f"svg --outlines: {detail or 'no <image>'}")
        return CaseResult(
            case.id,
            "passed",
            "DVI special preserved; PDF and SVG --outlines contain the image",
        )

    if case.kind == "psfile-pdf":
        text = page_doc('psfile="tiny.pdf" rwi=400 rhi=400')
        _, record, detail = run_doc(
            "psfile-pdf", text, target="dvi", jobname="psfile-pdf-dvi"
        )
        dvi = work / "psfile-pdf-dvi.dvi"
        if record.timed_out or record.returncode != 0 or not dvi.is_file():
            return CaseResult(case.id, "failed", f"dvi: {detail}")
        dvi_data = dvi.read_bytes()
        if b"psfile=" not in dvi_data or b"tiny.pdf" not in dvi_data:
            return CaseResult(case.id, "failed", "DVI lost the psfile= special")
        _, record, detail = run_doc(
            "psfile-pdf", text, target="pdf", jobname="psfile-pdf-pdf"
        )
        pdf = work / "psfile-pdf-pdf.pdf"
        if pdf_feature_missing(record):
            return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
        if record.timed_out or record.returncode != 0:
            return CaseResult(case.id, "failed", f"pdf: {detail}")
        if not (pdf_has_form(pdf) or pdf_has_image(pdf)):
            return CaseResult(
                case.id, "failed", "pdf: no Form or image XObject"
            )
        _, record, detail = run_doc(
            "psfile-pdf",
            text,
            target="svg",
            jobname="psfile-pdf-svg",
            outlines=True,
        )
        svg = work / "psfile-pdf-svg.svg"
        if record.timed_out or record.returncode != 0:
            return CaseResult(case.id, "failed", f"svg --outlines: {detail}")
        if not svg_has_pdf_image(svg):
            return CaseResult(
                case.id,
                "failed",
                "svg --outlines: no <image> with application/pdf data URI",
            )
        return CaseResult(
            case.id,
            "passed",
            "DVI special preserved; PDF Form XObject; SVG --outlines application/pdf <image>",
        )

    if case.kind == "psfile-raw":
        failures = []
        for doc_name, asset in (("psfile-raw-png", "tiny.png"), ("psfile-raw-jpeg", "1-4.jpg")):
            text = page_doc(f'psfile="{asset}" rwi=400 rhi=400')
            jobname = "psfile-raw-" + pathlib.Path(asset).stem
            _, record, detail = run_doc(doc_name, text, target="pdf", jobname=jobname)
            pdf = work / f"{jobname}.pdf"
            if pdf_feature_missing(record):
                return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
            if record.timed_out or record.returncode != 0:
                failures.append(f"{asset}: {detail}")
            elif not pdf_has_image(pdf):
                failures.append(f"{asset}: no image XObject")
        if failures:
            return CaseResult(
                case.id,
                "failed",
                "raw psfile is not an EPS wrapper (" + "; ".join(failures) + ")",
            )
        return CaseResult(case.id, "passed", "raw PNG/JPEG psfile produced images")

    if case.kind == "epsfile":
        text = page_doc('epsfile="tiny.eps" rwi=400 rhi=400')
        _, record, detail = run_doc("epsfile-eps", text, target="pdf", jobname="epsfile-pdf")
        pdf = work / "epsfile-pdf.pdf"
        if pdf_feature_missing(record):
            return CaseResult(case.id, "skipped", pdf_feature_skip_reason())
        if record.timed_out or record.returncode != 0:
            return CaseResult(case.id, "failed", f"pdf: {detail}")
        if not pdf_has_image(pdf):
            return CaseResult(
                case.id,
                "failed",
                "epsfile= emitted no image XObject (top-level parser only recognizes psfile=)",
            )
        return CaseResult(case.id, "passed", "epsfile= produced an image")

    if case.kind == "xdv-image":
        text = page_doc("pdf:image width 40pt height 20pt (tiny.png)")
        _, record, detail = run_doc(
            "xdv-image",
            text,
            target="xdv",
            jobname="xdv-image",
            personality="xetex",
        )
        xdv = work / "xdv-image.xdv"
        if record.timed_out or record.returncode != 0 or not xdv.is_file():
            return CaseResult(case.id, "failed", f"xdv: {detail}")
        xdvipdfmx = texref.resolve_reference(None, "xdvipdfmx")
        if xdvipdfmx is None:
            return CaseResult(case.id, "skipped", "xdvipdfmx not found on PATH")
        pdf = work / "xdv-image.pdf"
        convert = texref.run(
            xdvipdfmx, ["-o", str(pdf), str(xdv)], cwd=work, timeout=timeout
        )
        if convert.timed_out or convert.returncode != 0 or not pdf.is_file():
            return CaseResult(
                case.id,
                "failed",
                f"xdvipdfmx: {failure_detail(convert)}",
            )
        if not pdf_has_image(pdf):
            return CaseResult(
                case.id,
                "failed",
                "xdvipdfmx wrote no image XObject from the pdf:image special",
            )
        return CaseResult(
            case.id,
            "passed",
            "XDV pdf:image special converted to an image XObject",
        )

    if case.kind == "xetex-picfile":
        text = (
            "\\shipout\\vbox to 60bp{\\vskip 10bp"
            "\\hbox to 100bp{\\XeTeXpicfile \"tiny.png\" width 40pt height 20pt}\\vfil}\n"
            "\\end\n"
        )
        _, record, detail = run_doc(
            "xetex-picfile",
            text,
            target="xdv",
            jobname="xetex-picfile",
            personality="xetex",
        )
        xdv = work / "xetex-picfile.xdv"
        if record.returncode == 0 and xdv.is_file():
            return CaseResult(case.id, "passed", "XeTeXpicfile accepted")
        return CaseResult(case.id, "failed", detail or f"exit {record.returncode}")

    return CaseResult(case.id, "failed", f"unknown case kind {case.kind!r}")


def run_case(
    case: Case,
    work: pathlib.Path,
    binary: pathlib.Path,
    timeout: float,
    extra_font_dirs=(),
    dirs=None,
) -> CaseResult:
    missing = missing_fixtures(case, dirs)
    if missing:
        return CaseResult(
            case.id,
            "skipped",
            f"missing fixture {', '.join(missing)}",
        )
    fresh_work(work)
    copy_inputs(case, work, dirs)
    if case.kind == "pdftex":
        return run_pdftex_case(case, work, binary, timeout, extra_font_dirs, dirs)
    return run_special_case(case, work, binary, timeout, extra_font_dirs, dirs)


def select_cases(cases, only: list[str]) -> list[Case]:
    if not only:
        return list(cases)
    wanted = set()
    for value in only:
        for part in str(value).split(","):
            if part.strip():
                wanted.add(part.strip())
    known = {case.id for case in cases}
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"unknown image case(s): {', '.join(unknown)}")
    return [case for case in cases if case.id in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "image-corpus"))
    parser.add_argument("--baseline", default=str(BASELINE))
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--only", action="append", default=[], metavar="CASE")
    parser.add_argument("--font-dir", action="append", default=[], metavar="DIR")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    binary = texref.prelum_cli(args.cli).resolve()
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")
    try:
        cases = select_cases(CASES, args.only)
    except ValueError as error:
        return texref.fail(str(error))
    if not cases:
        return texref.skip("no image cases selected")

    work_root = pathlib.Path(args.work).resolve()
    seen: set[str] = set()
    failed: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for case in cases:
        work = work_root / case.id.replace(":", "-")
        result = run_case(
            case,
            work,
            binary,
            args.timeout,
            extra_font_dirs=args.font_dir,
        )
        if result.status == "skipped":
            skipped[case.id] = result.detail
        else:
            seen.add(case.id)
            if result.status == "failed":
                failed[case.id] = result.detail
    if not seen:
        reasons = ", ".join(
            f"{case_id}: {reason}" for case_id, reason in sorted(skipped.items())
        )
        return texref.skip(f"no runnable image cases ({reasons})")

    notes = []
    if skipped:
        notes.append(
            f"{len(skipped)} skipped: "
            + ", ".join(
                f"{case_id} ({reason})" for case_id, reason in sorted(skipped.items())
            )
        )
    return texref.judge(
        "image-corpus",
        seen,
        failed,
        pathlib.Path(args.baseline),
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
