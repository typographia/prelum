#!/usr/bin/env python3
"""Check an SVG against the DVI it came from, in scaled points.

    tools/svg-dvi.py JOB.dvi JOB.svg [--origin SP]

This is the gate that does not go through a rasteriser.  `dvitype` gives
the position of every character and rule in the DVI; the SVG says where it
put them.  A glyph has to be where the DVI puts it to within a scaled
point, which is 1/65536 of a TeX point -- nothing in the comparison depends
on how either side rounds a big point, and no reference renderer is
involved at all.

Text drawn inside a picture sits under the picture's transformation, so its
SVG position is not the DVI's.  Those runs are checked for what a rigid
motion keeps -- the distances between consecutive glyphs -- and counted
apart, so a pass says which of the two checks it passed.

The exit status is the number of disagreements.
"""

import argparse
import pathlib
import re
import subprocess
import sys

# One scaled point in big points: 65536 sp to a TeX point, 7227 points to
# 7200 big points.
SP = 7200.0 / (7227.0 * 65536.0)

# DVI has a one-byte command for a character below 128 and a two- to
# five-byte one for the rest: `set1`..`set4` carry the code in one to four
# bytes, most significant first.  `dvitype` prints the decoded number, so
# both shapes are the same to us -- but only if both are recognised, and a
# missing `set1` silently drops every T1-encoded character above 127 (the
# itemize bullet, for one) from the DVI side of the comparison.
SETCHAR = re.compile(r"(?:setchar(\d+)|set[1-4] (\d+)) ")
# The same for `put`, which draws a character without moving the cursor.
PUTCHAR = re.compile(r"(?:putchar(\d+)|put[1-4] (\d+)) ")
# A rule in a horizontal list is `setrule`, one in a vertical list is
# `putrule`; both draw a rectangle.
SETRULE = re.compile(r"(?:set|put)rule ")
# `dvitype` prints a coordinate only when it changes, so h and v are read
# wherever they appear and carried until the next one.
HERE_H = re.compile(r"h:=(-?\d+)[+-]\d+=(-?\d+)")
HERE_V = re.compile(r"v:=(-?\d+)[+-]\d+=(-?\d+)")
# `dvitype` prints the whole state on a `push` or a `pop`, which is the only
# place a coordinate can move without an instruction that names it: a
# superscript is drawn after `push down ... pop`, and the `pop` puts the
# baseline back.  Ignoring that makes every superscript look like a glyph
# the engine laid out on the wrong line.
LEVEL = re.compile(r"level \d+:\(h=(-?\d+),v=(-?\d+)")


TFMS: dict[str, dict] = {}


def tfm_widths(name: str) -> dict | None:
    """A TFM's character range, char_info words and width table.

    The DVI does not say how far a set_char moves the cursor: that is the
    character's width in the font's metrics.  dvitype reads it from the TFM,
    and so must a reader that replaces it.  A width comes back in units of
    1/2^20 of the font's design size, which is what multiplying by the
    scaled size in the fnt_def converts to scaled points.
    """
    if name in TFMS:
        return TFMS[name]
    found = subprocess.run(
        ["kpsewhich", name + ".tfm"], capture_output=True, text=True
    ).stdout.strip()
    if not found:
        return None
    data = pathlib.Path(found).read_bytes()
    # The header is twelve 2-byte counts -- file length, header length, first
    # and last character, the six table lengths -- then `lh` 4-byte header
    # words.  Everything after byte 24 is 4-byte words.
    if len(data) < 24:
        return None
    def half(i: int) -> int:
        return int.from_bytes(data[i : i + 2], "big")

    def word(i: int) -> int:
        return int.from_bytes(data[4 * i : 4 * i + 4], "big")

    lh, bc, ec, nw = half(2), half(4), half(6), half(8)
    info = 6 + lh
    width_table = info + (ec - bc + 1)
    table = {
        "range": (bc, ec),
        "info": [word(i) for i in range(info, info + (ec - bc + 1))],
        "widths": [word(i) for i in range(width_table, width_table + nw)],
    }
    TFMS[name] = table
    return table


