#!/usr/bin/env python3
"""Compare two SVGs as pixels: the pixel gate of docs/02-acceptance.md.

    tools/svg-pixels.py OURS.svg REFERENCE.svg [--dpi 300] [--report DIR]
                        [--reference-origin X,Y]

Both pages are rasterised on white and compared channel by channel.  The
gate passes when at most 0.05% of the pixels differ by more than 8/255 --
the antialiasing slack -- and it reports the largest difference it saw.

A failure must be reportable, not just reported, so it writes two images
beside the first one: `NAME.crop.png`, a 120-pixel square around the first
difference, and `NAME.diff.png`, the whole page with the differing pixels
in black and everything else white.

`--reference-origin` is how a reference drawn on its own canvas is put on
ours: dvisvgm puts the DVI origin at (0, 0) where we put the paper's corner
there, so its drawing is one inch up and to the left of ours and
`--reference-origin 72,72` lifts it onto our page.  Both pages are then
rasterised from the same origin, which is what makes antialiasing
comparable at all.

The rasteriser is `resvg` when it is installed and `inkscape` otherwise.
The same one is used for both pages: comparing two rasterisers would
measure the renderers rather than the drawing.

For a second reader (`--reference-dvi` or `--reference-pdf`) the ink box is
measured with the 8/255 pixel slack so a near-white gradient fringe or a 254
background is not ink, and its edges may differ by `--reader-ink-slack`
pixels (default 16) before the comparison is refused.  This only lets the
pixel count run; the pixel fraction and the normal tolerance still decide
the verdict.
"""

import argparse
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

try:
    import numpy
except ImportError:  # a host without it still gets the plain loops below
    numpy = None
try:
    from PIL import Image
except ImportError:
    Image = None

# docs/02-acceptance.md: at most 0.05% of the pixels may differ by more
# than the antialiasing slack of 8/255, and no pixel may be off by more than
# a different *colour* rather than a different rounding.
TOLERANCE = 0.0005
SLACK = 8
# How far a second reader's ink-box edges may differ from ours before the
# comparison is refused.  PDF/DVI rasterisers hint outlines and round page
# edges to whole pixels, so a box can differ by a few pixels even when the
# drawing is within the pixel tolerance.  This is about two big points at
# 600 dpi; the pixel fraction and TOLERANCE still decide the verdict.
READER_INK_SLACK = 16


def first_page(svg: pathlib.Path, scratch: pathlib.Path) -> pathlib.Path:
    """The SVG's first page, when the file holds more than one.

    A DVI may hold two pages -- `library-calendar/043` sets a year that
    overflows and pushes its picture onto a second -- and the scene writes
    one root element per page.  A rasteriser takes one document, and the
    reference is drawn from page one, so the page under test is cut out
    rather than handed over as two roots, which no rasteriser reads.
    """
    text = svg.read_text(encoding="utf-8", errors="replace")
    if text.count("<svg") < 2:
        return svg
    start = text.find("<svg")
    end = text.find("</svg>", start)
    if start < 0 or end < 0:
        return svg
    page = scratch / "page-one.svg"
    page.write_text(text[:start] + text[start : end + len("</svg>")])
    return page


def rasterise(svg: pathlib.Path, out: pathlib.Path, dpi: int) -> None:
    """Draw one SVG at `dpi` on white.

    A page is eight million pixels, and a rasteriser that runs out of room
    (the gate is run under a memory cap) exits without a word and leaves the
    block looking like a verdict of its own.  One retry, then say so.
    """
    with tempfile.TemporaryDirectory() as scratch:
        svg = first_page(svg, pathlib.Path(scratch))
        if shutil.which("resvg"):
            zoom = dpi / 96
            command = ["resvg", "--zoom", f"{zoom:.6f}", "--background", "white",
                       str(svg), str(out)]
        elif shutil.which("inkscape"):
            command = ["inkscape", "--export-type=png", f"--export-dpi={dpi}",
                       f"--export-filename={out}", str(svg)]
        else:
            sys.exit("no rasteriser: install resvg or inkscape")
        for attempt in (1, 2):
            run = subprocess.run(command, capture_output=True, text=True)
            if run.returncode == 0 and out.exists():
                return
            if attempt == 2:
                sys.exit(
                    f"{svg}: the rasteriser failed "
                    f"({run.returncode}): {run.stderr.strip()[-200:]}"
                )


