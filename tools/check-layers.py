#!/usr/bin/env python3
"""Check the crate graph against the layers it is meant to follow.

Each crate may depend only on the crates listed for it.  The list is the
architecture: a new edge is a deliberate decision, not something a `cargo add`
should be able to introduce quietly.

The rule that matters most is the one around `prelum-math`: it may be pulled
out and used beside a Markdown renderer, so it uses the base libraries and
never the engine.  The edge to `prelum-par` is allowed only through the
`text-mode` feature.

Usage: tools/check-layers.py [crates-dir]
"""

import pathlib
import sys
import tomllib

# crate -> the crates it may depend on.
ALLOWED = {
    "prelum-input": set(),
    "prelum-macros": set(),
    "prelum-hyphen": set(),
    "prelum-type1": set(),
    # The PostScript subset pgf's dvips driver writes; it parses and hands
    # back a scene fragment, and depends on nothing.
    "micro-gs": set(),
    "prelum-font-tfm": set(),
    "prelum-webmap": set(),
    # L2 metrics: the trait over a font's metrics, implemented by the TFM and
    # the OpenType reader.  A font is a file plus a shape, and the layer that
    # names one must not depend on the layer that lays anything out.
    "prelum-font": {"prelum-font-tfm"},
    "prelum-font-otf": {"prelum-type1", "prelum-font"},
    # L3: native words set by the shaper, over the OpenType reader.
    "prelum-shape": {"prelum-box", "prelum-font", "prelum-font-otf"},
    "prelum-box": {"prelum-input"},
    "prelum-par": {"prelum-box", "prelum-input", "prelum-font-tfm", "prelum-hyphen"},
    # The standalone math crate: the base libraries, and the line breaker only
    # behind `text-mode`.
    "prelum-math": {
        "prelum-box",
        "prelum-input",
        "prelum-font",
        "prelum-font-tfm",
        "prelum-par",
    },
    "prelum-scene": {"prelum-box", "prelum-input"},
    "prelum-dvi": {"prelum-box"},
    "prelum-woff2": {"prelum-type1"},

    "prelum-expand": {
        "prelum-input",
        "prelum-macros",
        "prelum-font-tfm",
        "prelum-font",
        "prelum-font-otf",
        "prelum-shape",
        "prelum-box",
        "prelum-hyphen",
        "prelum-par",
        "prelum-math",
    },
    "prelum-svg": {
        "prelum-box",
        "prelum-input",
        "prelum-scene",
        "prelum-type1",
        "prelum-woff2",
    },
    # The PDF writer: a scene plus font programs in, PDF bytes out.
    "prelum-pdf": {
        "prelum-scene",
        "prelum-type1",
    },
    "prelum-format": {
        "prelum-box",
        "prelum-expand",
        "prelum-font-tfm",
        "prelum-font",
        "prelum-font-otf",
        "prelum-hyphen",
        "prelum-input",
    },
    # The Lua interpreter: nothing of ours, and `mlua` only where a C
    # library can be linked.  It is a leaf, so nothing in the engine can
    # grow a dependency on Lua without an edge here.
    "prelum-lua": set(),
    "prelum-cli": {
        "prelum-box",
        "prelum-dvi",
        "prelum-expand",
        "prelum-font-otf",
        "prelum-font-tfm",
        "prelum-format",
        "prelum-input",
        "prelum-lua",
        "prelum-math",
        "prelum-pdf",
        "prelum-scene",
        "prelum-svg",
        "prelum-type1",
    },
}

# Features whose dependencies are allowed even though the list above does not
# name them.
FEATURE_EDGES = {
    ("prelum-math", "prelum-par"): "text-mode",
    # The interpreter is optional in the CLI, as it is in the crate.
    ("prelum-cli", "prelum-lua"): "lua",
    # The PDF writer is an opt-in output backend in the CLI.
    ("prelum-cli", "prelum-pdf"): "pdf",
}


def manifest_deps(manifest):
    """(crate, feature that enables it) for every prelum dependency."""
    with manifest.open("rb") as f:
        data = tomllib.load(f)

    optional = {
        name: spec.get("optional", False) if isinstance(spec, dict) else False
        for name, spec in data.get("dependencies", {}).items()
    }
    enabled_by = {}
    for feature, entries in data.get("features", {}).items():
        for entry in entries:
            name = entry.split("/")[0].split("?")[0].strip()
            name = name.removeprefix("dep:")
            if name.startswith("prelum-"):
                enabled_by.setdefault(name, feature)

    out = []
    for name, spec in data.get("dependencies", {}).items():
        if name.startswith("prelum-"):
            out.append((name, enabled_by.get(name) if optional.get(name) else None))
    # Dev- and build-dependencies are not checked: a test may use the engine
    # without the crate it tests depending on it.
    return out


def main() -> int:
    crates = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "crates")
    problems = []
    for manifest in sorted(crates.glob("*/Cargo.toml")):
        with manifest.open("rb") as f:
            name = tomllib.load(f)["package"]["name"]
        if name not in ALLOWED:
            problems.append(f"{name}: not in the layer table")
            continue
        for dependency, feature in manifest_deps(manifest):
            if dependency in ALLOWED[name]:
                wanted = FEATURE_EDGES.get((name, dependency))
                if wanted is not None and feature != wanted:
                    problems.append(
                        f"{name} -> {dependency}: only allowed behind "
                        f"`{wanted}`, found behind {feature or 'no feature'}"
                    )
                continue
            problems.append(f"{name} must not depend on {dependency}")
    for problem in problems:
        print(f"bad: {problem}")
    print(f"{len(problems)} layer problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
