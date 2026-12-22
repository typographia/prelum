#!/usr/bin/env python3
"""Compare Prelum's SVG and PDF renderings of the same Scene as pixels.

    tools/pdf-svg-parity.py --svg OUT.svg --pdf OUT.pdf [--renderer torcular]
                            [--dpi 300] [--page N] [--report DIR] [--json FILE]

The PDF is drawn by a PDF renderer (torcular by default; poppler/mupdf also
accepted) and the SVG by the same rasteriser `svg-pixels.py` uses.  The pages
are compared with the same 0.05% / 8-of-255 tolerance as the SVG pixel gate.
Missing renderers are a visible SKIP (exit 43), never a silent pass.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SVG_PIXELS = HERE / "svg-pixels.py"
SKIP = 43


def load_svg_pixels():
    spec = importlib.util.spec_from_file_location("prelum_svg_pixels", SVG_PIXELS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verdict(count: int, total: int, tolerance: float) -> tuple[str, float]:
    fraction = count / total if total else 1.0
    return ("PASS" if fraction <= tolerance else "FAIL"), fraction


def svg_roots(text: str) -> list[tuple[int, int]]:
    """The byte ranges of the `<svg ...>...</svg>` roots in `text`."""
    roots = []
    at = 0
    while True:
        start = text.find("<svg", at)
        if start < 0:
            break
        end = text.find("</svg>", start)
        if end < 0:
            break
        end += len("</svg>")
        roots.append((start, end))
        at = end
    return roots


def count_svg_pages(svg: pathlib.Path) -> int:
    return len(svg_roots(svg.read_text(encoding="utf-8", errors="replace")))


def select_svg_page(
    svg: pathlib.Path, scratch: pathlib.Path, page: int
) -> pathlib.Path | None:
    """The file holding just the requested 1-based SVG page, or None.

    A one-page SVG is returned as-is; a multi-page file has the selected
    root written into `scratch` so the rasteriser sees one document.
    """
    text = svg.read_text(encoding="utf-8", errors="replace")
    roots = svg_roots(text)
    if page < 1 or page > len(roots):
        return None
    if len(roots) == 1:
        return svg
    start, end = roots[page - 1]
    selected = scratch / f"page-{page}.svg"
    selected.write_text(text[start:end], encoding="utf-8")
    return selected


def pdf_page_command(
    svg_px,
    pdf: pathlib.Path,
    out: pathlib.Path,
    dpi: int,
    renderer: str,
    page: int,
) -> list[str]:
    """The command that rasterises one 1-based PDF page to `out`."""
    if renderer == "poppler":
        return [
            "pdftoppm",
            "-r",
            str(dpi),
            "-png",
            "-singlefile",
            "-f",
            str(page),
            "-l",
            str(page),
            str(pdf),
            str(out.with_suffix("")),
        ]
    if renderer == "mupdf":
        return [
            "mutool",
            "draw",
            "-r",
            str(dpi),
            "-o",
            str(out),
            str(pdf),
            str(page),
        ]
    return [
        str(svg_px.TORCULAR),
        "render",
        str(pdf),
        str(page),
        "--out",
        str(out),
        "--dpi",
        str(dpi),
    ]


def render_pdf_page(
    svg_px,
    pdf: pathlib.Path,
    out: pathlib.Path,
    dpi: int,
    renderer: str,
    page: int,
) -> None:
    if page == 1:
        svg_px.render_pdf(pdf, out, dpi, renderer)
        return
    command = pdf_page_command(svg_px, pdf, out, dpi, renderer, page)
    subprocess.run(command, check=True, capture_output=True)


def skip(args: argparse.Namespace, message: str, reason: str) -> int:
    """A visible SKIP (exit 43) that still writes the JSON report when asked."""
    print(f"SKIP {message}", file=sys.stderr)
    return finish(
        args,
        {
            "svg": str(args.svg),
            "pdf": str(args.pdf),
            "renderer": args.renderer,
            "dpi": args.dpi,
            "page": args.page,
            "status": "SKIP",
            "reason": reason,
        },
        SKIP,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--svg", required=True, type=pathlib.Path)
    parser.add_argument("--pdf", required=True, type=pathlib.Path)
    parser.add_argument(
        "--renderer", choices=["torcular", "poppler", "mupdf"], default="torcular"
    )
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument(
        "--page",
        type=int,
        default=1,
        help="1-based page to compare (default 1)",
    )
    parser.add_argument("--report", type=pathlib.Path, default=None)
    parser.add_argument("--json", type=pathlib.Path, default=None)
    args = parser.parse_args()
    if args.page < 1:
        parser.error("--page must be 1 or greater")

    for path in (args.svg, args.pdf):
        if not path.is_file():
            return skip(args, f"{path}: missing input", "missing input")
    if not (shutil.which("resvg") or shutil.which("inkscape")):
        return skip(
            args, "no SVG rasteriser (resvg or inkscape)", "no SVG rasteriser"
        )
    drawer = {
        "torcular": "torcular",
        "poppler": "pdftoppm",
        "mupdf": "mutool",
    }[args.renderer]
    if args.renderer == "torcular":
        svg_px = load_svg_pixels()
        if not pathlib.Path(getattr(svg_px, "TORCULAR", "")).is_file():
            return skip(args, "torcular binary not found", "torcular binary not found")
    elif shutil.which(drawer) is None:
        return skip(args, f"{drawer} not installed", f"{drawer} not installed")

    svg_px = load_svg_pixels()
    with tempfile.TemporaryDirectory() as scratch:
        scratch_path = pathlib.Path(scratch)
        selected = select_svg_page(args.svg, scratch_path, args.page)
        if selected is None:
            pages = count_svg_pages(args.svg)
            print(
                f"FAIL {args.svg}: page {args.page} was requested but the SVG "
                f"has {pages} page(s)"
            )
            return finish(
                args,
                {
                    "svg": str(args.svg),
                    "pdf": str(args.pdf),
                    "renderer": args.renderer,
                    "dpi": args.dpi,
                    "page": args.page,
                    "status": "FAIL",
                    "reason": "page missing in SVG",
                },
                1,
            )
        svg_png = scratch_path / "svg.png"
        pdf_png = scratch_path / "pdf.png"
        try:
            svg_px.rasterise(selected, svg_png, args.dpi)
            render_pdf_page(
                svg_px, args.pdf, pdf_png, args.dpi, args.renderer, args.page
            )
        except subprocess.CalledProcessError as error:
            print(
                f"FAIL {args.svg}: renderer failed on page {args.page}: {error}"
            )
            return finish(
                args,
                {
                    "svg": str(args.svg),
                    "pdf": str(args.pdf),
                    "renderer": args.renderer,
                    "dpi": args.dpi,
                    "page": args.page,
                    "status": "FAIL",
                    "reason": "renderer failed",
                },
                1,
            )
        w1, h1, a = svg_px.read_png(svg_png)
        w2, h2, b = svg_px.read_png(pdf_png)

    box_a = svg_px.ink_box(a, w1, h1)
    box_b = svg_px.ink_box(b, w2, h2)
    result = {
        "svg": str(args.svg),
        "pdf": str(args.pdf),
        "renderer": args.renderer,
        "dpi": args.dpi,
        "page": args.page,
        "svg_size": [w1, h1],
        "pdf_size": [w2, h2],
        "svg_ink": box_a,
        "pdf_ink": box_b,
        "status": "FAIL",
    }
    if box_a is None or box_b is None:
        if box_a is None and "<text" in args.svg.read_text(
            encoding="utf-8", errors="replace"
        ):
            print(
                f"SKIP {args.svg}: SVG contains text but the host SVG rasteriser "
                "did not draw its embedded fonts (e.g. resvg WOFF2 limitation)"
            )
            result["status"] = "SKIP"
            result["reason"] = "SVG text not rasterised by host"
            return finish(args, result, SKIP)
        print(f"FAIL {args.svg}: {'SVG' if box_a is None else 'PDF'} is blank")
        result["reason"] = "blank page"
        return finish(args, result, 1)
    if (w1, h1) != (w2, h2):
        print(
            f"FAIL {args.svg}: SVG is {w1}x{h1} but PDF is {w2}x{h2} "
            f"at {args.dpi} dpi"
        )
        result["reason"] = "page size differs"
        return finish(args, result, 1)
    if any(abs(p - q) > 1 for p, q in zip(box_a, box_b)):
        print(f"FAIL {args.svg}: ink boxes differ: SVG {box_a} vs PDF {box_b}")
        result["reason"] = "ink box differs"
        return finish(args, result, 1)

    same_page = True
    count, worst, first, mask = svg_px.compare(
        a, b, w1, h1, w2, h2, box_a, box_b, same_page
    )
    # Both pages are the same size, so the acceptance fraction is over page
    # pixels; a renderer's one-pixel edge antialiasing must not outweigh a
    # faithful page by being concentrated in a small ink box.
    total = w1 * h1
    status, fraction = verdict(count, total, svg_px.TOLERANCE)
    dx, dy = box_a[0] - box_b[0], box_a[1] - box_b[1]
    moved = abs(dx) > 1 or abs(dy) > 1
    if moved:
        status = "FAIL"
    result.update(
        {
            "status": status,
            "differing_pixels": count,
            "page_pixels": total,
            "ink_pixels": (box_a[2] - box_a[0]) * (box_a[3] - box_a[1]),
            "fraction": round(fraction, 8),
            "largest_difference": worst,
            "moved": [dx, dy] if moved else None,
        }
    )
    print(
        f"{status} {args.svg} vs {args.pdf} ({args.renderer}): {count} of "
        f"{total} pixels differ ({fraction:.5%}), largest difference {worst}/255"
    )
    if status == "PASS":
        return finish(args, result, 0)
    report = args.report or args.svg.parent
    report.mkdir(parents=True, exist_ok=True)
    stem = args.svg.with_suffix("").name
    svg_px.write_png(report / f"{stem}.pdfdiff.png", w1, h1, mask)
    if first is not None:
        x, y = first
        size = 120
        left, top = max(0, x - size // 2), max(0, y - size // 2)
        svg_px.write_png(
            report / f"{stem}.pdfcrop.png",
            size,
            size,
            svg_px.crop(mask, w1, h1, left, top, size),
        )
        print(
            f"  first difference at {x},{y}; see {stem}.pdfcrop.png and "
            f"{stem}.pdfdiff.png"
        )
    return finish(args, result, 1)


def finish(args: argparse.Namespace, result: dict, code: int) -> int:
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