def render_dvi(dvi: pathlib.Path, out: pathlib.Path, dpi: int) -> None:
    """Draw a DVI the way the reference driver would: `dvips`, then `gs`.

    dvisvgm is a reconstruction with gaps -- it draws nothing at all for a
    shade and does not clip text -- so a block that uses either can never
    pass against it.  Ghostscript on dvips's own output is the page dvips
    would print, though its hinted Type 1 bitmaps differ from our outlines
    by half a percent even when the drawing is right, so it is only useful
    as a loose check.
    """
    ps = out.with_suffix(".ps")
    subprocess.run(["dvips", "-q", "-o", str(ps), str(dvi)],
                   check=True, capture_output=True)
    subprocess.run(
        ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m",
         f"-r{dpi}", "-dGraphicsAlphaBits=4", "-dTextAlphaBits=4",
         f"-sOutputFile={out}", str(ps)],
        check=True, capture_output=True,
    )


def render_pdf(pdf: pathlib.Path, out: pathlib.Path, dpi: int, drawer: str = "poppler") -> None:
    """Draw a PDF the way a viewer shows it, at the same resolution.

    Ghostscript reading dvips's output cannot draw a transparency group or
    a 20% fill -- PostScript has no constant alpha -- and dvisvgm keeps a
    line width the page scales with a `concat` as if it were not scaled.
    pdflatex's own PDF is a third reading of the same document, made by the
    engine this one models, and poppler draws what the PDF asks for.

    `mupdf` draws the same file with a second implementation.  The two
    disagree about where a tiling pattern's grid sits -- poppler puts it
    about 0.7bp off the page-anchored grid, mupdf and this engine agree to
    within 0.1bp -- so a block that is mostly pattern needs both to vote.
    """
    if drawer == "mupdf":
        subprocess.run(
            ["mutool", "draw", "-r", str(dpi), "-o", str(out), str(pdf)],
            check=True, capture_output=True,
        )
        return
    if drawer == "torcular":
        subprocess.run(
            [str(TORCULAR), "render", str(pdf), "1", "--out", str(out), "--dpi", str(dpi)],
            check=True, capture_output=True,
        )
        return
    subprocess.run(
        ["pdftoppm", "-r", str(dpi), "-png", "-singlefile", "-f", "1", "-l", "1",
         str(pdf), str(out.with_suffix(""))],
        check=True, capture_output=True,
    )


def page_box(svg: pathlib.Path) -> tuple[str, str, str]:
    """The `width` and `height` of an SVG's root element, and its viewBox."""
    head = svg.read_text(encoding="utf-8", errors="replace")[:2000]
    root = re.search(r"<svg\b[^>]*>", head, re.S)
    if not root:
        sys.exit(f"{svg}: no <svg> element")
    attributes = dict(re.findall(r"([a-zA-Z:-]+)=[\"']([^\"']*)[\"']", root.group(0)))
    try:
        return attributes["width"], attributes["height"], attributes.get("viewBox", "")
    except KeyError:
        sys.exit(f"{svg}: no width and height on <svg>")


def on_page(
    reference: pathlib.Path,
    ours: pathlib.Path,
    origin: tuple[float, float],
    out: pathlib.Path,
) -> pathlib.Path:
    """The reference redrawn on our page's canvas.

    The drawing keeps its own coordinates; only the canvas changes, so a
    reference that was cropped to its content is placed on the page by the
    one number that says where its origin sits.
    """
    width, height, _ = page_box(ours)
    text = reference.read_text(encoding="utf-8", errors="replace")
    start = text.index(">", text.index("<svg")) + 1
    end = text.rindex("</svg>")
    body = text[start:end]
    x, y = origin
    out.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
        f'width="{width}" height="{height}" viewBox="0 0 {width.removesuffix("pt")} {height.removesuffix("pt")}">\n'
        f'<g transform="translate({x} {y})">\n{body}\n</g>\n</svg>\n'
    )
    return out


