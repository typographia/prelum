#!/usr/bin/env python3
"""The TeX82 trip gate: the port's complaints against `trip.log`.

`refs/engines/texlive-source/texk/web2c/triptrap` carries Knuth's trip test
(`trip.tex`) and its reference transcript (`trip.log`).  The current sparse
reference checkout does not contain that directory, so the gate prints a
visible `SKIP` with the missing path; `--strict` in `tools/gates.py` turns
that into a failure.

With the fixture present the default gate runs the existing
`tools/trip-compare.py` frontier check: the engine's complaint list must
reproduce at least the ledger's `frontier` count of `trip.log`'s complaints
in order.  The frontier may only rise; `tools/trip.baseline` records the
floor.

`--dvi` adds J2's DVI comparison: the two-pass trip format is built with the
Prelum CLI and with `pdftex`, each second pass writes `trip.dvi`, and the
`dvitype` command streams are compared after dropping byte offsets and font
numbers (the same normalization the plain/article gates use).  Both engines
intentionally stop with errors on `trip.tex`; a written DVI is the result.

Usage: tools/trip.py [--expect N] [--baseline FILE] [--dvi] [--cli PATH]
                     [--work DIR] [--timeout SECONDS]
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

TRIP = texref.REFS / "engines/texlive-source/texk/web2c/triptrap"
TRIP_FONTS = texref.REFS / "engines/tectonic/tests/trip"
BASELINE = texref.ROOT / "tools" / "trip.baseline"
DEFAULT_FLOOR = 72


def read_floor(path: pathlib.Path, default: int) -> int:
    """The `frontier N` entry of a trip floor ledger."""
    if not path.exists():
        return default
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 2 and parts[0] == "frontier" and parts[1].isdigit():
            return int(parts[1])
    return default


def dvitype_commands(text: str) -> list[str]:
    """Normalized `dvitype` command lines from its stdout.

    Byte offsets, font numbers and the postamble offset depend on preamble
    length and allocation order; the gates drop them (see
    `tools/pgf-compare.py` and `crates/prelum-cli/tests/plain.rs`).
    """
    lines: list[str] = []
    for raw in text.splitlines():
        match = re.match(r"^\d+: (.*)$", raw)
        if not match:
            continue
        line = match.group(1)
        line = re.sub(r"^fntdef\d+ \d+: ", "fntdef: ", line)
        line = re.sub(r"^fntnum\d+ ", "fntnum ", line)
        line = re.sub(r"^Font \d+:", "Font:", line)
        line = re.sub(r"Postamble starts at byte \d+", "Postamble", line)
        if line.startswith("'"):
            continue
        lines.append(line)
    return lines


def first_command_difference(ours: list[str], reference: list[str]) -> tuple[int, str, str] | None:
    """(index, ours, reference) for the first differing command, or None."""
    for index in range(max(len(ours), len(reference))):
        left = ours[index] if index < len(ours) else "<end>"
        right = reference[index] if index < len(reference) else "<end>"
        if left != right:
            return index, left, right
    return None


def dvi_magnification(data: bytes) -> int | None:
    """The preamble's magnification field, or None for a malformed DVI."""
    if len(data) < 15 or data[0] != 247:
        return None
    return int.from_bytes(data[10:14], "big", signed=True)


def prepare_side(directory: pathlib.Path, trip_tex: pathlib.Path, trip_tfm: pathlib.Path) -> None:
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    shutil.copy2(trip_tex, directory / "trip.tex")
    shutil.copy2(trip_tfm, directory / "trip.tfm")


