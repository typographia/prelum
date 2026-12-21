#!/usr/bin/env python3
"""The LaTeX2e testfiles gate: the reference `.lvt`/`.tlg` validation suite.

The LaTeX base repository ships its behavioural oracle as `testfiles/*.lvt`
documents, each paired with an expected `.tlg` transcript (and engine-specific
`.xetex.tlg`/`.luatex.tlg` variants).  This gate emulates the parts of
`l3build` the suite relies on: it reads `base/build.lua` and a `config-*.lua`
overlay for `testfiledir`, `testsuppdir`, `checkruns`, `checkengines` and
`stdengine`; copies the test's support files into its work directory; runs the
document with the generated `latex.fmt`; and compares the normalized log with
the expected transcript selected for the engine that ran.

The default run covers the `base` bundle configs and the `required` bundle
`build` cases for `amsmath`, `graphics` and `tools`; `--bundle` selects other
bundles (`required/latex-lab`, `required/firstaid`, ...) and `--config` selects
a config of the chosen bundle(s).

Test failures are recorded in `tools/latex-testfiles.baseline`, which may only
shrink (see `tools/texref.py` for the ledger policy).  The suite needs a real
TFM tree and the generated LaTeX base files; when either is missing the gate
prints a visible SKIP with the reason.

Usage:
    tools/latex-testfiles.py [--cli PATH] [--work DIR] [--latex-dir DIR]
                             [--font-dir DIR] [--bundle NAME ...]
                             [--config NAME ...] [--file NAME ...]
                             [--limit N] [--jobs N] [--list] [--record]
                             [--timeout SECONDS] [--no-build-format]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
REFS = texref.REFS
LATEX = REFS / "macros/latex2e"
BASE = LATEX / "base"
TEX_SRC = LATEX / "texmf/tex"
SUPPORT = LATEX / "support"
BASELINE = ROOT / "tools" / "latex-testfiles.baseline"

ENGINE_PERSONALITY = {"pdftex": "pdftex", "xetex": "xetex", "etex": "pdftex"}
DEFAULT_CONFIGS = [
    "build",
    "config-1run",
    "config-ltcmd",
    "config-lthooks",
    "config-lthooks2",
    "config-ltmarks",
    "config-lttemplates",
]
ALL_CONFIGS = DEFAULT_CONFIGS + [
    "config-TU",
    "config-legacy",
    "config-filenames",
    "config-search",
    "config-doc",
    "config-broken",
]
DEFAULT_BUNDLES = [
    "base",
    "required/amsmath",
    "required/graphics",
    "required/tools",
]
CONFIG_KEYS = (
    "testfiledir",
    "testsuppdir",
    "checkruns",
    "checkengines",
    "stdengine",
    "checksearch",
    "checkdeps",
)
LUA_DEFAULTS = {
    "testfiledir": "testfiles",
    "testsuppdir": None,
    "checkruns": 2,
    "checkengines": ["pdftex", "xetex", "luatex"],
    "stdengine": "pdftex",
    "checksearch": False,
    "checkdeps": [],
}
REQUIRED_FONTS = {
    "cmr10",
    "cmmi10",
    "cmsy10",
    "cmex10",
    "line10",
    "lcircle10",
    "cmtt10",
    "cmss10",
    "cmbx10",
    "cmti10",
    "cmsl10",
    "cmcsc10",
    "cmmib10",
    "cmbsy10",
    "ecrm1000",
    "ecbx1000",
    "ecti1000",
    "ecsl1000",
    "ectt1000",
    "ecss1000",
    "ecsx1000",
    "ecsi1000",
    "msam10",
    "msbm10",
    "eufm10",
    "eusm10",
}


class ConfigError(Exception):
    pass


def strip_lua_comment(line: str) -> str:
    in_string = False
    escaped = False
    for index, char in enumerate(line):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "-" and line.startswith("--", index):
            return line[:index]
    return line


def split_concat(expr: str) -> list[str]:
    parts = []
    current = []
    in_string = False
    escaped = False
    index = 0
    while index < len(expr):
        char = expr[index]
        if in_string:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            current.append(char)
            index += 1
            continue
        if char == "." and index + 1 < len(expr) and expr[index + 1] == ".":
            parts.append("".join(current))
            current = []
            index += 2
            continue
        current.append(char)
        index += 1
    parts.append("".join(current))
    return parts


def _split_table(inner: str) -> list[str]:
    items = []
    current = []
    depth = 0
    in_string = False
    escaped = False
    for char in inner:
        if in_string:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            current.append(char)
        elif char == "{":
            depth += 1
            current.append(char)
        elif char == "}":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    return items


def eval_lua_value(expr: str, env: dict):
    expr = expr.strip()
    if not expr:
        return None
    if expr.startswith("{"):
        if not expr.endswith("}"):
            return None
        inner = expr[1:-1].strip()
        if not inner:
            return []
        values = []
        for item in _split_table(inner):
            value = eval_lua_value(item, env)
            if value is None:
                return None
            values.append(value)
        return values
    parts = split_concat(expr)
    if len(parts) > 1:
        pieces = []
        for part in parts:
            value = eval_lua_value(part, env)
            if value is None:
                return None
            pieces.append(str(value))
        return "".join(pieces)
    token = expr.strip()
    if re.match(r'^"(?:[^"\\]|\\.)*"$', token):
        return token[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if re.match(r"^-?\d+$", token):
        return int(token)
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", token):
        return env.get(token)
    return None


def parse_lua_assignments(text: str, env: dict | None = None) -> dict:
    base = dict(env or {})
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("--"):
            continue
        line = strip_lua_comment(line).strip()
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", line)
        if not match:
            continue
        key, expr = match.group(1), match.group(2).strip()
        if not expr or expr.endswith(" or {}") or " or " in expr:
            continue
        value = eval_lua_value(expr, {**base, **values})
        if value is not None:
            values[key] = value
    return values


def load_config(base_dir: pathlib.Path, config: str) -> dict:
    build_file = base_dir / "build.lua"
    if not build_file.exists():
        raise ConfigError(f"no build.lua at {build_file}")
    build_values = parse_lua_assignments(
        build_file.read_text(encoding="utf-8"), {"maindir": ".."}
    )
    settings = dict(LUA_DEFAULTS)
    for key in CONFIG_KEYS:
        if key in build_values:
            settings[key] = build_values[key]
    if config not in (None, "", "build"):
        name = config
        if not name.startswith("config-"):
            name = "config-" + name
        if not name.endswith(".lua"):
            name += ".lua"
        path = base_dir / name
        if not path.exists():
            raise ConfigError(f"no config {name} at {path}")
        overrides = parse_lua_assignments(
            path.read_text(encoding="utf-8"),
            {**settings, "maindir": build_values.get("maindir", "..")},
        )
        for key in CONFIG_KEYS:
            if key in overrides:
                settings[key] = overrides[key]
    if not isinstance(settings["checkengines"], list):
        settings["checkengines"] = [settings["checkengines"]]
    return settings


def config_paths(base_dir: pathlib.Path, settings: dict) -> tuple[pathlib.Path, pathlib.Path]:
    testdir = (base_dir / str(settings["testfiledir"])).resolve()
    supp = settings.get("testsuppdir") or f"{settings['testfiledir']}/support"
    support = (base_dir / str(supp)).resolve()
    return testdir, support


def case_id(config: str, stem: str, engine: str, label: str = "base") -> str:
    if label == "base":
        return f"{config}:{stem}:{engine}"
    return f"{label}:{config}:{stem}:{engine}"


def resolve_bundle(name: str) -> tuple[pathlib.Path, str]:
    """(directory, ledger label) for a LaTeX2e bundle name."""
    if name in ("", "base"):
        return BASE, "base"
    if name.startswith("required/"):
        directory = LATEX / name
    else:
        directory = LATEX / "required" / name
    return directory.resolve(), pathlib.Path(name).name


def discover_cases(
    base_dir: pathlib.Path, config: str, label: str = "base"
) -> tuple[dict, pathlib.Path, pathlib.Path, list, list]:
    settings = load_config(base_dir, config)
    testdir, support = config_paths(base_dir, settings)
    engines = [e for e in settings["checkengines"] if e in ENGINE_PERSONALITY]
    skipped_engines = [e for e in settings["checkengines"] if e not in ENGINE_PERSONALITY]
    stems = sorted(path.stem for path in testdir.glob("*.lvt")) if testdir.is_dir() else []
    cases = []
    for stem in stems:
        for engine in engines:
            cases.append((case_id(config, stem, engine, label), label, config, stem, engine))
    return settings, testdir, support, cases, skipped_engines


PACKAGE_CALL = re.compile(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{([^}]*)\}")
CLASS_CALL = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^}]*)\}")
INPUT_CALL = re.compile(r"\\input\s*\{?([A-Za-z0-9_.\-/+]+)\}?")


def referenced_files(text: str) -> list[str]:
    """The package, class and input files a `.lvt` names.

    l3build finds these through kpathsea; this is the list the runner asks
    `kpsewhich` about, so a system TeX Live tree supplies the packages the
    reference checkout does not carry.
    """
    names = []

    def add(candidate: str) -> None:
        if candidate and candidate not in names:
            names.append(candidate)

    for match in PACKAGE_CALL.finditer(text):
        for part in match.group(1).split(","):
            name = part.strip()
            if name:
                if not pathlib.Path(name).suffix:
                    name += ".sty"
                add(name)
    for match in CLASS_CALL.finditer(text):
        name = match.group(1).strip()
        if name:
            if not pathlib.Path(name).suffix:
                name += ".cls"
            add(name)
    for match in INPUT_CALL.finditer(text):
        name = match.group(1).strip()
        if name and not name.startswith("\\"):
            if not pathlib.Path(name).suffix:
                name += ".tex"
            add(name)
    return names


def resolve_via_kpsewhich(names, kpse: str) -> dict[str, pathlib.Path | None]:
    """Where each referenced file lives, or None when kpathsea cannot find it."""
    found = {}
    for name in sorted(set(names)):
        try:
            done = subprocess.run(
                [kpse, name],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            found[name] = None
            continue
        path = done.stdout.strip()
        found[name] = pathlib.Path(path) if done.returncode == 0 and path else None
    return found


def cli(given: str | None) -> pathlib.Path:
    return texref.prelum_cli(given)


def font_dirs(given: list[str]) -> list[pathlib.Path]:
    dirs = [pathlib.Path(path).resolve() for path in given]
    if not dirs:
        for root in (
            pathlib.Path("/usr/share/texlive/texmf-dist/fonts/tfm"),
            pathlib.Path("/usr/share/texmf/fonts/tfm"),
            pathlib.Path("/usr/local/texlive/texmf-dist/fonts/tfm"),
            pathlib.Path("C:/msys64/ucrt64/share/texmf-dist/fonts/tfm"),
        ):
            if not root.is_dir():
                continue
            found = {}
            for candidate in root.rglob("*.tfm"):
                if candidate.stem in REQUIRED_FONTS and candidate.parent not in dirs:
                    found.setdefault(candidate.parent, None)
            dirs.extend(sorted(found))
    return [path for path in dirs if path.is_dir()]


def ensure_latex_dir(latex_dir: pathlib.Path) -> bool:
    if (latex_dir / "latex.ltx").exists():
        return True
    formatter = ROOT / "tools" / "latex-format.py"
    if not formatter.exists():
        return False
    subprocess.run(
        [sys.executable, str(formatter), "--work", str(latex_dir)],
        capture_output=True,
        text=True,
    )
    return (latex_dir / "latex.ltx").exists()


def latex_inputs(latex_dir: pathlib.Path, work: pathlib.Path, extra: list[pathlib.Path]) -> list[pathlib.Path]:
    dirs = [work, latex_dir]
    for rel in ("latex/l3kernel", "latex/l3packages", "latex/latexconfig", "generic/unicode-data"):
        candidate = TEX_SRC / rel
        if candidate.is_dir():
            dirs.append(candidate)
    for candidate in extra:
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def prepare_format_work(work: pathlib.Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    texsys = work / "texsys.cfg"
    if not texsys.exists():
        texsys.write_text("% default site configuration for the testfiles gate\n", encoding="ascii")
    hyphen = work / "hyphen.tex"
    if not hyphen.exists():
        source = SUPPORT / "UShyphen.tex"
        if source.exists():
            shutil.copyfile(source, hyphen)
        else:
            hyphen.write_text("% no patterns\n", encoding="ascii")


def build_format(
    binary: pathlib.Path,
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    inputs: list[pathlib.Path],
    fonts: list[pathlib.Path],
    timeout: float | None,
) -> tuple[bool, str]:
    prepare_format_work(work)
    args = [
        "-ini",
        str(latex_dir / "latex.ltx"),
        "--output-directory",
        str(work),
        "--jobname",
        "latex",
    ]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    record = texref.run(binary, args, timeout=timeout)
    fmt = work / "latex.fmt"
    if record.returncode != 0 or not fmt.exists():
        detail = (record.stdout + record.stderr).strip().splitlines()[:3]
        return False, f"latex.fmt build: exit {record.returncode} {detail}"
    return True, ""


def prepare_test(work: pathlib.Path, stem: str, testdir: pathlib.Path, support: pathlib.Path) -> None:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    if support.is_dir():
        for entry in sorted(support.iterdir()):
            if entry.is_file():
                shutil.copy2(entry, work / entry.name)
    for entry in sorted(testdir.glob(f"{stem}.*")):
        suffix = entry.name[len(stem):]
        if suffix == ".lvt" or suffix.endswith(".tlg"):
            continue
        if entry.is_file():
            shutil.copy2(entry, work / entry.name)
    shutil.copy2(testdir / f"{stem}.lvt", work / f"{stem}.lvt")


def compare_log(
    log_text: str,
    expected_path: pathlib.Path,
    work: pathlib.Path,
    paths: list[pathlib.Path],
) -> tuple[bool, str]:
    if "START-TEST-LOG" not in log_text:
        return False, "the log has no START-TEST-LOG marker"
    if not expected_path.exists():
        return False, f"no expected transcript {expected_path.name}"
    expected = texref.extract_test_body(
        expected_path.read_text(encoding="utf-8", errors="replace")
    )
    ours = texref.normalize_transcript(texref.extract_test_body(log_text), paths=paths)
    want = texref.normalize_transcript(expected)
    if ours != want:
        return False, texref.first_difference(ours, want)
    return True, ""


def run_case(
    case: tuple,
    *,
    binary: pathlib.Path,
    fmt: pathlib.Path,
    tests_root: pathlib.Path,
    testdir: pathlib.Path,
    support: pathlib.Path,
    inputs: list[pathlib.Path],
    fonts: list[pathlib.Path],
    checkruns: int,
    timeout: float | None,
) -> tuple[str, str | None]:
    ident, label, config, stem, engine = case
    work = tests_root / label / config / stem / engine
    prepare_test(work, stem, testdir, support)
    personality = ENGINE_PERSONALITY[engine]
    log = work / f"{stem}.log"
    args = [
        str(work / f"{stem}.lvt"),
        "--format",
        str(fmt),
        "--output-directory",
        str(work),
        "--jobname",
        stem,
        # The suite compares transcripts, not rendering; the page-list writer
        # is enough and avoids drawing every test page.
        "-T",
        "xdv" if personality == "xetex" else "dvi",
    ]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    if personality != "pdftex":
        args = ["--personality", personality, *args]
    for number in range(1, checkruns + 1):
        if log.exists():
            log.unlink()
        record = texref.run(binary, args, cwd=work, timeout=timeout)
        if record.timed_out:
            return ident, f"run {number}: timed out after {timeout}s"
        if not log.exists():
            detail = (record.stdout + record.stderr).strip().splitlines()[:1]
            return ident, f"run {number}: exit {record.returncode} wrote no log {detail}"
    log_text = log.read_text(encoding="utf-8", errors="replace")
    expected = testdir / f"{stem}.{engine}.tlg"
    if not expected.exists():
        expected = testdir / f"{stem}.tlg"
    passed, reason = compare_log(log_text, expected, work, [work, *inputs])
    if passed:
        return ident, None
    return ident, reason


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cli")
    parser.add_argument("--work", default=str(ROOT / "target" / "latex-testfiles"))
    parser.add_argument("--latex-dir", default=str(ROOT / "target" / "latex"))
    parser.add_argument("--font-dir", action="append", default=[])
    parser.add_argument("--config", action="append", default=[])
    parser.add_argument("--bundle", action="append", default=[])
    parser.add_argument("--file", action="append", default=[])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    # The real-font `latex.fmt` build is one long run over 800 kB of
    # docstrip output: it takes about three minutes on a loaded Windows host,
    # so the default is a hang guard, not a performance budget.  --timeout
    # still sets an exact value.
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--no-build-format", action="store_true")
    parser.add_argument(
        "--no-system-tex",
        action="store_true",
        help="do not ask kpsewhich for referenced packages",
    )
    args = parser.parse_args()

    if not BASE.is_dir():
        return texref.skip(f"no LaTeX reference tree at {BASE}")

    bundle_names = args.bundle or list(DEFAULT_BUNDLES)
    wanted_files = set()
    for value in args.file:
        wanted_files.update(part for part in value.split(",") if part)

    cases = []
    notes = []
    skipped_configs = []
    skipped_engines = set()
    config_info = {}
    for bundle_name in bundle_names:
        bundle_dir, label = resolve_bundle(bundle_name)
        if not (bundle_dir / "build.lua").exists():
            if args.bundle:
                return texref.fail(f"no bundle build.lua at {bundle_dir}")
            continue
        configs = args.config if args.config else (
            list(DEFAULT_CONFIGS) if label == "base" else ["build"]
        )
        for config in configs:
            try:
                settings, testdir, support, found, unsupported = discover_cases(
                    bundle_dir, config, label
                )
            except ConfigError as error:
                return texref.fail(str(error))
            skipped_engines.update(unsupported)
            if not testdir.is_dir():
                skipped_configs.append(f"{label}:{config}")
                continue
            config_info[(label, config)] = (
                bundle_dir,
                testdir,
                support,
                int(settings["checkruns"]),
            )
            for case in found:
                if wanted_files and case[3] not in wanted_files:
                    continue
                cases.append(case)
    if skipped_configs:
        notes.append(f"configs without testfiles skipped: {', '.join(sorted(skipped_configs))}")
    if skipped_engines:
        notes.append(f"unsupported engines skipped: {', '.join(sorted(skipped_engines))}")
    if not cases:
        return texref.skip(f"no LaTeX testfiles cases selected under {BASE}")
    if args.limit > 0:
        cases = cases[: args.limit]

    if args.list:
        for ident, _, _, _, _ in cases:
            print(ident)
        return 0

    binary = cli(args.cli)
    if not binary.exists():
        return texref.fail(f"no prelum binary at {binary}")

    fonts = font_dirs(args.font_dir)
    if not fonts:
        return texref.skip("no TFM font tree found (install TeX Live fonts or pass --font-dir)")

    latex_dir = pathlib.Path(args.latex_dir).resolve()
    if not ensure_latex_dir(latex_dir):
        return texref.fail(f"latex-format did not produce latex.ltx in {latex_dir}")

    work = pathlib.Path(args.work).resolve()
    fmt = work / "latex.fmt"
    if not args.no_build_format or not fmt.exists():
        base_inputs = latex_inputs(latex_dir, work, [SUPPORT])
        built, reason = build_format(binary, latex_dir, work, base_inputs, fonts, args.timeout)
        if not built:
            return texref.fail(reason)

    system_dirs = {}
    kpse = None if args.no_system_tex else texref.resolve_reference(None, "kpsewhich")
    if kpse:
        referenced = {}
        wanted = set()
        for _, label, config, stem, _ in cases:
            key = (label, config, stem)
            if key in referenced:
                continue
            testdir = config_info[(label, config)][1]
            try:
                text = (testdir / f"{stem}.lvt").read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            names = referenced_files(text)
            referenced[key] = names
            wanted.update(names)
        locations = resolve_via_kpsewhich(wanted, kpse)
        for key, names in referenced.items():
            system_dirs[key] = sorted(
                {locations[name].parent for name in names if locations.get(name) is not None},
                key=str,
            )

    tests_root = work / "cases"
    jobs = []
    for ident, label, config, stem, engine in cases:
        bundle_dir, testdir, support, checkruns = config_info[(label, config)]
        extra = [support, testdir, SUPPORT, bundle_dir]
        extra.extend(system_dirs.get((label, config, stem), []))
        inputs = latex_inputs(latex_dir, work, extra)
        jobs.append(
            (ident, label, config, stem, engine, testdir, support, inputs, checkruns)
        )

    def run_job(job):
        ident, label, config, stem, engine, testdir, support, inputs, checkruns = job
        return run_case(
            (ident, label, config, stem, engine),
            binary=binary,
            fmt=fmt,
            tests_root=tests_root,
            testdir=testdir,
            support=support,
            inputs=inputs,
            fonts=fonts,
            checkruns=checkruns,
            timeout=args.timeout,
        )

    results = []
    if args.jobs > 1 and len(jobs) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(run_job, jobs))
    else:
        results = [run_job(job) for job in jobs]

    seen = set()
    failed = {}
    for ident, reason in results:
        seen.add(ident)
        if reason is not None:
            failed[ident] = reason

    return texref.judge(
        "latex-testfiles",
        seen,
        failed,
        BASELINE,
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