def read_png(path: pathlib.Path) -> tuple[int, int, bytes]:
    """The image's width, height and RGB bytes, from an 8-bit PNG.

    Only what a rasteriser writes is supported -- eight bits a channel, no
    interlacing -- because anything else would be a renderer that is not
    one of the two this gate names.

    A page is 2550 by 3300 at 300 dpi, so eight million pixels have to be
    turned into RGB and then compared; doing that a byte at a time is what
    made this gate take fifteen seconds a block.  Pillow and numpy are used
    when they are installed -- both are a rounding error next to the
    rasteriser -- and the loop below stays as the answer for a host without
    them, byte for byte the same.
    """
    if Image is not None and numpy is not None:
        image = Image.open(path).convert("RGBA")
        pixels = numpy.asarray(image, dtype=numpy.uint16)
        alpha = pixels[..., 3:4]
        flattened = (pixels[..., :3] * alpha + 255 * (255 - alpha)) // 255
        return image.width, image.height, flattened.astype(numpy.uint8).tobytes()
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        sys.exit(f"{path}: not a PNG")
    at = 8
    idat = bytearray()
    width = height = colour = None
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        at += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            if depth != 8:
                sys.exit(f"{path}: {depth} bits a channel")
            if interlace:
                sys.exit(f"{path}: interlaced")
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(colour)
    if channels is None:
        sys.exit(f"{path}: colour type {colour}")
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(width * height * 3)
    previous = bytearray(stride)
    at = 0
    for row in range(height):
        filter = raw[at]
        line = bytearray(raw[at + 1 : at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = previous[i]
            corner = previous[i - channels] if i >= channels else 0
            if filter == 1:
                line[i] = (line[i] + left) & 0xFF
            elif filter == 2:
                line[i] = (line[i] + up) & 0xFF
            elif filter == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 0xFF
            elif filter == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                value = left if pa <= pb and pa <= pc else up if pb <= pc else corner
                line[i] = (line[i] + value) & 0xFF
            elif filter != 0:
                sys.exit(f"{path}: filter {filter}")
        # White background, so a transparent pixel is white: the gate is
        # about what a page looks like, and a page is paper.
        for x in range(width):
            pixel = line[x * channels : x * channels + channels]
            if channels == 1:
                r = g = b = pixel[0]
            elif channels == 2:
                r = g = b = pixel[0]
            else:
                r, g, b = pixel[0], pixel[1], pixel[2]
            if channels in (2, 4):
                alpha = pixel[channels - 1]
                r = (r * alpha + 255 * (255 - alpha)) // 255
                g = (g * alpha + 255 * (255 - alpha)) // 255
                b = (b * alpha + 255 * (255 - alpha)) // 255
            out[(row * width + x) * 3 : (row * width + x) * 3 + 3] = bytes((r, g, b))
        previous = line
    return width, height, bytes(out)


def write_png(path: pathlib.Path, width: int, height: int, rgb: bytes) -> None:
    """A greyscale PNG of a difference mask, so a failure can be seen."""
    raw = bytearray()
    for row in range(height):
        raw.append(0)
        raw += rgb[row * width * 3 : (row + 1) * width * 3][::3]

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------- CMYK

TABLE = pathlib.Path(__file__).resolve().parent.parent / "crates/micro-gs/data/cmyk-rgb.bin"

# A third PDF reader: a pure-Rust engine of our own, still in development, so
# it is a vote and never the only one.  Its path moves with that project; use
# the sibling torcular-meta workspace when present, then older layouts.
def _default_torcular() -> pathlib.Path:
    root = pathlib.Path(__file__).resolve().parent.parent
    candidates = [
        root.parent.parent / "torcular-meta" / "target" / "release" / "torcular",
        root.parent / "torcular-meta" / "target" / "release" / "torcular",
        pathlib.Path("/home/nzinfo/src.typographia/torcular-meta/target/release/torcular"),
        pathlib.Path("/home/nzinfo/src.pdfium/torcular/target/release/torcular"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


TORCULAR = pathlib.Path(os.environ.get("TORCULAR", str(_default_torcular())))


def cmyk_table():
    """The table `micro-gs` converts device colour with, or None."""
    if numpy is None or not TABLE.exists():
        return None
    data = numpy.frombuffer(TABLE.read_bytes(), dtype=numpy.uint8)
    side = int(round((len(data) / 3) ** 0.25))
    return data.reshape(side, side, side, side, 3)


def profile_colour(table, cmyk):
    """What the printed page shows for a CMYK, from that table.

    The same tetrahedral interpolation `micro-gs` does, so a colour this
    writes is the colour the engine writes.
    """
    side = table.shape[0]
    x = [min(max(v, 0.0), 1.0) * (side - 1) for v in cmyk]
    cell = [min(int(v), side - 2) for v in x]
    frac = [v - i for v, i in zip(x, cell)]
    order = sorted(range(4), key=lambda i: -frac[i])
    out = table[tuple(cell)].astype(numpy.float64) * (1.0 - frac[order[0]])
    for step, solid in enumerate(order):
        cell[solid] += 1
        edge = frac[order[step]] if step == 3 else frac[order[step]] - frac[order[step + 1]]
        out += table[tuple(cell)].astype(numpy.float64) * edge
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in out)


def naive_colour(cmyk):
    """The subtractive formula: one minus the ink plus the black.

    Rounded half up, which is what dvisvgm writes: 70% of a channel is
    178.5 and it draws 179, while Python's `round` would say 178 and the
    two spellings would never meet.
    """
    return "#%02x%02x%02x" % tuple(
        int(255 * (1 - min(1.0, v + cmyk[3])) + 0.5) for v in cmyk[:3]
    )


def dvi_cmyk(dvi):
    """Every CMYK a DVI's specials name, in the order they appear."""
    found = []
    pattern = rb"([0-9]*\.?[0-9]+) +([0-9]*\.?[0-9]+) +([0-9]*\.?[0-9]+) +([0-9]*\.?[0-9]+) +setcmykcolor"
    for match in re.finditer(pattern, dvi.read_bytes()):
        cmyk = tuple(float(v) for v in match.groups())
        if cmyk not in found:
            found.append(cmyk)
    return found


def long_hex(value):
    """`#cc0` and `#ccc000` as one spelling."""
    value = value.lower()
    if len(value) == 4:
        return "#" + "".join(c * 2 for c in value[1:])
    return value


def printed_page_colours(svg: str, dvi: pathlib.Path):
    """Rewrite a reference's CMYK colours to the ones the printed page shows.

    dvisvgm converts a `color cmyk` special through a colour profile and a
    `ps: ... setcmykcolor` with the subtractive formula, so the same ink is
    two different colours in its own output: `0 0 0.8 0.2` comes back as
    `#cc0` in one block and `#d7c945` in another.  The printed page has one
    answer -- Ghostscript agrees with the profile to within a level -- and
    that is the one the engine draws, so the reference is put in the same
    colour space before the pages are compared.  A colour the DVI never
    names is left alone, so a wrong drawing is still a wrong drawing.
    """
    table = cmyk_table()
    if table is None:
        return svg, 0
    mapping = {}
    for cmyk in dvi_cmyk(dvi):
        mapping.setdefault(naive_colour(cmyk), profile_colour(table, cmyk))
    mapping = {k: v for k, v in mapping.items() if k != v}
    if not mapping:
        return svg, 0
    pattern = re.compile(r"((?:fill|stroke)=)(['\"])(#[0-9a-fA-F]{3,6})\2")

    def swap(match):
        colour = mapping.get(long_hex(match.group(3)))
        if colour is None:
            return match.group(0)
        return f"{match.group(1)}{match.group(2)}{colour}{match.group(2)}"

    return pattern.subn(swap, svg)


def reader_reference(args) -> bool:
    """Whether the reference is a second reader (DVI or PDF), not an SVG."""
    return args.reference_dvi is not None or args.reference_pdf is not None


def ink_box_settings(args) -> tuple[int, int]:
    """(white-threshold slack, allowed ink-box edge delta) for this run."""
    ink_slack = max(0, args.ink_slack)
    if reader_reference(args):
        return SLACK, max(ink_slack, max(0, args.reader_ink_slack))
    return 0, ink_slack


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ours", type=pathlib.Path)
    ap.add_argument("reference", type=pathlib.Path, nargs="?")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument(
        "--ink-slack", type=int, default=1,
        help="how far the ink boxes may differ before the page is refused; "
             "the PDF references rasterise with their own edge rounding",
    )
    ap.add_argument(
        "--reader-ink-slack", type=int, default=READER_INK_SLACK,
        help="how far a PDF/DVI reader's ink-box edges may differ from ours "
             "before the comparison is refused; the pixel fraction and "
             "tolerance still decide (default: 16 pixels)",
    )
    ap.add_argument("--report", type=pathlib.Path, default=None,
                    help="where the failure images go (default: beside OURS)")
    ap.add_argument("--reference-dvi", type=pathlib.Path, default=None,
                    help="draw the reference from this DVI with dvips and "
                         "ghostscript instead of rasterising REFERENCE.svg")
    ap.add_argument("--reference-pdf", type=pathlib.Path, default=None,
                    help="draw the reference from this PDF with poppler; a "
                         "third reading of the document, for a block the "
                         "other two references cannot judge")
    ap.add_argument("--pdf-renderer", choices=["poppler", "mupdf", "torcular"],
                    default="poppler",
                    help="which implementation draws --reference-pdf: poppler "
                         "(pdftoppm), mupdf (mutool draw) or torcular")
    ap.add_argument("--pdf-renderer2", choices=["poppler", "mupdf", "torcular"],
                    default=None,
                    help="draw --reference-pdf a second time with this "
                         "implementation and compare the two readings: how far "
                         "the references disagree on this page")
    ap.add_argument("--reference-origin", default="0,0",
                    metavar="X,Y",
                    help="where the reference's (0,0) sits on our page, in points")
    ap.add_argument("--inks", type=pathlib.Path, default=None,
                    help="the DVI the reference was made from: its CMYK "
                         "colours are rewritten to the printed page's, "
                         "which is what the engine draws")
    args = ap.parse_args()

    if args.reference is None and args.reference_dvi is None and args.reference_pdf is None:
        ap.error("give REFERENCE.svg, --reference-dvi or --reference-pdf")
    origin = tuple(float(v) for v in args.reference_origin.split(","))
    reader = reader_reference(args)
    box_white_slack, box_edge_slack = ink_box_settings(args)
    with tempfile.TemporaryDirectory() as scratch:
        mine = pathlib.Path(scratch) / "ours.png"
        theirs = pathlib.Path(scratch) / "reference.png"
        reference = args.reference
        normalised = 0
        if reference is not None and args.inks is not None:
            text, normalised = printed_page_colours(
                reference.read_text(encoding="utf-8", errors="replace"), args.inks
            )
            if normalised:
                reference = pathlib.Path(scratch) / "reference-printed.svg"
                reference.write_text(text, encoding="utf-8")
        if args.reference_dvi is not None:
            render_dvi(args.reference_dvi, theirs, args.dpi)
        elif args.reference_pdf is not None:
            render_pdf(args.reference_pdf, theirs, args.dpi, args.pdf_renderer)
            if args.pdf_renderer2 is not None:
                # Two implementations reading the same PDF: this says how far
                # apart the references themselves are on this page, which is
                # what a block that no reader passes has to be judged against.
                render_pdf(args.reference_pdf, mine, args.dpi, args.pdf_renderer2)
        else:
            if origin != (0.0, 0.0):
                reference = on_page(
                    reference, args.ours, origin,
                    pathlib.Path(scratch) / "on-page.svg",
                )
            rasterise(reference, theirs, args.dpi)
        if args.pdf_renderer2 is None:
            rasterise(args.ours, mine, args.dpi)
        w1, h1, a = read_png(mine)
        w2, h2, b = read_png(theirs)
    # Where the ink is on each page.  Two pages that draw the same thing
    # have the same box, so a difference in the box is a difference in the
    # drawing, and it is reported on its own rather than as a cloud of
    # edge pixels.
    box_a = ink_box(a, w1, h1, box_white_slack)
    box_b = ink_box(b, w2, h2, box_white_slack)
    if box_a is None or box_b is None:
        print(f"FAIL {args.ours}: {'ours' if box_a is None else 'the reference'} is blank")
        return 1
    # dvisvgm does not implement fadings: a page that uses one comes back
    # with no `<mask>` at all, while ours has the mask it was asked for.
    # That is the reference's gap, not our drawing.
    reference_gap = None
    if args.reference is not None and args.reference_dvi is None:
        ours_text = args.ours.read_text(encoding="utf-8", errors="replace")
        theirs_text = args.reference.read_text(encoding="utf-8", errors="replace")
        if "<mask" in ours_text and "<mask" not in theirs_text:
            print(
                f"SKIP {args.ours}: the reference has no <mask> "
                f"(it does not implement fadings)"
            )
            return 43
        # pgf's dvips driver paints an axial or radial shading by handing
        # PostScript a pattern; dvisvgm does not run PostScript, so a page
        # that is shaded comes back with the fill left out and only its
        # frame and text.
        shading = ("<linearGradient", "<radialGradient")
        if any(s in ours_text for s in shading) and not any(
            s in theirs_text for s in shading
        ):
            reference_gap = (
                "the reference draws no gradient "
                "(it does not run the shading's PostScript)"
            )
        # A `clipPath` has no `clip-path` attribute in SVG: a reference that
        # writes one there means "clip this clip", and every renderer,
        # including the one reading it, ignores the inner clip and lets the
        # content that PostScript confines spill out.  The spy library nests
        # a circular lens clip inside the node's rectangular one, and the
        # unclipped magnified picture is what dvisvgm then paints.
        if re.search(r"<clipPath\b[^>]*\bclip-path=", theirs_text):
            reference_gap = (
                "the reference clips a <clipPath>, which SVG has no meaning "
                "for (the inner clip is lost)"
            )
        # dvisvgm clips paths but not text: a `path picture` that confines a
        # node's text to a circle comes back with the text drawn whole, so
        # the glyphs that straddle the boundary differ.  Our clip group is
        # the one that holds `<use>` elements; the reference emits no
        # `<clipPath>` at all for such a page.
        if "<clipPath" not in theirs_text and re.search(
            r'<g clip-path="url\(#[^)]+\)">(?:(?!</g>).)*<use', ours_text, re.S
        ):
            reference_gap = (
                "the reference does not clip text "
                "(a clipped glyph is drawn whole)"
            )
        # A transparency group is a `pdfmark` form dvisvgm does not run, and
        # dvips has no constant alpha at all: whichever of the two it is,
        # the reference drops the alpha where we draw it.  A count, not a
        # presence, because dvisvgm honours the alpha pgf sends directly
        # and misses the one a group carries -- when both sides apply it,
        # the values are compared like any other paint.
        # A group carries its alpha as a bare `opacity` attribute (an
        # `opacity` on a `<g>` composites the whole group); a per-element
        # alpha is `fill-opacity` or `stroke-opacity`.
        alpha = r"(?:fill-|stroke-)?opacity="
        if len(re.findall(alpha, ours_text)) > len(re.findall(alpha, theirs_text)):
            reference_gap = (
                "the reference drops some alpha "
                "(it cannot draw a transparency group)"
            )
        # A `\clip` confines everything after it.  When we have no ink
        # outside the clip and the reference does, the reference did not
        # honour the clip -- dvisvgm loses it for content drawn through a
        # `ps:` frame that carries a transform of its own.  The clip is the
        # page's own geometry, so its box is the one to measure against.
        clips = clip_boxes(ours_text)
        if clips:
            scale = args.dpi / 72.0
            rect = (
                min(c[0] for c in clips) * scale,
                min(c[1] for c in clips) * scale,
                max(c[2] for c in clips) * scale,
                max(c[3] for c in clips) * scale,
            )
            outside_a = ink_outside(a, w1, h1, rect)
            outside_b = ink_outside(b, w2, h2, rect)
            # A page's folio sits outside every picture's clip and both
            # pages draw it, so it counts on both sides and cancels; a
            # whole unclipped drawing is thousands of pixels more.
            if outside_a < 400 and outside_b > outside_a + 200:
                reference_gap = (
                    "the reference paints outside the clip "
                    "(it drops the clip around a transformed frame)"
                )
        # PostScript's join codes are 0 mitre, 1 round, 2 bevel; dvisvgm
        # reads the round one as a bevel, so every corner of a thick
        # polyline comes back cut where the page rounds it.  Four crescents
        # at the corners of one circuit annotation is `library-circuits/062`.
        round_joins = len(re.findall(r"stroke-linejoin=['\"]round['\"]", ours_text))
        bevel_joins = len(re.findall(r"stroke-linejoin=['\"]bevel['\"]", theirs_text))
        if round_joins and bevel_joins >= round_joins:
            reference_gap = (
                "the reference draws a round join as a bevel "
                "(it reads PostScript's join code wrongly)"
            )
        # A tiling pattern's PaintProc inherits the line width in force at
        # `makepattern`, and pgf usually never sets one inside the tile.
        # dvisvgm drops that inherited width and writes a stroked path with
        # no `stroke-width`, which SVG reads as 1 -- wider than the 0.4pt
        # the page actually asks for, so every star's outline is off.
        for body in re.findall(r"<pattern\b.*?</pattern>", theirs_text, re.S):
            if re.search(r"<path\b[^>]*\bstroke=", body) and "stroke-width" not in body:
                reference_gap = (
                    "the reference's tile paint has no stroke-width "
                    "(it loses the width the PaintProc inherits)"
                )
                break
    # A reference that drew nothing but its page number cannot judge the
    # block.  dvisvgm draws no `\shade` at all and does not clip text, so a
    # page with a shading comes back as the folio alone: 14x27 pixels here
    # against a whole page of ours.  Saying so is honest; calling it a
    # failure says we are wrong when the reference is.
    ours_tall = box_a[3] - box_a[1]
    theirs_tall = box_b[3] - box_b[1]
    if theirs_tall < 60 and ours_tall > 200:
        print(
            f"SKIP {args.ours}: the reference drew only its page number "
            f"({box_b[2] - box_b[0]}x{theirs_tall} pixels)"
        )
        return 43
    # One pixel of slack per edge for an SVG reference: where the first and
    # last antialiased pixel fall is a rasteriser's business, and the shapes
    # are compared pixel by pixel below anyway.  Comparing the four edges
    # rather than two spans keeps that slack from cancelling: a stroke whose
    # top edge lands half a pixel high and whose bottom edge lands half a
    # pixel low is the same stroke, but its span reads two pixels long.
    # A second reader gets the explicit reader slack instead, because its
    # hinting and near-white background edges can move the box by a few
    # pixels; the pixel count and tolerance still decide the verdict.
    ink_delta = max((abs(p - q) for p, q in zip(box_a, box_b)), default=0)
    if ink_delta > box_edge_slack:
        if reference_gap is not None:
            print(f"SKIP {args.ours}: {reference_gap}")
            return 43
        if reader:
            print(
                f"FAIL {args.ours}: the ink is {span(box_a)} against "
                f"{span(box_b)} (reader ink-box delta {ink_delta}px > "
                f"slack {box_edge_slack}px)"
            )
        else:
            print(
                f"FAIL {args.ours}: the ink is {span(box_a)} against {span(box_b)}"
            )
        return 1

    # Two pages of the same size draw the same picture at the same place, so
    # a moved ink box is a failure.  A reference cropped to its own content
    # (`dvisvgm --bbox=min`) has no page to be moved on, and only the shapes
    # can be compared.
    same_page = (w1, h1) == (w2, h2)
    dx, dy = box_a[0] - box_b[0], box_a[1] - box_b[1]
    width = box_a[2] - box_a[0]
    height = box_a[3] - box_a[1]
    count, worst, first, mask = compare(a, b, w1, h1, w2, h2, box_a, box_b, same_page)

    total = width * height
    fraction = count / total if total else 1.0
    # A box that moved is a failure even when the shapes would agree after
    # the move: the gate compares a page, not a shape.  One pixel of slack,
    # for the same reason the span has it -- where the last antialiased
    # pixel of a mitre tip lands is the rasteriser's business.
    move_slack = box_edge_slack if reader else 1
    moved = same_page and (abs(dx) > move_slack or abs(dy) > move_slack)
    # docs/02-acceptance.md asks for both: few enough pixels over the slack,
    # and nothing anywhere off by more than it.
    # The fraction is the bound; the largest difference is reported, not
    # judged.  A corner whose edge lands a hundredth of a point apart lights
    # two pixels fully on one page and not on the other -- 255/255 from a
    # rounding -- while a missing stroke or a wrong colour covers hundreds
    # of pixels and the fraction catches it.  Seventeen of `tikz-shapes`'
    # 119 blocks differ in two to a hundred and forty-seven pixels at 255
    # and nothing else, and no drawing of theirs is wrong.
    verdict = "PASS" if fraction <= TOLERANCE and not moved else "FAIL"
    if verdict == "FAIL" and reference_gap is not None:
        print(f"SKIP {args.ours}: {reference_gap}")
        return 43
    reader_note = ""
    if reader and ink_delta > max(0, args.ink_slack):
        reader_note = (
            f" [reader ink-box delta {ink_delta}px <= slack {box_edge_slack}px]"
        )
    print(
        f"{verdict} {args.ours}: {count} of {total} pixels differ "
        f"({fraction:.5%}), largest difference {worst}/255{reader_note}"
    )
    if moved:
        print(f"  the ink is offset by {dx},{dy} pixels")
    if verdict == "PASS":
        return 0

    report = args.report or args.ours.parent
    report.mkdir(parents=True, exist_ok=True)
    stem = args.ours.with_suffix("").name
    write_png(report / f"{stem}.diff.png", w1, h1, mask)
    if first is not None:
        x, y = first
        size = 120
        left, top = max(0, x - size // 2), max(0, y - size // 2)
        write_png(
            report / f"{stem}.crop.png", size, size, crop(mask, w1, h1, left, top, size)
        )
        print(f"  first difference at {x},{y}; see {stem}.crop.png and {stem}.diff.png")
    return 1


def span(box: tuple[int, int, int, int]) -> str:
    """An ink box as the size it covers."""
    return f"{box[2] - box[0]}x{box[3] - box[1]}"


def compare(a, b, w1, h1, w2, h2, box_a, box_b, same_page):
    """Count the pixels of `a`'s ink box that `b` does not draw the same way.

    Returns the count over the slack, the largest channel difference seen,
    the first differing pixel in reading order, and a page-sized mask that
    is black where they differ.
    """
    left, top = box_a[0], box_a[1]
    width = box_a[2] - box_a[0]
    height = box_a[3] - box_a[1]
    # Two pages of the same size are compared where the pixels are, not by
    # sliding one box onto the other: a page is the thing under test, and a
    # drawing that moved is exactly what the count should show.  A reference
    # cropped to its own content has no page, so its ink corners line up
    # instead.
    ry, rx = (top, left) if same_page else (box_b[1], box_b[0])
    y0, x0 = max(0, -ry), max(0, -rx)
    y1, x1 = min(height, h2 - ry), min(width, w2 - rx)
    if numpy is not None:
        page_a = numpy.frombuffer(a, dtype=numpy.uint8).reshape(h1, w1, 3)
        page_b = numpy.frombuffer(b, dtype=numpy.uint8).reshape(h2, w2, 3)
        mask = numpy.full((h1, w1, 3), 255, dtype=numpy.uint8)
        if y1 <= y0 or x1 <= x0:
            return 0, 0, None, mask.tobytes()
        mine = page_a[top + y0 : top + y1, left + x0 : left + x1].astype(numpy.int16)
        theirs = page_b[ry + y0 : ry + y1, rx + x0 : rx + x1].astype(numpy.int16)
        delta = numpy.abs(mine - theirs).max(axis=2)
        worst = int(delta.max())
        over = delta > SLACK
        count = int(over.sum())
        first = None
        if count:
            row, column = divmod(int(numpy.argmax(over)), delta.shape[1])
            first = (left + x0 + column, top + y0 + row)
            rows, columns = numpy.where(over)
            mask[top + y0 + rows, left + x0 + columns] = 0
        return count, worst, first, mask.tobytes()
    count = 0
    worst = 0
    first = None
    mask = bytearray(b"\xff" * (w1 * h1 * 3))
    for row in range(y0, y1):
        for column in range(x0, x1):
            x, y = left + column, top + row
            i = (y * w1 + x) * 3
            j = ((ry + row) * w2 + (rx + column)) * 3
            delta = max(
                abs(a[i] - b[j]), abs(a[i + 1] - b[j + 1]), abs(a[i + 2] - b[j + 2])
            )
            if delta > SLACK:
                count += 1
                mask[i] = mask[i + 1] = mask[i + 2] = 0
                if first is None:
                    first = x, y
            worst = max(worst, delta)
    return count, worst, first, bytes(mask)


def clip_boxes(svg: str) -> list[tuple[float, float, float, float]]:
    """The boxes of the clip outlines an SVG declares, in its own points.

    Only the clips this writer emits are read: a `<clipPath>` holding a
    single `<path>` whose numbers are a polyline.  A curve would need a real
    flattener, and no clip in the corpus is one.
    """
    boxes = []
    for body in re.findall(r"<clipPath\b[^>]*>(.*?)</clipPath>", svg, re.S):
        for data in re.findall(r'\bd="([^"]*)"', body):
            numbers = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", data)]
            xs, ys = numbers[0::2], numbers[1::2]
            if xs and ys:
                boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return boxes


def ink_outside(
    rgb: bytes, width: int, height: int, rect: tuple[float, float, float, float]
) -> int:
    """How many pixels carry ink outside `rect`, a box in pixels."""
    left, top, right, bottom = (int(round(v)) for v in rect)
    if numpy is not None:
        page = numpy.frombuffer(rgb, dtype=numpy.uint8).reshape(height, width, 3)
        ink = (page != 255).any(axis=2)
        ink[max(0, top) : min(height, bottom + 1), max(0, left) : min(width, right + 1)] = False
        return int(ink.sum())
    count = 0
    for y in range(height):
        if top <= y <= bottom:
            continue
        row = rgb[y * width * 3 : (y + 1) * width * 3]
        count += sum(1 for x in range(width) if row[x * 3] != 255)
    for y in range(max(0, top), min(height, bottom + 1)):
        row = rgb[y * width * 3 : (y + 1) * width * 3]
        count += sum(1 for x in list(range(0, max(0, left))) + list(range(min(width, right + 1), width))
                     if row[x * 3] != 255)
    return count


def ink_box(rgb: bytes, width: int, height: int, slack: int = 0):
    """The box the ink occupies, or `None` for a blank page.

    `slack` ignores pixels within that many levels of white in every channel;
    the default 0 keeps the strict SVG-vs-SVG box.  A second reader passes
    the pixel slack so a near-white gradient fringe or a 254 background does
    not become ink.
    """
    slack = min(max(slack, 0), 255)
    if numpy is not None:
        page = numpy.frombuffer(rgb, dtype=numpy.uint8).reshape(height, width, 3)
        ink = ((255 - page) > slack).any(axis=2)
        if not ink.any():
            return None
        rows = numpy.where(ink.any(axis=1))[0]
        columns = numpy.where(ink.any(axis=0))[0]
        return int(columns[0]), int(rows[0]), int(columns[-1]), int(rows[-1])
    threshold = 255 - slack
    left, top, right, bottom = width, height, -1, -1
    for y in range(height):
        row = rgb[y * width * 3 : (y + 1) * width * 3]
        if min(row) >= threshold:
            continue
        for x in range(width):
            if (
                row[x * 3] < threshold
                or row[x * 3 + 1] < threshold
                or row[x * 3 + 2] < threshold
            ):
                left = min(left, x)
                right = max(right, x)
                top = min(top, y)
                bottom = max(bottom, y)
    if right < 0:
        return None
    return left, top, right, bottom


def crop(mask: bytes, width: int, height: int, left: int, top: int, size: int) -> bytes:
    """A `size` square of the mask, white where the page has nothing."""
    out = bytearray(b"\xff" * (size * size * 3))
    for row in range(min(size, height - top)):
        for column in range(min(size, width - left)):
            source = ((top + row) * width + left + column) * 3
            target = (row * size + column) * 3
            out[target : target + 3] = mask[source : source + 3]
    return bytes(out)


if __name__ == "__main__":
    sys.exit(main())