def run_trip_dvi(args) -> int:
    trip_tex = TRIP / "trip.tex"
    trip_log = TRIP / "trip.log"
    for path in (trip_tex, trip_log):
        if not path.is_file():
            return texref.skip(f"no triptrap fixture at {TRIP} (missing {path.name})")
    trip_tfm = TRIP_FONTS / "trip.tfm"
    if not trip_tfm.is_file():
        return texref.skip(f"no trip font at {trip_tfm}")

    pdftex = texref.resolve_reference(None, "pdftex")
    if pdftex is None:
        return texref.skip("pdftex not found on PATH")
    dvitype = texref.resolve_reference(None, "dvitype")
    if dvitype is None:
        return texref.skip("dvitype not found on PATH")
    binary = texref.prelum_cli(args.cli).resolve()
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")

    work = pathlib.Path(args.work).resolve()
    ours_dir = work / "ours"
    ref_dir = work / "reference"
    prepare_side(ours_dir, trip_tex, trip_tfm)
    prepare_side(ref_dir, trip_tex, trip_tfm)

    first = texref.run(
        binary,
        [
            "-ini",
            "trip.tex",
            "--output-directory",
            str(ours_dir),
            "--jobname",
            "trip",
            "--font-dir",
            str(ours_dir),
        ],
        cwd=ours_dir,
        timeout=args.timeout,
    )
    if not (ours_dir / "trip.fmt").exists():
        return texref.fail(f"trip format build wrote no trip.fmt (exit {first.returncode})")
    second = texref.run(
        binary,
        [
            "trip.tex",
            "--format",
            str(ours_dir / "trip.fmt"),
            "--output-directory",
            str(ours_dir),
            "--jobname",
            "trip",
            "--font-dir",
            str(ours_dir),
            "-T",
            "dvi",
        ],
        cwd=ours_dir,
        timeout=args.timeout,
    )
    if not (ours_dir / "trip.dvi").exists():
        return texref.fail(f"trip second pass wrote no trip.dvi (exit {second.returncode})")

    ref_first = texref.run(
        pdftex,
        ["-ini", "-interaction=batchmode", "-jobname=trip", "trip.tex"],
        cwd=ref_dir,
        timeout=args.timeout,
    )
    if not (ref_dir / "trip.fmt").exists():
        return texref.fail(f"reference pdftex trip format build failed (exit {ref_first.returncode})")
    ref_second = texref.run(
        pdftex,
        [
            "-interaction=batchmode",
            "-fmt=trip",
            "-output-format=dvi",
            "-jobname=trip",
            "trip.tex",
        ],
        cwd=ref_dir,
        timeout=args.timeout,
    )
    if not (ref_dir / "trip.dvi").exists():
        return texref.fail(f"reference pdftex trip pass wrote no trip.dvi (exit {ref_second.returncode})")

    ours_mag = dvi_magnification((ours_dir / "trip.dvi").read_bytes())
    ref_mag = dvi_magnification((ref_dir / "trip.dvi").read_bytes())
    if ours_mag is None or ref_mag is None:
        return texref.fail("trip-dvi: a written DVI has no readable preamble")
    if ours_mag != ref_mag:
        return texref.fail(
            f"trip-dvi preamble magnification differs: ours {ours_mag}, "
            f"pdftex {ref_mag} (\\mag is not passed to the DVI writer)"
        )

    ours_out = texref.run(dvitype, [str(ours_dir / "trip.dvi")], cwd=ours_dir, timeout=args.timeout)
    ref_out = texref.run(dvitype, [str(ref_dir / "trip.dvi")], cwd=ref_dir, timeout=args.timeout)
    ours_commands = dvitype_commands(ours_out.stdout)
    ref_commands = dvitype_commands(ref_out.stdout)
    if not ours_commands:
        detail = (ours_out.stdout + ours_out.stderr).strip().splitlines()[:1]
        return texref.fail(f"dvitype read no commands from trip.dvi {detail}")
    if not ref_commands:
        detail = (ref_out.stdout + ref_out.stderr).strip().splitlines()[:1]
        return texref.fail(f"dvitype read no commands from reference trip.dvi {detail}")
    difference = first_command_difference(ours_commands, ref_commands)
    if difference is None:
        print(
            f"ok   trip-dvi: {len(ours_commands)} commands match pdftex "
            f"({len(ours_dir.joinpath('trip.dvi').read_bytes())} vs "
            f"{len(ref_dir.joinpath('trip.dvi').read_bytes())} bytes)"
        )
        return 0
    index, left, right = difference
    return texref.fail(
        f"trip-dvi differs at command {index}: {left[:80]!r} != {right[:80]!r} "
        f"(ours {len(ours_commands)} commands, pdftex {len(ref_commands)})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--expect", type=int)
    parser.add_argument("--baseline", default=str(BASELINE))
    parser.add_argument("--dvi", action="store_true", help="compare trip DVI against pdftex")
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(texref.ROOT / "target" / "trip-dvi"))
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    if args.dvi:
        return run_trip_dvi(args)

    for name in ("trip.tex", "trip.log"):
        if not (TRIP / name).is_file():
            return texref.skip(f"no triptrap fixture at {TRIP} (missing {name})")

    floor = args.expect if args.expect is not None else read_floor(pathlib.Path(args.baseline), DEFAULT_FLOOR)
    compare = texref.ROOT / "tools" / "trip-compare.py"
    done = subprocess.run(
        [sys.executable, str(compare), "--expect", str(floor)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (done.stdout + done.stderr).strip()
    match = re.search(r"agree (\d+)", output)
    if done.returncode != 0 or match is None:
        lines = output.splitlines()
        detail = lines[-1] if lines else f"exit {done.returncode}"
        return texref.fail(f"trip frontier is below floor {floor}: {detail}")
    agree = int(match.group(1))
    note = f"; can raise frontier to {agree}" if agree > floor else ""
    print(f"ok   trip: {agree} complaints agree with trip.log (floor {floor}){note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
