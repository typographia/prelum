#!/usr/bin/env python3
"""The replay gate: a run that read the machine repeats exactly.

A document that calls `os.clock`, `os.time` or `os.getenv` is outside the
determinism contract on its own: the value depends on the machine.  The
engine records every such read in the transcript (`LUA READ name=value`) and
answers from the record when it is primed, which is what this gate checks:

  1. record: compile the document, keeping its log;
  2. replay: compile it again with `--lua-replay` on that log, with a
     *different* environment value set, so a replay that read the machine
     would print something else;
  3. require the same exit status, a byte-identical log, and byte-identical
     SVG.

If this passes, a run that depended on its machine is reproducible from its
own log, which is the point of recording the reads at all.

Usage: tools/lua-replay.py [--work DIR] [--cli PATH]
"""

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LUA_FEATURE_MESSAGE = "needs a build with the `lua` feature"

DOCUMENT = r"""\directlua{tex.sprint(string.char(92) .. "message{CLOCK[", os.clock(), "]}")}
\directlua{tex.sprint(string.char(92) .. "message{TIME[", os.time(), "]}")}
\directlua{tex.sprint(string.char(92) .. "message{DATE[", os.date("!*t").year, "]}")}
\directlua{tex.sprint(string.char(92) .. "message{ENV[", os.getenv("PRELUML_REPLAY_PROBE"), "]}")}
\vbox{\hrule width 10pt height 2pt}
\end
"""


def cli(given: str | None) -> pathlib.Path:
    if given:
        return pathlib.Path(given).resolve()
    exe = ROOT / "target" / "debug" / ("prelum.exe" if sys.platform == "win32" else "prelum")
    # Build every time: an existing binary may have been built without the
    # `lua` feature by another gate's `cargo build`, and a run that silently
    # used it would fail for a reason that has nothing to do with replay.
    subprocess.run(
        ["cargo", "build", "-q", "-p", "prelum-cli", "--features", "lua"],
        cwd=ROOT,
        check=False,
        capture_output=True,
    )
    return exe


def missing_lua_reason(output: str, binary: pathlib.Path) -> str | None:
    """Why the CLI cannot run `--lua`, or None when it has the feature."""
    if LUA_FEATURE_MESSAGE in output:
        return (
            f"Prelum CLI at {binary} lacks the `lua` feature "
            "(cargo build -p prelum-cli --features lua)"
        )
    if "unknown option" in output.lower() or "unrecognized" in output.lower():
        return f"Prelum CLI at {binary} does not accept `--lua`: {output.strip()[:120]}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=str(ROOT / "target" / "lua-replay"))
    parser.add_argument("--cli")
    args = parser.parse_args()

    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    binary = cli(args.cli)
    if not binary.exists():
        print(f"FAIL no prelum binary at {binary}")
        return 1
    document = work / "replay.tex"
    document.write_text(DOCUMENT, encoding="ascii")

    problems = []

    def run(job: str, extra: list[str], environment: str) -> tuple[int, bytes, bytes, str]:
        previous = os.environ.get("PRELUML_REPLAY_PROBE")
        os.environ["PRELUML_REPLAY_PROBE"] = environment
        try:
            done = subprocess.run(
                [
                    str(binary),
                    str(document),
                    "--output-directory",
                    str(work),
                    "--jobname",
                    job,
                    "--lua",
                    *extra,
                ],
                capture_output=True,
                text=True,
            )
        finally:
            if previous is None:
                os.environ.pop("PRELUML_REPLAY_PROBE", None)
            else:
                os.environ["PRELUML_REPLAY_PROBE"] = previous
        log = (work / f"{job}.log").read_bytes() if (work / f"{job}.log").exists() else b""
        svg = (work / f"{job}.svg").read_bytes() if (work / f"{job}.svg").exists() else b""
        return done.returncode, log, svg, done.stdout + done.stderr

    recorded_code, recorded_log, recorded_svg, recorded_output = run(
        "recorded", [], "recorded-value"
    )
    lua_reason = missing_lua_reason(recorded_output, binary)
    if lua_reason is not None:
        print(f"SKIP {lua_reason}")
        return 0
    if recorded_code != 0:
        problems.append(f"the recording run failed with exit {recorded_code}")
    if b"LUA READ os.getenv:PRELUML_REPLAY_PROBE=recorded-value" not in recorded_log:
        problems.append("the recording run did not record the environment read")
    if b"LUA READ os.clock=" not in recorded_log:
        problems.append("the recording run did not record the clock read")
    if b"LUA READ os.date=" not in recorded_log:
        problems.append("the recording run did not record the date read")

    replay_code, replay_log, replay_svg, _ = run(
        "replay",
        ["--lua-replay", str(work / "recorded.log")],
        "different-value",
    )
    if replay_code != recorded_code:
        problems.append(f"the replay exited {replay_code}, the recording {recorded_code}")
    if replay_log != recorded_log:
        problems.append("the replay's log differs from the recording's")
    if replay_svg != recorded_svg:
        problems.append("the replay's SVG differs from the recording's")
    if b"different-value" in replay_log:
        problems.append("the replay read the machine instead of the record")

    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print(f"ok   replay: {len(replay_log)} log bytes, {len(replay_svg)} SVG bytes, identical")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
