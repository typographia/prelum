#!/usr/bin/env python3
r"""Compare random plain-TeX paragraphs with pdftex, command for command.

    tools/paragraph-fuzz.py [SEED] [COUNT]

Each document varies the paragraph parameters (measure, skips, tolerances,
`\\lastlinefit`, `\\emergencystretch`, `\\parshape`, `\\hangindent`, ...), the
words (including ones with ligatures and kerning pairs: `office`, `waffle`,
`difficult`), inline formulas, and line-break penalties.  The document is set
by the engine and by `pdftex` (which uses the installed `plain.tex`), and the
two DVIs are compared through `dvitype` after dropping byte offsets and font
numbers, the same rule the plain byte gate uses.

A run prints one line per mismatch and the number of documents that differ.
Exit status is the number of mismatches, capped at 100.

The engine has to be built first: `cargo build --release -p prelum-cli`.
A `plain-driver.fmt` next to the engine is used when it exists; the plain
byte gate (`crates/prelum-cli/tests/plain.rs`) writes one.

On 2026-12-06, seed 5 and 100 documents leaves two differences, both
documents that mix `{\tt ...}` or `\ss` with `\xspaceskip`: the engine's
line breaks leave a different cut than pdftex's.  Every other document in
this sweep is command-for-command identical, including the hyphenated
ligature words (`office`, `waffle`, `efficient`, `difficult`) whose
discretionaries come from TeX's `reconstitute` model (tex.web:17787).
"""

import pathlib
import random
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXLIVE = pathlib.Path("/usr/share/texlive/texmf-dist")
SEARCH = [
    "--input-dir", TEXLIVE / "tex/plain/base",
    "--input-dir", TEXLIVE / "tex/generic/hyphen",
    "--font-dir", TEXLIVE / "fonts/tfm/public/cm",
    "--font-dir", TEXLIVE / "fonts/tfm/public/knuth-lib",
]
WORDS = [
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi", "rho",
    "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega", "one", "two",
    "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "office", "difficult", "efficient", "flags", "waffle",
    "supercalifragilistic", "antidisestablishment", "the", "quick", "brown",
    "fox", "jumps", "over", "lazy", "dog",
]
INLINE = [
    "{\\bf bold}", "{\\it italic}", "{\\tt typewriter}", "{\\ss strasse}",
    "$x^2$", "$a+b=c$", "\\hbox{box}", "\\kern1pt",
    "\\hskip2pt", "---", "--", "``quoted''",
]


def engine() -> pathlib.Path:
    for profile in ("release", "debug"):
        path = ROOT / "target" / profile / "prelum"
        if path.exists():
            return path
    sys.exit("build the CLI first: cargo build -p prelum-cli")


def commands(dvi: pathlib.Path) -> list[str]:
    out = subprocess.run(["dvitype", str(dvi)], capture_output=True, text=True)
    lines = []
    for line in out.stdout.splitlines():
        match = re.match(r"^\d+: (.*)$", line)
        if not match:
            continue
        text = match.group(1)
        if text.startswith("fntdef"):
            text = "fntdef N: " + text.split(": ", 1)[1]
        elif text.startswith("fntnum"):
            text = "fntnumN " + text.split(" ", 1)[1]
        lines.append(text)
    return lines


