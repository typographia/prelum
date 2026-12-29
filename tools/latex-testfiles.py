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

Engines map to Prelum personalities: `pdftex`/`etex` -> `pdftex`, `xetex` ->
`xetex`, and `luatex` -> `--personality luatex --lua`.  LuaTeX cases are
opt-in in mixed-engine configs via `--luatex`; a config that requests only
LuaTeX runs it by default.  A LuaTeX format/run needs a CLI built with
`--features lua`; a CLI without that feature is a visible SKIP.

Test failures are recorded in `tools/latex-testfiles.baseline`, which may only
shrink (see `tools/texref.py` for the ledger policy).  The suite needs a real
TFM tree and the generated LaTeX base files; when either is missing the gate
prints a visible SKIP with the reason.

Usage:
    tools/latex-testfiles.py [--cli PATH] [--work DIR] [--latex-dir DIR]
                             [--font-dir DIR] [--bundle NAME ...]
                             [--config NAME ...] [--file NAME ...]
                             [--limit N] [--jobs N] [--list] [--record]
                             [--baseline PATH] [--luatex]
                             [--timeout SECONDS] [--build-timeout SECONDS]
                             [--run-timeout SECONDS] [--no-build-format]
                             [--pdflatex-format auto|on|off]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import texref

ROOT = texref.ROOT
REFS = texref.REFS
LATEX = REFS / "macros/latex2e"
BASE = LATEX / "base"
TEX_SRC = LATEX / "texmf/tex"
SUPPORT = LATEX / "support"
BASELINE = ROOT / "tools" / "latex-testfiles.baseline"

ENGINE_PERSONALITY = {
    "pdftex": "pdftex",
    "xetex": "xetex",
    "etex": "pdftex",
    "luatex": "luatex",
}
FORMAT_STEMS = {"pdftex": "latex", "xetex": "latex-xetex", "luatex": "latex-luatex"}
LUA_FEATURE_MESSAGE = "needs a build with the `lua` feature"
FORMAT_MAGIC = b"PRELUMFMT"
PERSONALITY_BYTES = {0: "pdftex", 1: "xetex", 2: "luatex"}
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
    "dynamicfiles",
)
LUA_DEFAULTS = {
    "testfiledir": "testfiles",
    "testsuppdir": None,
    "checkruns": 2,
    "checkengines": ["pdftex", "xetex", "luatex"],
    "stdengine": "pdftex",
    "checksearch": False,
    "checkdeps": [],
    "dynamicfiles": [],
}
# Standard TeX Live TFM roots for generic font discovery (see texref.py).
TFM_ROOTS = texref.TFM_ROOTS
# Directories of the reference `texmf/tex` tree that hold files which are not
# generated into `latex_dir`: l3kernel/l3packages, latexconfig, tex-ini-files
# and the pdfmanagement/tagpdf/graphics-def/mwe support trees.  l3build finds
# these through its local texmf tree, so their log paths normalize to `../`.
TEX_INPUT_RELS = (
    "latex",
    "latex/l3kernel",
    "latex/l3packages",
    "latex/latexconfig",
    "generic/tex-ini-files",
    "latex/pdfmanagement",
    "latex/tagpdf",
    "latex/graphics-def",
    "generic/unicode-data",
)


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
    if token in ("true", "false"):
        return token == "true"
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


