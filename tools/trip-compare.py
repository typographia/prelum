#!/usr/bin/env python3
"""Where the port's complaints stop agreeing with trip.log.

trip.tex is the acceptance oracle for the expansion/box core: every error it
provokes is compared with the reference engine's own log.  This runs the trip
test, takes the complaint list it prints (PRELUM_TRIP_DIAGS), and lines it up
with the reference log's "!" lines and "Missing character:" lines.

    tools/trip-compare.py [--expect N] [--diag FILE]

Exit status is 1 when the agreeing prefix falls below --expect, so a change
that loses ground is caught without a rendering gate.

The reference count is 197 because the character warnings are part of the
sequence: TeX prints them to the log only (\tracingonline is 0), so a run that
reads the terminal sees fewer.
"""

import argparse
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TRIP_LOG = (
    ROOT.parent
    / "refs/engines/texlive-source/texk/web2c/triptrap/trip.log"
)
# The frontier: how many of the reference's complaints the port reproduces in
# order.  Raise it when the port gains ground; do not lower it.
EXPECT = 72


def run_test() -> str:
    """Run the trip test and return what it wrote to stderr."""
    env = dict(os.environ, PRELUM_TRIP_DIAGS="1")
    cmd = [
        "cargo", "test", "--release", "-p", "prelum-format",
        "--test", "format", "trip_dumps", "--", "--nocapture",
    ]
    # The engine is capped: a runaway allocation once took the desktop with it.
    if subprocess.run(["sh", "-c", "command -v systemd-run"],
                      capture_output=True).returncode == 0:
        cmd = ["systemd-run", "--user", "--scope", "-q",
               "-p", "MemoryMax=3G"] + cmd
    done = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise SystemExit("the trip test failed")
    return done.stderr


def reference() -> list:
    """The complaints trip.log records, in order."""
    out = []
    for line in TRIP_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("! "):
            out.append(line[2:])
        elif line.startswith("Missing character:"):
            out.append(line)
    return out


def norm(s: str) -> str:
    s = s.strip()
    if s.endswith("."):
        s = s[:-1]
    return re.sub(r"\s+", " ", s)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", type=int, default=EXPECT)
    ap.add_argument("--diag", type=pathlib.Path,
                    help="reuse a saved PRELUM_TRIP_DIAGS capture")
    args = ap.parse_args()

    text = args.diag.read_text(encoding="utf-8") if args.diag else run_test()
    ours = [m.group(1).strip()
            for m in re.finditer(r"^DIAG \d+: (.*)$", text, re.M)]
    ref = reference()

    agree = 0
    while (agree < len(ours) and agree < len(ref)
           and norm(ours[agree]) == norm(ref[agree])):
        agree += 1

    print("reference %d complaints, port %d, agree %d"
          % (len(ref), len(ours), agree))
    if agree < len(ours) and agree < len(ref):
        print("\nfirst divergence at %d:" % agree)
        for i in range(max(0, agree - 2), min(len(ours), agree + 3)):
            mark = " " if i >= len(ref) or norm(ours[i]) == norm(ref[i]) else "*"
            print("%s%4d port: %s" % (mark, i, ours[i]))
            print(" %4s ref : %s" % ("", ref[i] if i < len(ref) else "-"))
    if agree < args.expect:
        print("\nregression: %d < %d" % (agree, args.expect), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
