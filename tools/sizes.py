#!/usr/bin/env python3
"""Report deterministic artifact sizes, dependency counts and baseline growth.

The default report covers the release CLI binary, per-crate wasm32 rlib
sizes (hardlinked copies deduplicated by inode), and the cargo dependency
graph counted through `cargo metadata --format-version 1 --locked
--all-features`.  `--check` compares wasm rlib sizes and dependency counts
against `tools/sizes-baseline.json`; `--baseline FILE` selects another
baseline and `--tolerance` sets the allowed growth fraction (default 5%).
Missing artifacts are reported as visible SKIP entries.

Usage:
    tools/sizes.py [--root DIR] [--binary PATH] [--wasm-dir PATH]
                   [--metadata FILE] [--check] [--baseline FILE]
                   [--tolerance FRACTION] [--json]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_BINARY = pathlib.Path("target/release/prelum")
DEFAULT_WASM_DIR = pathlib.Path("target/wasm32-unknown-unknown")
DEFAULT_BASELINE = pathlib.Path("tools/sizes-baseline.json")
METADATA_COMMAND = [
    "cargo",
    "metadata",
    "--format-version",
    "1",
    "--locked",
    "--all-features",
]
CARGO_HASH_SUFFIX = re.compile(r"-[0-9a-fA-F]{16}$")


def display_path(path: pathlib.Path, root: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def artifact_report(name: str, path: pathlib.Path, root: pathlib.Path) -> dict:
    present = path.is_file()
    return {
        "name": name,
        "path": display_path(path, root),
        "present": present,
        "bytes": path.stat().st_size if present else None,
    }


def wasm_crate_name(path: pathlib.Path) -> str:
    name = path.name
    if name.startswith("lib"):
        name = name[3:]
    if name.endswith(".rlib"):
        name = name[:-5]
    name = CARGO_HASH_SUFFIX.sub("", name)
    return name.replace("_", "-")


def wasm_rlib_report(wasm_dir: pathlib.Path, root: pathlib.Path) -> list[dict]:
    if not wasm_dir.is_dir():
        return []
    found = []
    seen = set()
    for path in sorted(wasm_dir.rglob("*.rlib")):
        if not path.is_file() or not path.name.startswith("lib"):
            continue
        stat = path.stat()
        identity = (
            (stat.st_dev, stat.st_ino)
            if stat.st_ino
            else path.resolve()
        )
        if identity in seen:
            continue
        seen.add(identity)
        found.append(
            {
                "crate": wasm_crate_name(path),
                "path": display_path(path, root),
                "bytes": stat.st_size,
            }
        )
    return sorted(found, key=lambda item: (item["crate"], item["path"]))


def wasm_rlib_by_crate(rlibs: list[dict]) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for item in rlibs:
        crate = item["crate"]
        sizes[crate] = sizes.get(crate, 0) + item["bytes"]
    return dict(sorted(sizes.items()))


def dependency_report(metadata: dict) -> dict:
    packages = metadata.get("packages", [])
    workspace_ids = set(metadata.get("workspace_members", []))
    ids = {package["id"] for package in packages}
    workspace = len(workspace_ids & ids)
    return {
        "total": len(ids),
        "workspace": workspace,
        "external": len(ids) - workspace,
    }


def read_json(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_metadata(path: pathlib.Path) -> dict:
    return read_json(path)


def load_metadata(root: pathlib.Path) -> dict:
    done = subprocess.run(
        METADATA_COMMAND,
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        message = (done.stderr or done.stdout).strip()
        raise RuntimeError(message or f"cargo metadata exited {done.returncode}")
    return json.loads(done.stdout)


def build_report(
    root: pathlib.Path,
    binary: pathlib.Path | None = None,
    wasm_dir: pathlib.Path | None = None,
    metadata: dict | None = None,
) -> dict:
    root = root.resolve()
    binary_path = binary if binary is not None else root / DEFAULT_BINARY
    if not binary_path.is_absolute():
        binary_path = root / binary_path
    wasm_path = wasm_dir if wasm_dir is not None else root / DEFAULT_WASM_DIR
    if not wasm_path.is_absolute():
        wasm_path = root / wasm_path
    if metadata is None:
        metadata = load_metadata(root)
    rlibs = wasm_rlib_report(wasm_path, root)
    by_crate = wasm_rlib_by_crate(rlibs)
    return {
        "artifacts": [artifact_report("prelum-cli-release", binary_path, root)],
        "wasm_rlibs": rlibs,
        "wasm_rlibs_by_crate": by_crate,
        "wasm_rlibs_total_bytes": sum(by_crate.values()),
        "dependencies": dependency_report(metadata),
    }


def baseline_snapshot(report: dict) -> dict:
    return {
        "schema": 1,
        "wasm_rlibs": dict(report.get("wasm_rlibs_by_crate", {})),
        "wasm_rlibs_total_bytes": report.get("wasm_rlibs_total_bytes", 0),
        "dependencies": dict(report.get("dependencies", {})),
    }


def format_tolerance(tolerance: float) -> str:
    return f"{tolerance * 100:g}%"


def growth_regression(
    name: str, before: int, after: int, tolerance: float
) -> str | None:
    if before < 0 or after < 0:
        raise ValueError("sizes must be non-negative")
    if after <= before:
        return None
    if before == 0:
        return f"{name}: {before} -> {after} (unbounded, tolerance {format_tolerance(tolerance)})"
    growth = (after - before) / before
    if growth <= tolerance:
        return None
    return (
        f"{name}: {before} -> {after} ({growth:+.1%}, "
        f"tolerance {format_tolerance(tolerance)})"
    )


def compare_report(report: dict, baseline: dict, tolerance: float = 0.05) -> dict:
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")
    regressions: list[str] = []
    skips: list[str] = []
    checked = 0

    baseline_rlibs = baseline.get("wasm_rlibs")
    current_rlibs = report.get("wasm_rlibs_by_crate", {})
    if not isinstance(baseline_rlibs, dict):
        skips.append("wasm rlibs: missing from baseline")
    else:
        for crate in sorted(baseline_rlibs):
            before = baseline_rlibs[crate]
            if crate not in current_rlibs:
                skips.append(
                    f"wasm rlib {crate}: missing (baseline {before} bytes)"
                )
                continue
            after = current_rlibs[crate]
            checked += 1
            problem = growth_regression(
                f"wasm rlib {crate}", before, after, tolerance
            )
            if problem is not None:
                regressions.append(problem)
        for crate in sorted(current_rlibs):
            if crate not in baseline_rlibs:
                skips.append(
                    f"wasm rlib {crate}: not in baseline "
                    f"({current_rlibs[crate]} bytes)"
                )

    baseline_total = baseline.get("wasm_rlibs_total_bytes")
    current_total = report.get("wasm_rlibs_total_bytes")
    if not isinstance(baseline_total, int) or isinstance(baseline_total, bool):
        skips.append("wasm rlibs total: missing from baseline")
    elif not current_rlibs:
        skips.append(
            f"wasm rlibs total: missing (baseline {baseline_total} bytes)"
        )
    elif not isinstance(current_total, int) or isinstance(current_total, bool):
        skips.append(
            f"wasm rlibs total: missing (baseline {baseline_total} bytes)"
        )
    else:
        checked += 1
        problem = growth_regression(
            "wasm rlibs total", baseline_total, current_total, tolerance
        )
        if problem is not None:
            regressions.append(problem)

    baseline_deps = baseline.get("dependencies")
    current_deps = report.get("dependencies", {})
    if not isinstance(baseline_deps, dict):
        skips.append("dependencies: missing from baseline")
    else:
        for key in sorted(baseline_deps):
            before = baseline_deps[key]
            if key not in current_deps or current_deps[key] is None:
                skips.append(f"dependency {key}: missing (baseline {before})")
                continue
            after = current_deps[key]
            checked += 1
            problem = growth_regression(
                f"dependency {key}", before, after, tolerance
            )
            if problem is not None:
                regressions.append(problem)

    return {
        "ok": not regressions,
        "tolerance": tolerance,
        "checked": checked,
        "regressions": regressions,
        "skips": skips,
    }


def format_text(report: dict) -> str:
    lines = []
    for artifact in report["artifacts"]:
        if artifact["present"]:
            lines.append(
                f"{artifact['name']}: {artifact['bytes']} bytes ({artifact['path']})"
            )
        else:
            lines.append(f"{artifact['name']}: missing ({artifact['path']})")
    rlibs = report["wasm_rlibs"]
    if rlibs:
        lines.append(
            f"wasm rlibs: {len(rlibs)} files, "
            f"{report['wasm_rlibs_total_bytes']} bytes"
        )
        for item in rlibs:
            lines.append(
                f"  {item['crate']}: {item['bytes']} bytes ({item['path']})"
            )
    else:
        lines.append("wasm rlibs: none")
    deps = report["dependencies"]
    lines.append(
        f"dependencies: {deps['total']} total "
        f"({deps['workspace']} workspace, {deps['external']} external)"
    )
    comparison = report.get("baseline_check")
    if comparison:
        lines.append(
            f"baseline: {comparison['baseline']} "
            f"(tolerance {format_tolerance(comparison['tolerance'])})"
        )
        for skip in comparison["skips"]:
            lines.append(f"SKIP {skip}")
        for regression in comparison["regressions"]:
            lines.append(f"REGRESSION {regression}")
        if comparison["regressions"]:
            lines.append(
                f"baseline check: FAILED "
                f"({len(comparison['regressions'])} regressions, "
                f"{len(comparison['skips'])} skipped)"
            )
        else:
            lines.append(
                f"baseline check: ok "
                f"({comparison['checked']} checks, "
                f"{len(comparison['skips'])} skipped)"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--binary", type=pathlib.Path)
    parser.add_argument("--wasm-dir", type=pathlib.Path)
    parser.add_argument(
        "--metadata",
        type=pathlib.Path,
        help="read cargo metadata JSON from FILE instead of running cargo",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare with tools/sizes-baseline.json",
    )
    parser.add_argument(
        "--baseline",
        type=pathlib.Path,
        help="compare with baseline JSON FILE (implies --check)",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.05,
        help="allowed growth fraction when checking a baseline (default 0.05)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    if args.tolerance < 0:
        parser.error("--tolerance must be non-negative")
    root = args.root.resolve()
    try:
        metadata = read_metadata(args.metadata) if args.metadata is not None else None
        report = build_report(root, args.binary, args.wasm_dir, metadata)
        if args.check or args.baseline is not None:
            baseline_path = (
                args.baseline
                if args.baseline is not None
                else root / DEFAULT_BASELINE
            )
            baseline = read_json(baseline_path)
            comparison = compare_report(report, baseline, args.tolerance)
            comparison["baseline"] = display_path(baseline_path, root)
            report["baseline_check"] = comparison
    except (OSError, RuntimeError, json.JSONDecodeError, ValueError) as error:
        print(f"sizes: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        sys.stdout.write(format_text(report))
    comparison = report.get("baseline_check")
    if comparison and comparison["regressions"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
