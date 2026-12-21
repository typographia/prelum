#!/usr/bin/env python3
"""The TeX82 trip gate: the port's complaints against `trip.log`.

`refs/engines/texlive-source/texk/web2c/triptrap` carries Knuth's trip test
(`trip.tex`) and its reference transcript (`trip.log`).  The current sparse
reference checkout does not contain that directory, so the gate prints a
visible `SKIP` with the missing path; `--strict` in `tools/gates.py` turns
that into a failure.

With the fixture present the gate runs the existing `tools/trip-compare.py`
frontier check: the engine's complaint list must reproduce at least the
ledger's `frontier` count of `trip.log`'s complaints in order.  The frontier
may only rise; `tools/trip.baseline` records the floor.

Usage: tools/trip.py [--expect N] [--baseline FILE]
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

TRIP = texref.REFS / "engines/texlive-source/texk/web2c/triptrap"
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--expect", type=int)
    parser.add_argument("--baseline", default=str(BASELINE))
    args = parser.parse_args()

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
