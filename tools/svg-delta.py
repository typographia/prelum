#!/usr/bin/env python3
"""Compare the geometry of two SVGs that draw the same picture.

    tools/svg-delta.py OURS.svg REFERENCE.svg [--origin X,Y]

The pixel gate says two renderings differ; this says *where*, as numbers.
Both drawings are read as paths, matched in order, and their bounding boxes
compared, which is enough to tell a sub-pixel shift from a shape that is in
the wrong place: a translation moves every box by the same amount, a
rounding difference moves them by less than a hundredth of a big point.

`--origin` is the translation to put the reference on our page, the same
one `svg-pixels.py` takes.
"""

import argparse
import pathlib
import re
import sys

NUMBER = re.compile(r"[-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?")
COMMAND = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")


def points(text: str, origin: tuple[float, float]) -> list[tuple[float, float]]:
    """Every point of every path, in page coordinates.

    Only the commands a drawing of TeX's output uses are read -- moves,
    lines and cubics, absolute and relative -- and a path's box is the box
    of the points it names, control points included, which is what both
    renderers would agree on if they agreed on the path.
    """
    # A glyph outline in `<defs>` is in font units and is placed by a
    # `<use>`; only the paths that draw are compared.
    text = re.sub(r"<defs>.*?</defs>", "", text, flags=re.S)
    out = []
    ox, oy = origin
    for path in re.findall(r"<path [^>]*d=[\"']([^\"']*)[\"']", text):
        x = y = 0.0
        control = None
        boxes = []
        tokens = re.finditer(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)", path)
        args: list[float] = []
        command = "M"
        for token in tokens:
            if token.group(1):
                command = token.group(1)
                args = []
                if command in "Zz":
                    continue
                continue
            args.append(float(token.group(2)))
            absolute = command.isupper()
            kind = command.upper()
            if kind == "M" and len(args) == 2:
                x, y = (args[0], args[1]) if absolute else (x + args[0], y + args[1])
                boxes.append((x + ox, y + oy))
                args = []
                command = "L" if absolute else "l"
            elif kind == "L" and len(args) == 2:
                x, y = (args[0], args[1]) if absolute else (x + args[0], y + args[1])
                boxes.append((x + ox, y + oy))
                args = []
            elif kind == "H" and len(args) == 1:
                x = args[0] if absolute else x + args[0]
                boxes.append((x + ox, y + oy))
                args = []
            elif kind == "V" and len(args) == 1:
                y = args[0] if absolute else y + args[0]
                boxes.append((x + ox, y + oy))
                args = []
            elif kind in "CS" and len(args) >= (6 if kind == "C" else 4):
                # `S` names one control point and takes the other from the
                # reflection of the previous curve's second control, which
                # is what the writer that emitted it meant; the box has to
                # count it or two spellings of the same curve compare
                # unequal.
                if kind == "C":
                    first = (args[0], args[1]) if absolute else (x + args[0], y + args[1])
                elif control is None:
                    first = (x, y)
                else:
                    first = (2 * x - control[0], 2 * y - control[1])
                rest = args if kind == "C" else args
                base = 0 if kind == "C" else 0
                c2 = (
                    (rest[base + 2], rest[base + 3])
                    if absolute
                    else (x + rest[base + 2], y + rest[base + 3])
                ) if kind == "C" else None
                if kind == "C":
                    end = (rest[4], rest[5]) if absolute else (x + rest[4], y + rest[5])
                    second = c2
                else:
                    end = (rest[2], rest[3]) if absolute else (x + rest[2], y + rest[3])
                    second = (
                        (rest[0], rest[1]) if absolute else (x + rest[0], y + rest[1])
                    )
                for px, py in (first, second, end):
                    boxes.append((px + ox, py + oy))
                control = second
                x, y = end
                args = []
            elif kind == "Q" and len(args) == 4:
                for i in (0, 2):
                    px, py = (args[i], args[i + 1]) if absolute else (x + args[i], y + args[i + 1])
                    boxes.append((px + ox, py + oy))
                x, y = boxes[-1]
                args = []
        if boxes:
            out.append(boxes)
    return out


def box(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ours", type=pathlib.Path)
    ap.add_argument("reference", type=pathlib.Path)
    ap.add_argument("--origin", default="0,0")
    args = ap.parse_args()
    origin = tuple(float(v) for v in args.origin.split(","))

    mine = points(args.ours.read_text(encoding="utf-8", errors="replace"), (0.0, 0.0))
    theirs = points(args.reference.read_text(encoding="utf-8", errors="replace"), origin)
    if len(mine) != len(theirs):
        print(f"FAIL {args.ours.name}: {len(mine)} paths against {len(theirs)}")
        return 1

    worst_box = 0.0
    worst_point = 0.0
    worst_at = 0
    unpaired = 0
    for n, (a, b) in enumerate(zip(mine, theirs)):
        delta = max(abs(x - y) for x, y in zip(box(a), box(b)))
        if delta > worst_box:
            worst_box, worst_at = delta, n
        if len(a) == len(b):
            for (ax, ay), (bx, by) in zip(a, b):
                worst_point = max(worst_point, abs(ax - bx), abs(ay - by))
        else:
            unpaired += 1
    print(
        f"{args.ours.name}: {len(mine)} paths, worst box {worst_box:.6f} bp "
        f"(path {worst_at}), worst point {worst_point:.6f} bp, "
        f"{worst_point * 300 / 72:.4f} px at 300 dpi"
        + (f", {unpaired} paths spelled differently" if unpaired else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
