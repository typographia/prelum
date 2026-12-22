#!/usr/bin/env python3
"""J7 PDF oracle: Prelum's PDF and SVG renderings of one Scene match.

Runs one deterministic rule-only document through the Prelum CLI twice:
`-T svg --outlines` and `-T pdf`.  The two pages are then compared with
`tools/pdf-svg-parity.py` (0.05% / 8-of-255 tolerance, same as the SVG pixel
gate).  A Prelum binary built without the `pdf` feature, a missing rasteriser
or a missing PDF renderer is a visible SKIP, never a silent pass.

Usage:
    tools/pdf-oracle.py [--cli PATH] [--work DIR] [--renderer poppler]
                        [--dpi N] [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
PARITY = ROOT / "tools" / "pdf-svg-parity.py"
# Pixel-aligned fixture for the 300 dpi oracle.  600 bp is 2500 px at 300 dpi
# and every rule edge is a multiple of 150 bp, which is both an exact TeX sp
# value and 625 px on the grid.  The 1 in offset is removed so the top-left
# corner starts at (0, 0), and the horizontal/vertical rules exercise the page
# flip, hrule/vrule mapping and distinct widths without fractional pixel edges.
# Alignment only avoids rasteriser edge-sampling differences; the 0.05% /
# 8-of-255 tolerance is unchanged.
DOCUMENT = (
    "\\hoffset=-1in \\voffset=-1in\n"
    "\\shipout\\vbox to 600bp{%\n"
    "  \\hbox to 600bp{}%\n"
    "  \\hrule width 600bp height 300bp depth 0bp\n"
    "  \\nointerlineskip\n"
    "  \\hbox to 600bp{\\vrule width 150bp height 300bp depth 0bp"
    "\\hskip 150bp\\vrule width 300bp height 300bp depth 0bp\\hfil}\n"
    "  \\vfil\n"
    "}\n"
    "\\end\n"
)
PDF_FEATURE_MESSAGE = "needs a build with the `pdf` feature"


def document_text() -> str:
    return DOCUMENT


def pdf_skip_reason(output: str, pdf_path: pathlib.Path) -> str | None:
    """Why the PDF side cannot be judged, or None when a PDF was written."""
    if PDF_FEATURE_MESSAGE in output:
        return "Prelum CLI was built without the `pdf` feature (cargo build -p prelum-cli --features pdf)"
    if not pdf_path.is_file():
        return "Prelum wrote no PDF"
    if pdf_path.stat().st_size == 0:
        return "Prelum wrote an empty PDF"
    return None


def parity_skip_reason(returncode: int, output: str) -> str | None:
    """Why pdf-svg-parity could not judge the pair, or None otherwise."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    skip_line = next(
        (
            line[4:].lstrip(": ").strip()
            for line in lines
            if line.startswith("SKIP ") or line.startswith("SKIP:")
        ),
        "",
    )
    if returncode == 43 or skip_line:
        return skip_line or "pdf-svg-parity skipped"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "pdf-oracle"))
    parser.add_argument(
        "--renderer", choices=["torcular", "poppler", "mupdf"], default="poppler"
    )
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    binary = texref.prelum_cli(args.cli).resolve()
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")
    if not PARITY.is_file():
        return texref.fail(f"missing PDF/SVG parity tool at {PARITY}")

    work = pathlib.Path(args.work).resolve()
    out = work / "out"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    document = work / "oracle.tex"
    document.write_text(document_text(), encoding="ascii")

    svg = out / "oracle.svg"
    svg_run = texref.run(
        binary,
        [
            str(document),
            "-T",
            "svg",
            "--outlines",
            "--output-directory",
            str(out),
            "--jobname",
            "oracle",
        ],
        cwd=out,
        timeout=args.timeout,
    )
    if svg_run.timed_out or svg_run.returncode != 0 or not svg.is_file():
        detail = (svg_run.stdout + svg_run.stderr).strip().splitlines()[:1]
        return texref.fail(f"Prelum SVG run failed (exit {svg_run.returncode}) {detail}")

    pdf = out / "oracle.pdf"
    pdf_run = texref.run(
        binary,
        [
            str(document),
            "-T",
            "pdf",
            "--output-directory",
            str(out),
            "--jobname",
            "oracle",
        ],
        cwd=out,
        timeout=args.timeout,
    )
    if pdf_run.timed_out:
        return texref.fail(f"Prelum PDF run timed out after {args.timeout:g}s")
    skip = pdf_skip_reason(pdf_run.stdout + pdf_run.stderr, pdf)
    if skip is not None:
        return texref.skip(skip)

    record = texref.run(
        pathlib.Path(sys.executable),
        [
            str(PARITY),
            "--svg",
            str(svg),
            "--pdf",
            str(pdf),
            "--renderer",
            args.renderer,
            "--dpi",
            str(args.dpi),
        ],
        cwd=ROOT,
        timeout=args.timeout,
    )
    if record.timed_out:
        return texref.fail(f"pdf-svg-parity timed out after {args.timeout:g}s")
    output = (record.stdout + "\n" + record.stderr).strip()
    skip = parity_skip_reason(record.returncode, output)
    if skip is not None:
        return texref.skip(skip)
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if record.returncode != 0:
        fail_line = next(
            (line[5:].strip() for line in reversed(lines) if line.startswith("FAIL ")),
            lines[-1] if lines else f"pdf-svg-parity exit {record.returncode}",
        )
        return texref.fail(fail_line)
    print(f"ok   pdf-oracle: {lines[-1] if lines else 'SVG and PDF agree'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