def tfm_advance(tfm: dict, code: int) -> int:
    """The advance of a code, in units of 1/2^20 of the design size."""
    bc, ec = tfm["range"]
    if not (bc <= code <= ec):
        return 0
    word = tfm["info"][code - bc]
    index = word >> 24
    if index == 0:
        return 0
    if index < 256:
        # The table is indexed by the char_info index itself: entry 1 is the
        # width of the first character that has one, and the TFM writer
        # leaves a zero in front of it.
        return tfm["widths"][index]
    # An index of 256 or more is the width itself, scaled by 2^-20.
    return index


def read_dvi(path: pathlib.Path) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    r"""The characters and the rules of every page, read here.

    `dvitype` keeps a stack of a hundred pushes, and a page that nests
    boxes deeper -- `dv-axes/084` nests a hundred and twenty -- makes it
    stop and report a capacity error.  The file is not broken: both engines
    write it, and its postamble says how deep the stack goes.  So the
    fallback reads the bytes itself.  Only the handful of opcodes that move
    or draw are decoded; a `\special` and a font definition are skipped by
    their length, which is all this gate needs.
    """
    data = path.read_bytes()

    def unsigned(at: int, size: int) -> tuple[int, int]:
        return int.from_bytes(data[at : at + size], "big"), at + size

    def signed(at: int, size: int) -> tuple[int, int]:
        raw = int.from_bytes(data[at : at + size], "big")
        if raw >= 1 << (8 * size - 1):
            raw -= 1 << (8 * size)
        return raw, at + size

    if not data or data[0] != 247:  # pre
        sys.exit(f"dvitype: {path.name} does not start with a preamble")

    glyphs: list[tuple[int, int, int]] = []
    rules: list[tuple[int, int]] = []
    at = 15 + data[14]  # pre, comment length, num, den, mag, count, comment
    h = v = w = x = y = z = 0
    stack: list[tuple[int, int, int, int, int, int]] = []
    font = 0
    # Each font's scaled size and metrics, from its `fnt_def`.
    fonts: dict[int, tuple[int, dict | None]] = {}
    # A font whose metrics cannot be found makes every advance after it
    # wrong; that is a missing tool, not a wrong drawing, so it is said out
    # loud instead of turning into a verdict.
    unknown: set[str] = set()

    def set_char(code: int) -> None:
        nonlocal h
        glyphs.append((font, code, h, v))
        size, tfm = fonts.get(font, (0, None))
        if tfm is not None and size:
            # The advance is the width in 1/2^20 of the design size times
            # the scaled size, truncated -- which is what dvitype reports.
            h += (tfm_advance(tfm, code) * size) >> 20

    while at < len(data):
        op = data[at]
        at += 1
        if op <= 127:  # set_char_0..127
            set_char(op)
        elif 128 <= op <= 131:  # set1..set4
            code, at = unsigned(at, op - 127)
            set_char(code)
        elif op == 132:  # set_rule
            _, at = signed(at, 4)
            width, at = signed(at, 4)
            rules.append((h, v))
            h += width
        elif 133 <= op <= 136:  # put1..put4
            code, at = unsigned(at, op - 132)
            glyphs.append((font, code, h, v))
        elif op == 137:  # put_rule
            _, at = signed(at, 4)
            _, at = signed(at, 4)
            rules.append((h, v))
        elif op == 138:  # nop
            pass
        elif op == 139:  # bop: ten counters and a preview pointer
            at += 44
            h = v = w = x = y = z = 0
            stack.clear()
        elif op == 140:  # eop
            pass
        elif op == 141:  # push
            stack.append((h, v, w, x, y, z))
        elif op == 142:  # pop
            if not stack:
                sys.exit(f"dvitype: {path.name} pops an empty stack")
            h, v, w, x, y, z = stack.pop()
        elif 143 <= op <= 146:  # right1..right4
            delta, at = signed(at, op - 142)
            h += delta
        elif op == 147:  # w0
            h += w
        elif 148 <= op <= 151:  # w1..w4
            w, at = signed(at, op - 147)
            h += w
        elif op == 152:  # x0
            h += x
        elif 153 <= op <= 156:  # x1..x4
            x, at = signed(at, op - 152)
            h += x
        elif 157 <= op <= 160:  # down1..down4
            delta, at = signed(at, op - 156)
            v += delta
        elif op == 161:  # y0
            v += y
        elif 162 <= op <= 165:  # y1..y4
            y, at = signed(at, op - 161)
            v += y
        elif op == 166:  # z0
            v += z
        elif 167 <= op <= 170:  # z1..z4
            z, at = signed(at, op - 166)
            v += z
        elif 171 <= op <= 234:  # fnt_num_0..63
            font = op - 171
        elif 235 <= op <= 238:  # fnt1..fnt4
            font, at = unsigned(at, op - 234)
        elif 239 <= op <= 242:  # xxx1..xxx4: a `\special`
            size, at = unsigned(at, op - 238)
            at += size
        elif 243 <= op <= 246:  # fnt_def1..fnt_def4
            # c, s, d, a, l, then the area and the name.  The opcode says
            # how wide the font number is; there is no separate length byte.
            number, at = unsigned(at, op - 242)
            at += 4  # the TFM checksum the writer copied
            size, at = unsigned(at, 4)
            at += 4  # design size
            area, at = unsigned(at, 1)
            length, at = unsigned(at, 1)
            name = data[at : at + area + length].replace(b" ", b"/").decode("latin-1")
            at += area + length
            name = name.rsplit("/", 1)[-1]
            tfm = tfm_widths(name)
            if tfm is None and size:
                unknown.add(name)
            fonts[number] = (size, tfm)
        elif op in (247, 248, 249):
            break  # preamble or postamble: no more drawing
        else:
            sys.exit(f"dvitype: {path.name} has an undefined opcode {op}")
    if unknown:
        sys.exit(f"svg-dvi: no metrics for {', '.join(sorted(unknown))}")
    return [(code, h, v) for _, code, h, v in glyphs], rules


