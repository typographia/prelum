#!/usr/bin/env python3
"""Generate the CMYK -> sRGB table that `micro-gs` converts device colour with.

DeviceCMYK is device-dependent: `0 1 0 0 setcmykcolor` is not "255 0 255" but
whatever the press and its profile make of it, and a renderer that shows the
subtractive formula instead puts a bright magenta on the page where the
printer would put process magenta (`#ec008c`).  Both references this project
compares against -- `dvips | gs` and dvisvgm -- convert through the SWOP
profile Ghostscript ships, relative colorimetric with black-point
compensation, and that is what this script samples.

    tools/cmyk-table.py [--profile PATH] [--grid 17] [-o PATH]

The output is a `grid**4` table of RGB triples, ordered c, m, y, k with c
slowest, one byte per component, which `micro-gs` interpolates tetrahedrally.
Seventeen points per axis hold the printed page to within four levels; nine
points per axis are wrong by up to sixteen where the ink hits the edge of the
gamut, which is exactly where a saturated fill sits.

lcms is reached through Pillow (`ImageCms`); the profile is not redistributed
with this repository, only the colours it produces.
"""

import argparse
import itertools
import pathlib
import sys

try:
    from PIL import Image, ImageCms
except ImportError:  # pragma: no cover - a tool, not a test
    sys.exit("this needs Pillow, which supplies the lcms bindings")

import numpy as np

# The conversion the printed page uses: relative colorimetric, black point
# compensated.  Without the compensation Ghostscript's own profile is out by
# twenty levels in the magenta's green.
INTENT = 1  # INTENT_RELATIVE_COLORIMETRIC
FLAGS = ImageCms.Flags.BLACKPOINTCOMPENSATION


def convert(profile, points):
    """The profile's answer for each CMYK point, as (n, 3) bytes."""
    cmyk = Image.new("CMYK", (len(points), 1))
    cmyk.putdata([tuple(int(round(v * 255)) for v in p) for p in points])
    rgb = ImageCms.profileToProfile(
        cmyk,
        profile,
        ImageCms.createProfile("sRGB"),
        outputMode="RGB",
        renderingIntent=INTENT,
        flags=FLAGS,
    )
    return np.asarray(rgb, dtype=np.uint8).reshape(len(points), 3)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--profile",
        type=pathlib.Path,
        default=pathlib.Path("/usr/share/ghostscript/10.06.0/iccprofiles/default_cmyk.icc"),
        help="the CMYK profile to sample (the one Ghostscript ships by default)",
    )
    ap.add_argument("--grid", type=int, default=17, help="points per axis")
    ap.add_argument(
        "-o",
        "--out",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent.parent
        / "crates/micro-gs/data/cmyk-rgb.bin",
    )
    args = ap.parse_args()

    if not args.profile.exists():
        sys.exit(f"no such profile: {args.profile}")

    profile = ImageCms.getOpenProfile(str(args.profile))
    step = np.linspace(0.0, 1.0, args.grid)
    points = np.array(list(itertools.product(step, step, step, step)))
    table = convert(profile, points)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(table.tobytes())
    print(
        f"{args.grid}^4 table, {table.nbytes} bytes -> {args.out}\n"
        f"profile: {args.profile} ({ImageCms.getProfileDescription(profile).strip()})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