def lua_string_expr(expr: str, env: dict) -> str | None:
    """Evaluate a Lua string made of quoted literals and `..` concatenations."""
    parts = []
    start = 0
    quoted = False
    escaped = False
    i = 0
    while i < len(expr):
        ch = expr[i]
        if quoted:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = False
            i += 1
            continue
        if ch == '"':
            quoted = True
            i += 1
            continue
        if ch == "." and i + 1 < len(expr) and expr[i + 1] == ".":
            parts.append(expr[start:i].strip())
            i += 2
            start = i
            continue
        i += 1
    parts.append(expr[start:].strip())
    out = []
    for part in parts:
        if not part:
            return None
        if re.match(r'^"(?:[^"\\]|\\.)*"$', part):
            out.append(part[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", part) and part in env:
            value = env[part]
            if isinstance(value, str):
                out.append(value)
            else:
                return None
        else:
            return None
    return "".join(out)


def parse_checkdeps(text: str, env: dict) -> list[str] | None:
    match = re.search(r"(?m)^\s*checkdeps\s*=\s*\{([^}]*)\}", text, re.S)
    if not match:
        return None
    body = "\n".join(line.split("--", 1)[0] for line in match.group(1).splitlines())
    deps = []
    for item in body.split(","):
        item = item.strip()
        if not item:
            continue
        value = lua_string_expr(item, env)
        if value is None:
            return None
        deps.append(value)
    return deps


def load_config(base_dir: pathlib.Path, config: str) -> dict:
    build_file = base_dir / "build.lua"
    if not build_file.exists():
        raise ConfigError(f"no build.lua at {build_file}")
    build_text = build_file.read_text(encoding="utf-8")
    build_values = parse_lua_assignments(build_text, {"maindir": ".."})
    settings = dict(LUA_DEFAULTS)
    for key in CONFIG_KEYS:
        if key in build_values:
            settings[key] = build_values[key]
    base_env = {**build_values, "maindir": build_values.get("maindir", "..")}
    deps_set = False
    deps = parse_checkdeps(build_text, base_env)
    if deps is not None:
        settings["checkdeps"] = [(base_dir / dep).resolve() for dep in deps]
        deps_set = True
    if config not in (None, "", "build"):
        name = config
        if not name.startswith("config-"):
            name = "config-" + name
        if not name.endswith(".lua"):
            name += ".lua"
        path = base_dir / name
        if not path.exists():
            raise ConfigError(f"no config {name} at {path}")
        config_text = path.read_text(encoding="utf-8")
        overrides = parse_lua_assignments(
            config_text,
            {**settings, "maindir": build_values.get("maindir", "..")},
        )
        for key in CONFIG_KEYS:
            if key in overrides:
                settings[key] = overrides[key]
        deps = parse_checkdeps(config_text, base_env)
        if deps is not None:
            settings["checkdeps"] = [(base_dir / dep).resolve() for dep in deps]
            deps_set = True
    if not deps_set:
        # build-config.lua's default: `checkdeps = { maindir .. "/base" }`.
        default = (base_dir / build_values.get("maindir", "..") / "base").resolve()
        if default.is_dir():
            settings["checkdeps"] = [default]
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
    base_dir: pathlib.Path,
    config: str,
    label: str = "base",
    include_luatex: bool = False,
) -> tuple[dict, pathlib.Path, pathlib.Path, list, list]:
    settings = load_config(base_dir, config)
    testdir, support = config_paths(base_dir, settings)
    mapped = [e for e in settings["checkengines"] if e in ENGINE_PERSONALITY]
    skipped_engines = [e for e in settings["checkengines"] if e not in ENGINE_PERSONALITY]
    # LuaTeX is opt-in for mixed-engine configs so the default pdftex/xetex
    # ledger is unchanged; a LuaTeX-only config runs it without a flag.
    if "luatex" in mapped and not include_luatex and mapped != ["luatex"]:
        mapped = [e for e in mapped if e != "luatex"]
        skipped_engines.append("luatex")
    engines = mapped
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


def resolve_via_kpsewhich(
    names,
    kpse: str,
    cache: dict | None = None,
) -> dict[str, pathlib.Path | None]:
    """Where each referenced file lives, or None when kpathsea cannot find it."""
    found = {}
    for name in sorted(set(names)):
        if cache is not None and name in cache:
            found[name] = cache[name]
            continue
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
            if cache is not None:
                cache[name] = None
            continue
        path = done.stdout.strip()
        found[name] = pathlib.Path(path) if done.returncode == 0 and path else None
        if cache is not None:
            cache[name] = found[name]
    return found


def resolve_dependency_dirs(
    roots: list[pathlib.Path],
    kpse: str,
    cache: dict | None = None,
) -> list[pathlib.Path]:
    """Every directory kpathsea needs for the roots and their dependencies.

    A package such as hyperref loads further packages (iftex, kvsetkeys,
    ...); the `.lvt` only names the first.  Follow `\\RequirePackage`/`\\input`
    references recursively through kpsewhich so the engine sees the whole
    dependency tree, the way l3build does.
    """
    if cache is None:
        cache = {}
    dirs: set[pathlib.Path] = set()
    seen: set[pathlib.Path] = set()
    queue = list(roots)
    while queue:
        path = queue.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        dirs.add(path.parent)
        try:
            if path.stat().st_size > 2_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in referenced_files(text):
            if name not in cache:
                resolve_via_kpsewhich([name], kpse, cache)
            found = cache.get(name)
            if found is not None and found not in seen:
                queue.append(found)
    return sorted(dirs, key=str)


def cli(given: str | None) -> pathlib.Path:
    return texref.prelum_cli(given).resolve()


OPEN_TYPE_ROOTS = (
    "/usr/share/texlive/texmf-dist/fonts/opentype",
    "/usr/share/texmf/fonts/opentype",
    "/usr/local/texlive/texmf-dist/fonts/opentype",
    "C:/msys64/ucrt64/share/texmf-dist/fonts/opentype",
    "C:/msys64/mingw64/share/texmf-dist/fonts/opentype",
)


def font_dirs(given: list[str], roots=None) -> list[pathlib.Path]:
    """TFM directories plus the standard OpenType program directories.

    An explicit `--font-dir` replaces the search.  Without one, the
    discovery roots are TFM directories only; XeTeX's native fonts
    (`TU/lmr/...=[lmroman10-regular]`) live in the separate
    `fonts/opentype` trees, so those are added here as well.
    """
    dirs = texref.tfm_font_dirs(given, roots)
    if given or roots is not None:
        return dirs
    seen = set(dirs)
    for root_name in OPEN_TYPE_ROOTS:
        root = pathlib.Path(root_name)
        if not root.is_dir():
            continue
        for extension in ("*.otf", "*.ttf", "*.ttc"):
            for file in sorted(root.rglob(extension), key=str):
                parent = file.parent.resolve()
                if parent in seen:
                    continue
                seen.add(parent)
                dirs.append(parent)
    return dirs


BUNDLE_PACKAGES = {
    "base": ("base", "firstaid"),
    "amsmath": ("base", "firstaid", "amsmath"),
    "graphics": ("base", "tools", "firstaid", "graphics"),
    "tools": ("base", "amsmath", "graphics", "firstaid", "tools"),
}


def bundle_input_view(
    latex_dir: pathlib.Path,
    label: str,
    work: pathlib.Path,
    cache: dict,
) -> pathlib.Path:
    """A symlink view of latex_dir holding only the files a bundle may see.

    l3build unpacks only the bundle under test and its `checkdeps` into the
    test tree, so packages from another required bundle must stay missing:
    base tests rely on `\\IfFileExists{multicol.sty}` being false.  The
    shared format directory holds every bundle's generated files, so a view
    per label restores the reference search path without copying files.
    """
    allowed = BUNDLE_PACKAGES.get(label)
    manifest = latex_dir / ".latex-manifest.json"
    if allowed is None or not manifest.exists():
        return latex_dir
    key = (str(latex_dir), label)
    if key in cache:
        return cache[key]
    view = work / "views" / label
    stamp = view / ".stamp"
    fresh = (
        stamp.exists()
        and stamp.read_text(encoding="utf-8").strip()
        == f"{manifest.stat().st_mtime_ns}:{','.join(allowed)}"
    )
    if not fresh:
        if view.exists():
            shutil.rmtree(view)
        view.mkdir(parents=True)
        try:
            owners = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache[key] = latex_dir
            return latex_dir
        for name, owner in sorted(owners.items()):
            if owner not in allowed:
                continue
            source = latex_dir / name
            if source.is_file():
                os.symlink(source, view / name)
        stamp.write_text(
            f"{manifest.stat().st_mtime_ns}:{','.join(allowed)}\n",
            encoding="utf-8",
        )
    cache[key] = view
    return view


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


def latex_external_dirs() -> list[pathlib.Path]:
    """The reference-tree input directories outside the generated tree.

    l3build searches each local texmf tree recursively (`dir//`), so nested
    package directories such as `l3packages/xparse` are passed too.
    """
    dirs = []
    for rel in TEX_INPUT_RELS:
        candidate = TEX_SRC / rel
        if candidate.is_dir():
            dirs.append(candidate)
            for subdir in sorted(candidate.rglob("*")):
                if subdir.is_dir():
                    dirs.append(subdir)
    return dirs


def latex_inputs(
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    extra: list[pathlib.Path],
    *,
    extra_first: bool = False,
) -> list[pathlib.Path]:
    dirs = [work]
    if not extra_first:
        dirs.append(latex_dir)
    if extra_first:
        for candidate in extra:
            if candidate.is_dir() and candidate not in dirs:
                dirs.append(candidate)
        dirs.append(latex_dir)
        dirs.extend(latex_external_dirs())
        return dirs
    dirs.extend(latex_external_dirs())
    for candidate in extra:
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def file_names_in(directories: list[pathlib.Path] | tuple) -> set[str]:
    """Top-level file names in the directories the engine searches."""
    names: set[str] = set()
    for directory in directories:
        path = pathlib.Path(directory)
        if not path.is_dir():
            continue
        for entry in path.iterdir():
            if entry.is_file():
                names.add(entry.name)
    return names


def external_file_names(
    external_dirs: list[pathlib.Path] | tuple,
    local_dirs: list[pathlib.Path] | tuple,
) -> frozenset[str]:
    """Files found only in external input dirs (l3build's `../` paths).

    Files that also exist in the generated/local tree or the test work
    directory win in the search order and are logged without a prefix, as
    l3build copies its local files into the test directory.
    """
    local = file_names_in(local_dirs)
    return frozenset(file_names_in(external_dirs) - local)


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


def format_path(
    work: pathlib.Path, personality: str = "pdftex", *, pdflatex: bool = True
) -> pathlib.Path:
    """The cached format file for an engine personality.

    pdfTeX/e-TeX share the pdftex personality but need different formats:
    the reference `pdftex` engine is `pdflatex` (pdftexconfig before
    latex.ltx), while `etex` is DVI-only and uses bare latex.ltx.  They get
    `latex.fmt` and `latex-dvi.fmt` so both can live in one work directory.
    XeTeX and LuaTeX have their own `latex-xetex.fmt` / `latex-luatex.fmt`
    because a format records the personality that wrote it (docs/08 F10).
    """
    name = ENGINE_PERSONALITY.get(personality, personality)
    stem = FORMAT_STEMS.get(name, f"latex-{name}")
    if name == "pdftex" and not pdflatex:
        stem += "-dvi"
    return pathlib.Path(work) / f"{stem}.fmt"


def format_personality(path: pathlib.Path) -> str | None:
    """The personality byte in a Prelum format header, when readable."""
    try:
        with pathlib.Path(path).open("rb") as handle:
            header = handle.read(22)
    except OSError:
        return None
    if len(header) < 22 or header[:len(FORMAT_MAGIC)] != FORMAT_MAGIC:
        return None
    return PERSONALITY_BYTES.get(header[21])


def format_is_current(
    path: pathlib.Path,
    personality: str,
    sources: list[pathlib.Path] | tuple = (),
) -> bool:
    """Whether a cached format exists, names the personality and is fresh."""
    if not path.is_file() or format_personality(path) != personality:
        return False
    try:
        built = path.stat().st_mtime_ns
    except OSError:
        return False
    for source in sources:
        try:
            if pathlib.Path(source).stat().st_mtime_ns > built:
                return False
        except OSError:
            continue
    return True


def format_inputs_stamp(fmt: pathlib.Path) -> pathlib.Path:
    return fmt.with_name(fmt.name + ".inputs")


def format_inputs_match(fmt: pathlib.Path, inputs: list[pathlib.Path]) -> bool:
    """Whether a cached format was built from the same input-dir order.

    The input order decides which `fonttext.cfg` wins (generated TU copy vs
    support OT1 copy), and every format name is shared between config-TU and
    the other configs, so the freshness check must key on the inputs too.
    """
    try:
        text = format_inputs_stamp(fmt).read_text(encoding="utf-8")
    except OSError:
        return False
    return text == "\n".join(str(path) for path in inputs)


def use_pdflatex_format(mode: str, bundle_names: list[str] | tuple[str, ...]) -> bool:
    """Whether pdftex runs should load pdftexconfig before latex.ltx.

    `auto` enables the pdflatex format convention for every bundle now that
    the pdfTeX map/file primitives the `pdfoutput=1` path needs are in place.
    `\\pdfmapfile`/`\\pdfmapline` record their entries, so the reference
    `.tlg` transcripts' `l3backend-pdftex.def` and driver choices match.
    The plain `etex` engine stays on the bare format: see
    `engine_uses_pdflatex`.
    """
    if mode == "on":
        return True
    if mode == "off":
        return False
    if mode != "auto":
        raise ValueError(f"unknown pdflatex-format mode: {mode}")
    return bool(bundle_names)


def engine_uses_pdflatex(engine: str, pdflatex_format: bool) -> bool:
    """Whether this engine's format loads pdftexconfig before latex.ltx.

    The reference `pdftex` engine is `pdflatex`, while `etex` is the plain
    e-TeX DVI engine and keeps the bare-latex format (dvips driver).
    """
    return pdflatex_format and engine == "pdftex"


def format_source(
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    personality: str = "pdftex",
    *,
    pdflatex: bool = True,
) -> pathlib.Path:
    """The ini source a reference engine loads for this personality.

    l3build's pdftex tests run the reference `pdflatex` format, which inputs
    `pdftexconfig.tex` (PDF output mode, A4 paper) before `latex.ltx`; the
    `.tlg` transcripts therefore select `l3backend-pdftex.def` and the PDF
    primitives.  Building the format from bare `latex.ltx` starts in DVI mode
    and selects the dvips backend instead.  XeTeX and LuaTeX formats input
    `latex.ltx` directly.

    l3build pins the reference runs to its default epoch 1463734800
    (2016-05-20 09:00 UTC) with `SOURCE_DATE_EPOCH_TEX_PRIMITIVES=1`; the
    engine reads its date only from its deterministic defaults, so the test
    wrapper assigns TeX's date primitives to that epoch before `latex.ltx`.
    """
    latex = latex_dir / "latex.ltx"
    epoch = "\\year=2016\\month=5\\day=20\\time=540\n"
    pdftex = ENGINE_PERSONALITY.get(personality, personality) == "pdftex"
    work.mkdir(parents=True, exist_ok=True)
    if pdflatex and pdftex:
        config = TEX_SRC / "generic" / "tex-ini-files" / "pdftexconfig.tex"
        if not config.is_file():
            return latex
        target = work / "pdftexconfig.tex"
        if not target.exists() or target.read_bytes() != config.read_bytes():
            shutil.copyfile(config, target)
        wrapper = work / "pdflatex.ini"
        content = (
            "% generated from pdftexconfig.tex + latex.ltx\n"
            f"{epoch}"
            "\\input pdftexconfig.tex\n"
            "\\input latex.ltx\n"
            "\\endinput\n"
        )
    else:
        wrapper = work / "l3build-epoch.ini"
        content = (
            "% generated from latex.ltx with l3build's fixed epoch\n"
            f"{epoch}"
            "\\input latex.ltx\n"
            "\\endinput\n"
        )
    if not wrapper.exists() or wrapper.read_text(encoding="ascii") != content:
        wrapper.write_text(content, encoding="ascii")
    return wrapper


def format_dependencies(
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    personality: str,
    binary: pathlib.Path,
    *,
    pdflatex: bool = True,
) -> list[pathlib.Path]:
    """Files whose timestamps make a cached format stale."""
    source = format_source(latex_dir, work, personality, pdflatex=pdflatex)
    sources = [latex_dir / "latex.ltx", binary]
    if source != latex_dir / "latex.ltx":
        sources.append(source)
        if (
            pdflatex
            and ENGINE_PERSONALITY.get(personality, personality) == "pdftex"
        ):
            sources.append(work / "pdftexconfig.tex")
    return sources


def build_format(
    binary: pathlib.Path,
    latex_dir: pathlib.Path,
    work: pathlib.Path,
    inputs: list[pathlib.Path],
    fonts: list[pathlib.Path],
    timeout: float | None,
    personality: str = "pdftex",
    *,
    pdflatex: bool = True,
) -> tuple[bool, str]:
    name = ENGINE_PERSONALITY.get(personality, personality)
    prepare_format_work(work)
    source = format_source(latex_dir, work, name, pdflatex=pdflatex)
    fmt = format_path(work, name, pdflatex=pdflatex)
    try:
        fmt.unlink()
    except FileNotFoundError:
        pass
    args = []
    if name == "luatex":
        args += ["--personality", "luatex", "--lua"]
    elif name != "pdftex":
        args += ["--personality", name]
    args += [
        "-ini",
        str(source),
        "--output-directory",
        str(work),
        "--jobname",
        fmt.stem,
    ]
    for directory in inputs:
        args += ["--input-dir", str(directory)]
    for directory in fonts:
        args += ["--font-dir", str(directory)]
    record = texref.run(binary, args, cwd=work, timeout=timeout)
    if not fmt.exists() or format_personality(fmt) != name:
        detail = (record.stdout + record.stderr).strip().splitlines()[:3]
        return False, f"{fmt.name} build: exit {record.returncode} {detail}"
    format_inputs_stamp(fmt).write_text(
        "\n".join(str(path) for path in inputs), encoding="utf-8"
    )
    return True, ""


def lua_feature_reason(
    binary: pathlib.Path, timeout: float | None = 30.0
) -> str | None:
    """Why the CLI cannot run LuaTeX, or None when `--lua` is accepted."""
    with tempfile.TemporaryDirectory(prefix="prelum-lua-probe-") as scratch:
        probe = pathlib.Path(scratch) / "probe.tex"
        probe.write_text("\\end\n", encoding="ascii")
        record = texref.run(
            binary,
            [
                str(probe),
                "--lua",
                "--output-directory",
                scratch,
                "--jobname",
                "probe",
            ],
            timeout=timeout,
        )
    output = record.stdout + record.stderr
    if record.timed_out:
        return f"Prelum CLI `--lua` probe timed out after {timeout:g}s"
    if LUA_FEATURE_MESSAGE in output:
        return (
            f"Prelum CLI at {binary} lacks the `lua` feature "
            "(cargo build -p prelum-cli --features lua)"
        )
    if "unknown option" in output.lower() or "unrecognized" in output.lower():
        return f"Prelum CLI at {binary} does not accept `--lua`: {output.strip()[:120]}"
    return None


FILE_CONTENTS_BEGIN = re.compile(
    r"(?m)^[ \t]*\\begin\{filecontents(\*?)\}"
    r"(?:\[([^\]]*)\])?\{([^}\n]+)\}[^\n]*\n"
)
FILE_CONTENTS_END = re.compile(r"(?m)^[ \t]*\\end\{filecontents\*?\}[^\n]*(?:\n|$)")
_LEFTOVER_LOCK = threading.Lock()
_LEFTOVER_TABLES: dict = {}


def filecontents_blocks(text: str):
    """The `filecontents` bodies a test writes, in document order."""
    position = 0
    while True:
        begin = FILE_CONTENTS_BEGIN.search(text, position)
        if begin is None:
            return
        end = FILE_CONTENTS_END.search(text, begin.end())
        if end is None:
            return
        starred = begin.group(1) == "*"
        options = {
            item.strip()
            for item in (begin.group(2) or "").split(",")
            if item.strip()
        }
        yield (
            begin.group(3).strip(),
            text[begin.end():end.start()],
            bool(options & {"force", "overwrite"}),
            starred or "noheader" in options,
        )
        position = end.end()


def filecontents_leftovers(
    testdir: pathlib.Path,
    stem: str,
    dynamicfiles: tuple = (),
) -> list:
    """Files generated by earlier tests in the same l3build test directory.

    l3build cleans only `dynamicfiles` between tests, so a file written by a
    `filecontents` environment in an earlier (alphabetically) test survives
    and makes a later test's `filecontents` skip regeneration.  Reproduce
    that shared-directory state deterministically while keeping each case in
    its own work directory.
    """
    key = (str(testdir), tuple(dynamicfiles))
    with _LEFTOVER_LOCK:
        table = _LEFTOVER_TABLES.get(key)
        if table is None:
            stems = sorted(path.stem for path in testdir.glob("*.lvt"))
            index = {name: position for position, name in enumerate(stems)}
            created: dict = {}
            for position, name in enumerate(stems):
                try:
                    text = (testdir / f"{name}.lvt").read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError:
                    continue
                for target, body, overwrite, noheader in filecontents_blocks(text):
                    target = target.replace("\\jobname", name).replace('"', "").strip()
                    if "\\" in target or not target:
                        continue
                    # `\openout` adds `.tex` to a name whose file part has no
                    # period (tex.web:10374), so `{one two three}` lands in
                    # `one two three.tex`.
                    if "." not in target.rsplit("/", 1)[-1]:
                        target += ".tex"
                    if any(
                        fnmatch.fnmatch(target, pattern)
                        for pattern in dynamicfiles
                    ):
                        continue
                    history = created.setdefault(target, [])
                    if history and not overwrite:
                        continue
                    header = "" if noheader else (
                        f"%% LaTeX2e file `{target}'\n"
                        f"%% generated by the `filecontents' environment\n"
                        f"%% from source `{name}' on 2016/05/20.\n"
                        f"%%\n"
                    )
                    history.append((position, header + body))
            table = (index, created)
            _LEFTOVER_TABLES[key] = table
    index, created = table
    position = index.get(stem)
    if position is None:
        return []
    leftovers = []
    for target, history in sorted(created.items()):
        current = None
        for created_at, content in history:
            if created_at < position:
                current = content
            else:
                break
        if current is not None:
            leftovers.append((target, current))
    return leftovers


def prepare_test(
    work: pathlib.Path,
    stem: str,
    testdir: pathlib.Path,
    support: pathlib.Path,
    local_dir: pathlib.Path | None = None,
    dynamicfiles: tuple = (),
) -> None:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    if support.is_dir():
        for entry in sorted(support.iterdir()):
            if entry.is_file():
                shutil.copy2(entry, work / entry.name)
            elif entry.is_dir():
                shutil.copytree(entry, work / entry.name, dirs_exist_ok=True)
    for entry in sorted(testdir.glob(f"{stem}.*")):
        suffix = entry.name[len(stem):]
        if suffix == ".lvt" or suffix.endswith(".tlg"):
            continue
        if entry.is_file():
            shutil.copy2(entry, work / entry.name)
        elif entry.is_dir():
            shutil.copytree(entry, work / entry.name, dirs_exist_ok=True)
    # l3build copies the bundle's unpacked files into the test directory, so
    # a `\input{|kpsewhich ...}` command sees them in `.` (and `./name`).
    if local_dir is not None and local_dir.is_dir():
        for entry in sorted(local_dir.iterdir()):
            target = work / entry.name
            if entry.is_file() and not target.exists():
                try:
                    os.symlink(entry, target)
                except OSError:
                    shutil.copy2(entry, target)
    for target, content in filecontents_leftovers(testdir, stem, dynamicfiles):
        path = work / target
        if path.exists() or path.is_symlink():
            continue
        if path.parent != work:
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    shutil.copy2(testdir / f"{stem}.lvt", work / f"{stem}.lvt")
    # l3build runs a configuration in a directory named `test-<config>`, and
    # a test can refer to its own directory as `../test-<config>`.  Mirror
    # that name when the test actually uses it, so such a relative lookup
    # resolves in an isolated per-case directory too.
    config = work.parent.parent.name
    if config.startswith("config-"):
        alias_name = f"test-{config}"
        lvt = (work / f"{stem}.lvt").read_text(encoding="utf-8", errors="replace")
        if f"../{alias_name}" in lvt:
            alias = work.parent / alias_name
            if alias.is_symlink() or alias.exists():
                if alias.is_dir() and not alias.is_symlink():
                    shutil.rmtree(alias)
                else:
                    alias.unlink()
            alias.symlink_to(work, target_is_directory=True)


def compare_log(
    log_text: str,
    expected_path: pathlib.Path,
    work: pathlib.Path,
    paths: list[pathlib.Path],
    *,
    external_names: list | tuple | set | frozenset = (),
) -> tuple[bool, str]:
    if not expected_path.exists():
        return False, f"no expected transcript {expected_path.name}"
    expected = texref.extract_test_body(
        expected_path.read_text(encoding="utf-8", errors="replace")
    )
    if any(line.strip() == "START-TEST-LOG" for line in log_text.splitlines()):
        # A file the test wrote into its work directory is local even when a
        # package of the same name exists in an input tree; the run happens
        # before comparison, so the directory now tells the two apart.
        external = set(external_names)
        if work.is_dir():
            external -= {entry.name for entry in work.iterdir() if entry.is_file()}
        ours = texref.normalize_transcript(
            texref.extract_test_body(log_text),
            paths=paths,
            external_names=external,
        )
    else:
        ours = ""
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
    external_names: list | tuple | set | frozenset = (),
    local_dir: pathlib.Path | None = None,
    dynamicfiles: tuple = (),
) -> tuple[str, str | None]:
    ident, label, config, stem, engine = case
    work = tests_root / label / config / stem / engine
    prepare_test(work, stem, testdir, support, local_dir, dynamicfiles)
    personality = ENGINE_PERSONALITY[engine]
    log = work / f"{stem}.log"
    args = [
        f"{stem}.lvt",
        "-interaction=nonstopmode",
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
    if personality == "luatex":
        args = ["--personality", personality, "--lua", *args]
    elif personality != "pdftex":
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
    passed, reason = compare_log(
        log_text,
        expected,
        work,
        [work, *inputs],
        external_names=external_names,
    )
    if passed:
        return ident, None
    return ident, reason


def timeout_settings(args) -> tuple[float, float]:
    """(format build timeout, per-run timeout) with the legacy fallback."""
    build_timeout = (
        args.build_timeout if args.build_timeout is not None else args.timeout
    )
    run_timeout = (
        args.run_timeout if args.run_timeout is not None else args.timeout
    )
    return build_timeout, run_timeout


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
    # still sets an exact value; --build-timeout/--run-timeout bound the
    # format build and each test run separately for surveyed runs.
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--build-timeout", type=float, default=None)
    parser.add_argument("--run-timeout", type=float, default=None)
    parser.add_argument(
        "--pdflatex-format",
        choices=["auto", "on", "off"],
        default="auto",
        help="load pdftexconfig before latex.ltx for pdftex (default: auto for opt-in bundles)",
    )
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument(
        "--luatex",
        action="store_true",
        help="include luatex cases in mixed-engine configs (needs CLI --features lua)",
    )
    parser.add_argument(
        "--baseline",
        default=str(BASELINE),
        help="known-failure ledger (default: tools/latex-testfiles.baseline)",
    )
    parser.add_argument("--no-build-format", action="store_true")
    parser.add_argument(
        "--no-system-tex",
        action="store_true",
        help="do not ask kpsewhich for referenced packages",
    )
    args = parser.parse_args()
    for name in ("timeout", "build_timeout", "run_timeout"):
        value = getattr(args, name)
        if value is not None and value <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    build_timeout, run_timeout = timeout_settings(args)

    if not BASE.is_dir():
        return texref.skip(f"no LaTeX reference tree at {BASE}")

    bundle_names = args.bundle or list(DEFAULT_BUNDLES)
    pdflatex_format = use_pdflatex_format(args.pdflatex_format, bundle_names)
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
                    bundle_dir, config, label, include_luatex=args.luatex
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
                bool(settings.get("checksearch", False)),
                list(settings.get("checkdeps", [])),
                [str(item) for item in settings.get("dynamicfiles", [])],
            )
            for case in found:
                if wanted_files and case[3] not in wanted_files:
                    continue
                cases.append(case)
    if skipped_configs:
        notes.append(f"configs without testfiles skipped: {', '.join(sorted(skipped_configs))}")
    if skipped_engines:
        notes.append(f"engines skipped: {', '.join(sorted(skipped_engines))}")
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

    if any(ENGINE_PERSONALITY[engine] == "luatex" for _, _, _, _, engine in cases):
        reason = lua_feature_reason(binary, timeout=min(args.timeout, 30.0))
        if reason is not None:
            return texref.skip(reason)

    fonts = font_dirs(args.font_dir)
    if not fonts:
        return texref.skip("no TFM font tree found (install TeX Live fonts or pass --font-dir)")

    latex_dir = pathlib.Path(args.latex_dir).resolve()
    if not ensure_latex_dir(latex_dir):
        return texref.fail(f"latex-format did not produce latex.ltx in {latex_dir}")

    work = pathlib.Path(args.work).resolve()
    format_specs: list[tuple[str, bool]] = []
    for _, _, _, _, engine in cases:
        personality = ENGINE_PERSONALITY[engine]
        pdflatex = engine_uses_pdflatex(engine, pdflatex_format)
        if personality != "pdftex":
            pdflatex = False
        spec = (personality, pdflatex)
        if spec not in format_specs:
            format_specs.append(spec)
    # l3build overwrites the generated `fonttext.cfg` dump with the support
    # copy (plain OT1 for every engine) in every config except config-TU; the
    # Unicode config keeps the dump and the Unicode engines' TU/Latin Modern
    # defaults.
    tu_only = all(config == "config-TU" for _, _, config, _, _ in cases)
    base_inputs = latex_inputs(latex_dir, work, [SUPPORT], extra_first=not tu_only)
    formats = {}
    for personality, pdflatex in format_specs:
        fmt = format_path(work, personality, pdflatex=pdflatex)
        if args.no_build_format:
            # Reuse a matching-named format when it is present; the name
            # carries the personality, and a missing one is still built.
            if fmt.exists():
                formats[(personality, pdflatex)] = fmt
                continue
        elif format_is_current(
            fmt,
            personality,
            format_dependencies(
                latex_dir,
                work,
                personality,
                binary,
                pdflatex=pdflatex,
            ),
        ) and format_inputs_match(fmt, base_inputs):
            formats[(personality, pdflatex)] = fmt
            continue
        built, reason = build_format(
            binary,
            latex_dir,
            work,
            base_inputs,
            fonts,
            build_timeout,
            personality=personality,
            pdflatex=pdflatex,
        )
        if not built:
            return texref.fail(reason)
        formats[(personality, pdflatex)] = fmt

    system_dirs = {}
    kpse = None if args.no_system_tex else texref.resolve_reference(None, "kpsewhich")
    if kpse:
        referenced = {}
        wanted = set()
        for _, label, config, stem, _ in cases:
            key = (label, config, stem)
            if key in referenced:
                continue
            # l3build searches the system TeX tree only when the configuration
            # sets `checksearch` (l3build-check.lua `TEXINPUTS`); otherwise a
            # missing third-party package is expected to stay missing.
            if not config_info[(label, config)][4]:
                referenced[key] = []
                continue
            testdir = config_info[(label, config)][1]
            try:
                text = (testdir / f"{stem}.lvt").read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            names = referenced_files(text)
            referenced[key] = names
            wanted.update(names)
        location_cache: dict = {}
        locations = resolve_via_kpsewhich(wanted, kpse, location_cache)
        # LaTeX loads font definition files at font-selection time, so the
        # test file never names them.  kpathsea still finds the standard
        # Latin Modern encodings (e.g. omslmr.fd) in the system tree.
        font_def_locations = resolve_via_kpsewhich(["omslmr.fd"], kpse, location_cache)
        font_def_dirs = []
        for path in font_def_locations.values():
            if path is not None and path.parent not in font_def_dirs:
                font_def_dirs.append(path.parent)
        # LaTeX loads some dependencies dynamically (`\Gin@driver` selects
        # `pdftex.def`, which then requires `epstopdf-base`), so the `.lvt`
        # and its kpsewhich closure cannot name them.  A checksearch config
        # appends the whole kpathsea tree in l3build; scan the shared
        # reference tree as well so the packages those files name resolve.
        external_roots = sorted(
            (
                path
                for directory in latex_external_dirs()
                for path in directory.iterdir()
                if path.is_file()
            ),
            key=str,
        )
        for key, names in referenced.items():
            roots = [locations[name] for name in names if locations.get(name) is not None]
            if names:
                roots.extend(external_roots)
            dirs = resolve_dependency_dirs(roots, kpse, location_cache)
            for directory in font_def_dirs:
                if directory not in dirs:
                    dirs.append(directory)
            system_dirs[key] = dirs

    tests_root = work / "cases"
    jobs = []
    views = {}
    for ident, label, config, stem, engine in cases:
        (
            bundle_dir,
            testdir,
            support,
            checkruns,
            _checksearch,
            checkdeps,
            dynamicfiles,
        ) = config_info[(label, config)]
        input_latex = bundle_input_view(latex_dir, label, work, views)
        extra = [support, testdir, SUPPORT, bundle_dir]
        extra.extend(checkdeps)
        extra.extend(system_dirs.get((label, config, stem), []))
        inputs = latex_inputs(input_latex, work, extra)
        external_dirs = [*latex_external_dirs(), *system_dirs.get((label, config, stem), [])]
        external_names = external_file_names(
            external_dirs,
            [work, input_latex, support, testdir, SUPPORT, bundle_dir],
        )
        jobs.append(
            (
                ident,
                label,
                config,
                stem,
                engine,
                testdir,
                support,
                inputs,
                checkruns,
                external_names,
                input_latex,
                tuple(dynamicfiles),
            )
        )

    def run_job(job):
        (
            ident,
            label,
            config,
            stem,
            engine,
            testdir,
            support,
            inputs,
            checkruns,
            external_names,
            input_latex,
            dynamicfiles,
        ) = job
        personality = ENGINE_PERSONALITY[engine]
        fmt_key = (
            personality,
            engine_uses_pdflatex(engine, pdflatex_format)
            if personality == "pdftex"
            else False,
        )
        return run_case(
            (ident, label, config, stem, engine),
            binary=binary,
            fmt=formats[fmt_key],
            tests_root=tests_root,
            testdir=testdir,
            support=support,
            inputs=inputs,
            fonts=fonts,
            checkruns=checkruns,
            timeout=run_timeout,
            external_names=external_names,
            local_dir=input_latex,
            dynamicfiles=dynamicfiles,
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

    baseline_path = pathlib.Path(args.baseline)
    if args.record:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
    return texref.judge(
        "latex-testfiles",
        seen,
        failed,
        baseline_path,
        record=args.record,
        notes=notes,
    )


if __name__ == "__main__":
    sys.exit(main())