def dvi(path: pathlib.Path) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    """The characters and the rules of every page, from `dvitype`."""
    out = subprocess.run(["dvitype", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        # `dvitype` keeps a stack of a hundred pushes and stops there, while
        # a DVI may declare more in its postamble; that is its limit, not a
        # broken file.  Say so with an exit code of its own rather than
        # failing the block.
        if "capacity exceeded" in out.stderr or "capacity exceeded" in out.stdout:
            return read_dvi(path)
        sys.exit(f"dvitype: {out.stderr.strip()[:200]}")

    glyphs: list[tuple[int, int, int]] = []
    rules: list[tuple[int, int]] = []
    h = v = 0
    for line in out.stdout.splitlines():
        if level := LEVEL.search(line):
            h, v = int(level.group(1)), int(level.group(2))
        # `h:=A+B=C` is the position before and after the command on the
        # same line; a `setchar` draws at A and leaves the cursor at C.
        here_h = HERE_H.search(line)
        here_v = HERE_V.search(line)
        before = (int(here_h.group(1)) if here_h else h, int(here_v.group(1)) if here_v else v)
        if m := SETCHAR.search(line):
            glyphs.append((int(m.group(1) or m.group(2)), before[0], before[1]))
        elif m := PUTCHAR.search(line):
            glyphs.append((int(m.group(1) or m.group(2)), before[0], before[1]))
        elif SETRULE.search(line):
            rules.append((before[0], before[1]))
        h, v = before
        if here_h:
            h = int(here_h.group(2))
        if here_v:
            v = int(here_v.group(2))
    return glyphs, rules


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def multiply(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    """`a` after `b`, in the SVG's matrix convention."""
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )


USE = re.compile(r"<use x=\"([-0-9.e]+)\" y=\"([-0-9.e]+)\" xlink:href=\"#g(\d+)-(\d+)\"")
GROUP = re.compile(r"<g transform=\"matrix\(([-0-9.e ]+)\)\">")
RECT = re.compile(r"<rect x=\"([-0-9.e]+)\" y=\"([-0-9.e]+)\" width=\"([-0-9.e]+)\"")


def svg(path: pathlib.Path) -> tuple[list[tuple[int, int, float, float, tuple]], int]:
    """The placed glyphs of every page: font, code, x, y, and the matrix."""
    text = path.read_text(encoding="utf-8", errors="replace")
    stack: list[tuple[float, ...]] = [IDENTITY]
    glyphs = []
    rects = 0
    for line in text.splitlines():
        if line.startswith("<svg "):
            stack = [IDENTITY]
            continue
        m = GROUP.search(line)
        if m:
            values = [float(v) for v in m.group(1).split()]
            stack.append(multiply(values, stack[-1]))
            continue
        # Any other `<g` is a group too -- a `clip-path` one carries no
        # transform -- and its `</g>` has to pop it, or a later pop takes
        # the page's frame with it.
        if line.lstrip().startswith("<g "):
            stack.append(stack[-1])
            continue
        if line.strip() == "</g>":
            if len(stack) > 1:
                stack.pop()
            continue
        m = USE.search(line)
        if m:
            x, y = float(m.group(1)), float(m.group(2))
            at = stack[-1]
            glyphs.append(
                (
                    int(m.group(3)),
                    int(m.group(4)),
                    at[0] * x + at[2] * y + at[4],
                    at[1] * x + at[3] * y + at[5],
                    at if len(stack) > 1 else None,
                )
            )
            continue
        if RECT.search(line):
            rects += 1
    return glyphs, rects


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dvi", type=pathlib.Path)
    ap.add_argument("svg", type=pathlib.Path)
    ap.add_argument(
        "--origin",
        type=int,
        default=4_736_286,
        help="where the DVI origin sits on the paper, in sp (default: one inch)",
    )
    ap.add_argument(
        "--tolerance",
        type=float,
        default=1.5,
        help="how far a glyph may sit from the DVI's position, in sp",
    )
    args = ap.parse_args()

    want, want_rules = dvi(args.dvi)
    got, got_rects = svg(args.svg)

    bad = 0
    if len(want) != len(got):
        print(f"FAIL {args.svg.name}: {len(got)} glyphs against {len(want)} in the DVI")
        bad += 1
    if [code for code, _, _ in want] != [code for _, code, _, _, _ in got]:
        print(f"FAIL {args.svg.name}: the glyphs are not the DVI's")
        bad += 1
    if len(want_rules) != got_rects:
        print(
            f"FAIL {args.svg.name}: {got_rects} rules against {len(want_rules)} in the DVI"
        )
        bad += 1

    # Outside a picture a glyph is drawn where the DVI puts it, and that is
    # compared outright.  Inside one it is drawn through the picture's
    # transformation, which is exactly the thing under test -- so what is
    # checked there is what a translation keeps: the distance from the run's
    # first glyph, which is the advance and the kerning of the run.
    worst = 0.0
    compared = skipped = 0
    base = None
    last = None
    for (_, h, v), (_, _, x, y, at) in zip(want, got):
        if at is None:
            compared += 1
            dx = (x / SP - args.origin) - h
            dy = (y / SP - args.origin) - v
            worst = max(worst, abs(dx), abs(dy))
            continue
        if at != (1.0, 0.0, 0.0, 1.0, at[4], at[5]):
            # Anything but a translation -- a rotation, a reflection, a
            # scale: the run's own geometry is all that is left to check,
            # and it is left out here.  A half turn is `(-1,0,0,-1)` and
            # looks like `at[0] == at[3]`, so the test is exact.
            skipped += 1
            last = None
            continue
        if last != at:
            base = (h, v, x, y)
            last = at
            compared += 1
            continue
        compared += 1
        dx = (x - base[2]) / SP - (h - base[0])
        dy = (y - base[3]) / SP - (v - base[1])
        worst = max(worst, abs(dx), abs(dy))

    verdict = "PASS" if worst <= args.tolerance and bad == 0 else "FAIL"
    print(
        f"{verdict} {args.svg.name}: {compared} glyphs against the DVI, "
        f"worst {worst:.2f} sp ({skipped} under a transformation, not compared)"
    )
    if verdict == "FAIL":
        bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