def setup(rng: random.Random) -> str:
    hsize = rng.choice([60, 75, 90, 105, 120, 135, 150, 165, 180, 195, 210])
    parts = [f"\\hsize={hsize}pt"]
    parts.append(f"\\parindent={rng.choice(['0pt', '1em', '2em', '10pt', '-1em'])}")
    if rng.random() < 0.4:
        parts.append("\\leftskip=" + rng.choice(["1em", "0pt plus 1em"]))
    if rng.random() < 0.4:
        parts.append("\\rightskip=" + rng.choice(["1em", "0pt plus 1em", "0pt plus 1fil"]))
    if rng.random() < 0.3:
        parts.append(f"\\tolerance={rng.choice([100, 200, 1000, 10000])}")
    if rng.random() < 0.2:
        parts.append(f"\\pretolerance={rng.choice([-1, 100, 500])}")
    if rng.random() < 0.25:
        parts.append(f"\\emergencystretch={rng.choice(['0.5em', '1em', '3em'])}")
    if rng.random() < 0.3:
        parts.append(f"\\lastlinefit={rng.choice([0, 1, 333, 500, 999, 1000])}")
    if rng.random() < 0.2:
        parts.append(f"\\spaceskip={rng.choice(['4pt plus 2pt', '3pt'])}")
    if rng.random() < 0.2:
        parts.append(f"\\xspaceskip={rng.choice(['6pt', '5pt plus 2pt'])}")
    if rng.random() < 0.15:
        parts.append(f"\\hyphenpenalty={rng.choice([0, 50, 10000])}")
    if rng.random() < 0.15:
        parts.append(f"\\linepenalty={rng.choice([0, 10, 100])}")
    if rng.random() < 0.2:
        n = rng.choice([1, 2, 3])
        shape = " ".join(
            f"{rng.choice(['0pt', '1em', '10pt'])} {rng.choice(['40pt', '60pt', '80pt', '120pt'])}"
            for _ in range(n)
        )
        parts.append(f"\\parshape={n} {shape}")
    if rng.random() < 0.15:
        parts.append(
            f"\\hangindent={rng.choice(['1em', '-1em', '2em'])} "
            f"\\hangafter={rng.choice([-1, 1, 2])}"
        )
    return " ".join(parts)


def paragraph(rng: random.Random) -> str:
    words = [rng.choice(WORDS + INLINE) for _ in range(rng.randint(3, 40))]
    text = " ".join(words)
    if rng.random() < 0.2:
        text += " \\par " + " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 12)))
    if rng.random() < 0.15:
        text += "\\break " + " ".join(rng.choice(WORDS) for _ in range(4))
    return text


def ensure_format(exe: pathlib.Path) -> pathlib.Path:
    """Build the plain format when it is missing or older than the engine.

    A format is a memory image keyed to the engine's primitive table, so an
    engine that changed refuses an older one; the engine's mtime is the
    proxy the other gates use.
    """
    fmt = exe.parent / "tmp" / "plain-driver.fmt"
    if fmt.exists():
        built = fmt.stat().st_mtime
        engine = exe.stat().st_mtime
        if built >= engine:
            return fmt
        fmt.unlink()
    fmt.parent.mkdir(parents=True, exist_ok=True)
    driver = fmt.parent / "plain-driver.tex"
    driver.write_text("\\input plain\n\\dump\n", encoding="utf-8")
    run = subprocess.run(
        [exe, "-ini", driver, "--output-directory", fmt.parent,
         *map(str, SEARCH)],
        capture_output=True,
    )
    if run.returncode or not fmt.exists():
        sys.exit(f"the plain format does not build: {run.stderr[-400:]!r}")
    return fmt


def main() -> int:
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    exe = engine()
    fmt = ensure_format(exe)
    rng = random.Random(seed)
    bad = 0
    for index in range(count):
        source = f"{setup(rng)}\n{paragraph(rng)}\\par\n\\bye\n"
        document = ROOT / "target" / "paragraph-fuzz.tex"
        document.write_text(source, encoding="utf-8")
        run = subprocess.run(
            [exe, document, "-T", "dvi", "--output-directory", document.parent,
             "--format", fmt, *map(str, SEARCH)],
            capture_output=True,
        )
        if run.returncode:
            print(f"document {index}: the engine failed: {run.stderr[-200:]!r}")
            bad += 1
            continue
        subprocess.run(
            ["pdftex", "-interaction=batchmode", "-output-format=dvi",
             f"-jobname=fuzz-reference", document.name],
            cwd=document.parent, capture_output=True,
        )
        got = commands(document.with_suffix(".dvi"))
        want = commands(document.parent / "fuzz-reference.dvi")
        if got == want:
            continue
        at = next(
            (i for i, (a, b) in enumerate(zip(got, want)) if a != b),
            min(len(got), len(want)),
        )
        print(f"document {index} differs at command {at}:")
        print(f"  engine: {got[at] if at < len(got) else '<end>'}")
        print(f"  pdftex: {want[at] if at < len(want) else '<end>'}")
        bad += 1
    print(f"{bad} of {count} documents differ")
    return min(bad, 100)


if __name__ == "__main__":
    sys.exit(main())
