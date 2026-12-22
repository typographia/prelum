#!/usr/bin/env python3
"""J10 XDV parity: Prelum's XDV against XeTeX's XDV, as rendered pages.

Both engines set the same deterministic document: Prelum with
`--personality xetex -T xdv`, the reference with `xetex -no-pdf`.  Each XDV is
turned into a PDF by `xdvipdfmx` and the two pages are rasterised and compared
with the pixel rule of `tools/svg-pixels.py` (0.05% / 8-of-255 tolerance).
Missing `xetex`, `xdvipdfmx`, a PDF rasteriser or a Prelum binary is a visible
SKIP.

The default `--mode rules` document uses only rules, so it needs no fonts and
checks the XDV page structure.  `--mode text` sets `cmr10` text too and needs
a TFM tree (`--font-dir` or kpsewhich); the two modes can be run separately or
together with `--mode both`.

Usage:
    tools/xdv-parity.py [--cli PATH] [--work DIR] [--mode rules|text|both]
                        [--font-dir DIR] [--renderer poppler] [--dpi N]
                        [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import importlib.util
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
SVG_PIXELS = ROOT / "tools" / "svg-pixels.py"
RULES_DOCUMENT = (
    "\\shipout\\vbox{\\hrule width 30pt height 5pt depth 0pt"
    "\\vskip 10pt\\hbox{\\vrule width 10pt height 10pt}}\n"
    "\\end\n"
)
TEXT_DOCUMENT = (
    "\\font\\tenrm=cmr10 at 10pt "
    "\\shipout\\vbox{\\hrule width 30pt height 5pt depth 0pt"
    "\\vskip 10pt\\hbox{\\tenrm Hello}}\n"
    "\\end\n"
)


def load_svg_pixels():
    spec = importlib.util.spec_from_file_location("prelum_svg_pixels", SVG_PIXELS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def document_text(mode: str) -> str:
    if mode == "rules":
        return RULES_DOCUMENT
    if mode == "text":
        return TEXT_DOCUMENT
    if mode == "both":
        return TEXT_DOCUMENT
    raise ValueError(f"unknown XDV parity mode {mode!r}")


def renderer_prerequisite(drawer: str, which=shutil.which) -> str | None:
    if drawer == "poppler":
        if which("pdftoppm") is None:
            return "no PDF rasteriser (install poppler-utils for pdftoppm)"
        return None
    if drawer == "mupdf":
        if which("mutool") is None:
            return "no PDF rasteriser (install mutool)"
        return None
    if drawer == "torcular":
        svg_px = load_svg_pixels()
        if not pathlib.Path(getattr(svg_px, "TORCULAR", "")).is_file():
            return "torcular binary not found"
        return None
    return f"unknown PDF renderer {drawer!r}"


def find_font_dir(explicit: list[str]) -> pathlib.Path | None:
    if explicit:
        for value in explicit:
            path = pathlib.Path(value)
            if path.is_dir():
                return path
        return None
    kpse = shutil.which("kpsewhich")
    if kpse:
        try:
            done = texref.run(
                pathlib.Path(kpse), ["cmr10.tfm"], timeout=10
            )
        except OSError:
            done = None
        if done is not None and done.returncode == 0:
            found = pathlib.Path(done.stdout.strip())
            if found.is_file():
                return found.parent
    for root_name in texref.TFM_ROOTS:
        root = pathlib.Path(root_name)
        if not root.is_dir():
            continue
        for tfm in sorted(root.rglob("cmr10.tfm"), key=str):
            return tfm.parent
    return None


def compare_pages(
    ours_pdf: pathlib.Path,
    reference_pdf: pathlib.Path,
    *,
    dpi: int,
    drawer: str,
    scratch: pathlib.Path,
) -> tuple[str, str]:
    """(status, detail) comparing two PDFs as rendered pixels."""
    svg_px = load_svg_pixels()
    ours_png = scratch / "ours.png"
    ref_png = scratch / "reference.png"
    try:
        svg_px.render_pdf(ours_pdf, ours_png, dpi, drawer)
        svg_px.render_pdf(reference_pdf, ref_png, dpi, drawer)
        w1, h1, a = svg_px.read_png(ours_png)
        w2, h2, b = svg_px.read_png(ref_png)
    except Exception as error:  # noqa: BLE001 - rasteriser failures are gate details
        return "FAIL", f"PDF rasterisation failed: {error}"
    box_a = svg_px.ink_box(a, w1, h1)
    box_b = svg_px.ink_box(b, w2, h2)
    if box_a is None or box_b is None:
        return "FAIL", f"{'Prelum' if box_a is None else 'reference'} XDV rendered blank"
    if (w1, h1) != (w2, h2):
        return "FAIL", f"page size differs: Prelum {w1}x{h1}, reference {w2}x{h2}"
    if any(abs(p - q) > 1 for p, q in zip(box_a, box_b)):
        return "FAIL", f"ink boxes differ: Prelum {box_a}, reference {box_b}"
    count, worst, first, mask = svg_px.compare(
        a, b, w1, h1, w2, h2, box_a, box_b, True
    )
    total = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
    fraction = count / total if total else 1.0
    dx, dy = box_a[0] - box_b[0], box_a[1] - box_b[1]
    moved = abs(dx) > 1 or abs(dy) > 1
    if fraction <= svg_px.TOLERANCE and not moved:
        return (
            "PASS",
            f"{count} of {total} pixels differ ({fraction:.5%}), largest {worst}/255",
        )
    return (
        "FAIL",
        f"{count} of {total} pixels differ ({fraction:.5%}), largest {worst}/255"
        + (f", ink offset {dx},{dy}" if moved else ""),
    )


def run_engine(
    binary: pathlib.Path,
    *,
    personality: str | None,
    args: list[str],
    cwd: pathlib.Path,
    timeout: float,
) -> texref.RunRecord:
    prefix: list[str] = []
    if personality:
        prefix += ["--personality", personality]
    return texref.run(binary, [*prefix, *args], cwd=cwd, timeout=timeout)


def run_mode(
    mode: str,
    *,
    binary: pathlib.Path,
    xetex: pathlib.Path,
    xdvipdfmx: pathlib.Path,
    work: pathlib.Path,
    font_dir: pathlib.Path | None,
    renderer: str,
    dpi: int,
    timeout: float,
) -> int:
    ours_dir = work / f"ours-{mode}"
    ref_dir = work / f"reference-{mode}"
    for directory in (ours_dir, ref_dir):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True)
    text = document_text(mode)
    for directory in (ours_dir, ref_dir):
        (directory / "doc.tex").write_text(text, encoding="ascii")

    prelum_args = [
        "doc.tex",
        "-T",
        "xdv",
        "-o",
        str(ours_dir / "doc.xdv"),
        "--output-directory",
        str(ours_dir),
        "--jobname",
        "doc",
    ]
    if font_dir is not None:
        prelum_args += ["--font-dir", str(font_dir)]
    ours_run = run_engine(
        binary,
        personality="xetex",
        args=prelum_args,
        cwd=ours_dir,
        timeout=timeout,
    )
    if ours_run.timed_out or ours_run.returncode != 0 or not (ours_dir / "doc.xdv").is_file():
        detail = (ours_run.stdout + ours_run.stderr).strip().splitlines()[:1]
        return texref.fail(
            f"Prelum XDV run ({mode}) failed (exit {ours_run.returncode}) {detail}"
        )

    ref_run = run_engine(
        xetex,
        personality=None,
        args=[
            "-no-pdf",
            "-interaction=batchmode",
            "-output-directory",
            str(ref_dir),
            "-jobname",
            "doc",
            "doc.tex",
        ],
        cwd=ref_dir,
        timeout=timeout,
    )
    if ref_run.timed_out or ref_run.returncode != 0 or not (ref_dir / "doc.xdv").is_file():
        detail = (ref_run.stdout + ref_run.stderr).strip().splitlines()[:1]
        return texref.fail(f"reference xetex run ({mode}) failed: {detail}")

    for side, directory in (("ours", ours_dir), ("reference", ref_dir)):
        convert = texref.run(
            xdvipdfmx,
            ["-o", str(directory / "doc.pdf"), str(directory / "doc.xdv")],
            cwd=directory,
            timeout=timeout,
        )
        if convert.timed_out or convert.returncode != 0 or not (directory / "doc.pdf").is_file():
            detail = (convert.stdout + convert.stderr).strip().splitlines()[:1]
            return texref.fail(f"xdvipdfmx failed on {side} XDV: {detail}")

    with tempfile.TemporaryDirectory(prefix="prelum-xdv-parity-") as scratch:
        status, detail = compare_pages(
            ours_dir / "doc.pdf",
            ref_dir / "doc.pdf",
            dpi=dpi,
            drawer=renderer,
            scratch=pathlib.Path(scratch),
        )
    if status != "PASS":
        return texref.fail(f"xdv-parity ({mode}): {detail}")
    print(f"ok   xdv-parity ({mode}): {detail}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "xdv-parity"))
    parser.add_argument("--mode", choices=["rules", "text", "both"], default="rules")
    parser.add_argument("--font-dir", action="append", default=[])
    parser.add_argument(
        "--renderer", choices=["poppler", "mupdf", "torcular"], default="poppler"
    )
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    binary = texref.prelum_cli(args.cli).resolve()
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")
    xetex = texref.resolve_reference(None, "xetex")
    if xetex is None:
        return texref.skip("xetex not found on PATH")
    xdvipdfmx = texref.resolve_reference(None, "xdvipdfmx")
    if xdvipdfmx is None:
        return texref.skip("xdvipdfmx not found on PATH")
    missing = renderer_prerequisite(args.renderer)
    if missing is not None:
        return texref.skip(missing)

    modes = ["rules", "text"] if args.mode == "both" else [args.mode]
    font_dir = None
    if "text" in modes:
        font_dir = find_font_dir(args.font_dir)
        if font_dir is None:
            return texref.skip(
                "no cmr10.tfm found (install TeX Live fonts or pass --font-dir)"
            )

    work = pathlib.Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    failed = False
    for mode in modes:
        code = run_mode(
            mode,
            binary=binary,
            xetex=xetex,
            xdvipdfmx=xdvipdfmx,
            work=work,
            font_dir=font_dir,
            renderer=args.renderer,
            dpi=args.dpi,
            timeout=args.timeout,
        )
        if code != 0:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
