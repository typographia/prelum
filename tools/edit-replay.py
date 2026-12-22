#!/usr/bin/env python3
"""Replay scripted document edits and compare cold and warm builds."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA = "edit-replay/v1"
DEFAULT_FONTS = [
    pathlib.Path("/usr/share/texlive/texmf-dist/fonts/tfm/public/cm"),
    pathlib.Path("/usr/share/texlive/texmf-dist/fonts/type1/public/amsfonts/cm"),
]
TARGETS = ("dvi", "svg")
RUN_COMPARE_FIELDS = (
    ("output_sha256", "output sha256"),
    ("output_size", "output size"),
    ("log_sha256", "log sha256"),
    ("log_size", "log size"),
    ("returncode", "return code"),
)
DEFAULT_PARAGRAPHS = (
    "The first paragraph introduces the incremental edit replay document.",
    "The second paragraph remains stable through the early edit history.",
    "The third paragraph receives an inserted sentence during the replay.",
    "The fourth paragraph closes the document before the final end marker.",
)


class EditReplayError(Exception):
    pass


def read_utf8(path: pathlib.Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_utf8(path: pathlib.Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _clip(text: str, limit: int = 60) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def _quoted(text: str, limit: int = 60) -> str:
    return _clip(repr(text), limit)


def describe_edit(edit: dict) -> str:
    if edit.get("description"):
        return edit["description"]
    op = edit["op"]
    if op == "replace":
        return f"replace {_quoted(edit['old'])} with {_quoted(edit['new'])}"
    if op == "delete":
        return f"delete {_quoted(edit['text'])}"
    if op == "insert":
        text = edit["text"]
        if "before" in edit:
            return f"insert {len(text)} chars before {_quoted(edit['before'])}"
        if "after" in edit:
            return f"insert {len(text)} chars after {_quoted(edit['after'])}"
        at = edit["at"]
        if at == "end":
            return f"insert {len(text)} chars at end"
        return f"insert {len(text)} chars at offset {at}"
    return f"{op} edit"


def _check_keys(raw: dict, allowed: set[str], op: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise EditReplayError(
            f"{op} edit has unknown field(s): {', '.join(unknown)}"
        )


def _description(raw: dict) -> str | None:
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        raise EditReplayError("edit description must be a string")
    return description


def _string(raw: dict, key: str, op: str, allow_empty: bool = False) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise EditReplayError(f"{op} edit needs string field {key!r}")
    if not allow_empty and value == "":
        raise EditReplayError(f"{op} edit field {key!r} must not be empty")
    return value


def parse_edit_spec(spec: str) -> dict:
    if not isinstance(spec, str):
        raise EditReplayError("edit spec must be a string")
    separator = spec.find("::")
    if separator < 0:
        raise EditReplayError(f"edit spec {spec!r} has no '::' separator")
    old = spec[:separator]
    new = spec[separator + 2 :]
    if old == "":
        if new == "":
            raise EditReplayError("edit spec '::' has neither search nor replacement text")
        return normalize_edit({"op": "insert", "text": new, "at": "end"})
    if new == "":
        return normalize_edit({"op": "delete", "text": old})
    return normalize_edit({"op": "replace", "old": old, "new": new})


def normalize_edit(raw) -> dict:
    if isinstance(raw, str):
        return parse_edit_spec(raw)
    if not isinstance(raw, dict):
        raise EditReplayError("edit must be a string or a JSON object")
    if "op" not in raw:
        copied = dict(raw)
        if "old" in copied:
            copied["op"] = "replace" if "new" in copied else "delete"
        elif "text" in copied and any(
            key in copied for key in ("before", "after", "at", "append")
        ):
            copied["op"] = "insert"
        elif "delete" in copied:
            copied["op"] = "delete"
        else:
            raise EditReplayError("edit object needs an 'op' field")
        raw = copied
    op = raw.get("op")
    if not isinstance(op, str):
        raise EditReplayError("edit 'op' must be a string")
    description = _description(raw)
    if op == "replace":
        _check_keys(raw, {"op", "old", "new", "description"}, op)
        old = _string(raw, "old", op)
        new = _string(raw, "new", op, allow_empty=True)
        normalized = {"op": "replace", "old": old, "new": new}
    elif op == "delete":
        if "delete" in raw:
            _check_keys(raw, {"op", "delete", "description"}, op)
            text = _string(raw, "delete", op)
        else:
            _check_keys(raw, {"op", "old", "text", "description"}, op)
            if "text" in raw and "old" in raw:
                raise EditReplayError(
                    "delete edit may use only one of 'old' and 'text'"
                )
            if "text" in raw:
                text = _string(raw, "text", op)
            else:
                text = _string(raw, "old", op)
        normalized = {"op": "delete", "text": text}
    elif op == "insert":
        _check_keys(
            raw,
            {"op", "text", "before", "after", "at", "append", "description"},
            op,
        )
        text = _string(raw, "text", op)
        anchors = [
            key for key in ("before", "after", "at", "append") if key in raw
        ]
        if len(anchors) != 1:
            raise EditReplayError(
                "insert edit needs exactly one of 'before', 'after', 'at' or 'append'"
            )
        anchor = anchors[0]
        normalized = {"op": "insert", "text": text}
        if anchor == "before":
            normalized["before"] = _string(raw, "before", op)
        elif anchor == "after":
            normalized["after"] = _string(raw, "after", op)
        elif anchor == "append":
            if raw["append"] is not True:
                raise EditReplayError("insert edit field 'append' must be true")
            normalized["at"] = "end"
        else:
            at = raw["at"]
            if at == "end":
                normalized["at"] = "end"
            elif isinstance(at, bool) or not isinstance(at, int):
                raise EditReplayError(
                    "insert edit field 'at' must be an integer offset or 'end'"
                )
            elif at < 0:
                raise EditReplayError("insert edit field 'at' must not be negative")
            else:
                normalized["at"] = at
    else:
        raise EditReplayError(f"unknown edit operation: {op}")
    normalized["description"] = (
        description if description is not None else describe_edit(normalized)
    )
    return normalized


def load_edits_file(path) -> list[dict]:
    file_path = pathlib.Path(path)
    try:
        data = json.loads(read_utf8(file_path))
    except OSError as exc:
        raise EditReplayError(f"cannot read edits file {file_path}: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EditReplayError(f"invalid edits file {file_path}: {exc}") from exc
    if isinstance(data, dict) and "edits" in data:
        entries = data["edits"]
        if not isinstance(entries, list):
            raise EditReplayError(f"edits file {file_path}: 'edits' must be a list")
    elif isinstance(data, list):
        entries = data
    elif isinstance(data, dict):
        entries = [data]
    else:
        raise EditReplayError(f"edits file {file_path}: expected a list or object")
    return [normalize_edit(entry) for entry in entries]


def _find(text: str, needle: str, op: str) -> int:
    index = text.find(needle)
    if index < 0:
        raise EditReplayError(f"{op}: text not found: {_quoted(needle)}")
    return index


def _apply_normalized(text: str, edit: dict) -> str:
    op = edit["op"]
    if op == "replace":
        index = _find(text, edit["old"], op)
        return text[:index] + edit["new"] + text[index + len(edit["old"]) :]
    if op == "delete":
        index = _find(text, edit["text"], op)
        return text[:index] + text[index + len(edit["text"]) :]
    if op == "insert":
        if "before" in edit:
            index = _find(text, edit["before"], op)
            return text[:index] + edit["text"] + text[index:]
        if "after" in edit:
            index = _find(text, edit["after"], op)
            end = index + len(edit["after"])
            return text[:end] + edit["text"] + text[end:]
        at = edit["at"]
        if at == "end":
            index = len(text)
        else:
            index = at
            if index < 0 or index > len(text):
                raise EditReplayError(
                    f"insert offset {index} is outside 0..{len(text)}"
                )
        return text[:index] + edit["text"] + text[index:]
    raise EditReplayError(f"unknown edit operation: {op}")


def apply_edit(text: str, edit) -> str:
    return _apply_normalized(text, normalize_edit(edit))


def apply_edits(text: str, edits) -> tuple[str, list[dict]]:
    result = text
    normalized = []
    for raw in edits:
        edit = normalize_edit(raw)
        result = _apply_normalized(result, edit)
        normalized.append(edit)
    return result, normalized


def generate_default_document() -> str:
    lines = [
        r"\font\tenrm=cmr10 at 10pt",
        r"\tenrm\baselineskip=12pt\parindent=0pt\hsize=300pt",
    ]
    lines.extend(paragraph + r"\par" for paragraph in DEFAULT_PARAGRAPHS)
    lines.append(r"\end")
    return "\n".join(lines) + "\n"


def default_history() -> list[dict]:
    return [
        normalize_edit(
            {
                "op": "replace",
                "old": "introduces the incremental edit replay document.",
                "new": "introduces the warm/cold edit replay document.",
                "description": "replace first paragraph wording",
            }
        ),
        normalize_edit(
            {
                "op": "insert",
                "text": "An inserted paragraph sits between the second and third.\\par\n",
                "before": "The third paragraph receives an inserted sentence during the replay.\\par\n",
                "description": "insert a paragraph before the third",
            }
        ),
        normalize_edit(
            {
                "op": "delete",
                "text": " during the replay",
                "description": "shorten the third paragraph",
            }
        ),
    ]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str | None:
    file_path = pathlib.Path(path)
    if not file_path.is_file():
        return None
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def artifact(path) -> dict:
    file_path = pathlib.Path(path)
    exists = file_path.is_file()
    return {
        "sha256": sha256_file(file_path) if exists else None,
        "size": file_path.stat().st_size if exists else None,
        "exists": exists,
    }


def make_run_result(
    returncode: int | None,
    elapsed_s: float,
    output_path,
    log_path,
    stdout: bytes,
    stderr: bytes,
    timed_out: bool = False,
    error: str | None = None,
) -> dict:
    output = artifact(output_path)
    log = artifact(log_path)
    return {
        "output_sha256": output["sha256"],
        "output_size": output["size"],
        "output_exists": output["exists"],
        "log_sha256": log["sha256"],
        "log_size": log["size"],
        "log_exists": log["exists"],
        "returncode": returncode,
        "stdout_sha256": sha256_bytes(stdout),
        "stdout_size": len(stdout),
        "stderr_sha256": sha256_bytes(stderr),
        "stderr_size": len(stderr),
        "stderr_tail": stderr.decode("utf-8", errors="replace")[-400:],
        "elapsed_s": round(elapsed_s, 6),
        "timed_out": bool(timed_out),
        "error": error,
    }


def run_cli(
    command: list[str],
    cwd: pathlib.Path,
    timeout: float,
    output_path: pathlib.Path,
    log_path: pathlib.Path,
) -> dict:
    start = time.perf_counter()
    stdout = b""
    stderr = b""
    returncode = None
    timed_out = False
    error = None
    try:
        done = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        returncode = done.returncode
        stdout = done.stdout or b""
        stderr = done.stderr or b""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        error = f"timed out after {timeout} seconds"
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""
    except OSError as exc:
        error = f"could not execute CLI: {exc}"
    elapsed = time.perf_counter() - start
    return make_run_result(
        returncode,
        elapsed,
        output_path,
        log_path,
        stdout,
        stderr,
        timed_out,
        error,
    )


def compare_runs(first: dict, second: dict) -> tuple[bool, list[str]]:
    differences = []
    for key, label in RUN_COMPARE_FIELDS:
        left = first.get(key)
        right = second.get(key)
        if left != right:
            differences.append(f"{label}: {left!r} != {right!r}")
    return (not differences), differences


def runs_equal(first: dict, second: dict) -> bool:
    equal, _ = compare_runs(first, second)
    return equal


def evaluate_run(run: dict, label: str) -> list[str]:
    errors = []
    if run.get("timed_out"):
        errors.append(f"{label} timed out")
    if run.get("error"):
        errors.append(f"{label}: {run['error']}")
    if run.get("returncode") != 0:
        detail = ""
        lines = [
            line.strip()
            for line in run.get("stderr_tail", "").splitlines()
            if line.strip()
        ]
        if lines:
            detail = f": {_clip(lines[-1], 160)}"
        errors.append(f"{label} return code {run.get('returncode')}{detail}")
    if not run.get("output_exists"):
        errors.append(f"{label} output missing")
    if not run.get("log_exists"):
        errors.append(f"{label} log missing")
    return errors


def make_state_report(
    index: int,
    edit_description: str,
    operation: dict | None,
    cold: dict,
    warm: dict | None = None,
) -> dict:
    errors = evaluate_run(cold, "cold")
    equal = None
    if warm is not None:
        errors.extend(evaluate_run(warm, "warm"))
        equal, differences = compare_runs(cold, warm)
        if not equal:
            errors.append("warm differs from cold: " + "; ".join(differences))
    return {
        "index": index,
        "edit": edit_description,
        "operation": operation,
        "cold": cold,
        "warm": warm,
        "cold_sha256": cold.get("output_sha256"),
        "cold_size": cold.get("output_size"),
        "cold_log_sha256": cold.get("log_sha256"),
        "cold_log_size": cold.get("log_size"),
        "cold_returncode": cold.get("returncode"),
        "cold_elapsed_s": cold.get("elapsed_s"),
        "warm_sha256": warm.get("output_sha256") if warm is not None else None,
        "warm_size": warm.get("output_size") if warm is not None else None,
        "warm_log_sha256": warm.get("log_sha256") if warm is not None else None,
        "warm_log_size": warm.get("log_size") if warm is not None else None,
        "warm_returncode": warm.get("returncode") if warm is not None else None,
        "warm_elapsed_s": warm.get("elapsed_s") if warm is not None else None,
        "equal": equal,
        "ok": not errors,
        "error": "; ".join(errors) if errors else None,
    }


def make_check_final(final_state: dict, fresh: dict) -> dict:
    errors = evaluate_run(fresh, "fresh cold")
    cold_equal, cold_differences = compare_runs(final_state["cold"], fresh)
    if not cold_equal:
        errors.append(
            "fresh cold differs from final cold: " + "; ".join(cold_differences)
        )
    warm_equal = None
    warm_differences: list[str] = []
    if final_state.get("warm") is not None:
        warm_equal, warm_differences = compare_runs(final_state["warm"], fresh)
        if not warm_equal:
            errors.append(
                "fresh cold differs from final warm: " + "; ".join(warm_differences)
            )
    equal = cold_equal and (warm_equal if warm_equal is not None else True)
    return {
        "requested": True,
        "equal": equal,
        "ok": not errors,
        "cold_equal": cold_equal,
        "warm_equal": warm_equal,
        "fresh": fresh,
        "cold_differences": cold_differences,
        "warm_differences": warm_differences,
        "error": "; ".join(errors) if errors else None,
    }


def build_report(
    cli,
    document: str,
    generated_document: bool,
    target: str,
    warm_used: bool,
    cold_args: list[str],
    warm_args: list[str],
    edits: list[dict],
    states: list[dict],
    check_final: dict | None,
) -> dict:
    failures = []
    if not states:
        failures.append("no states run")
    for state in states:
        if not state.get("ok"):
            failures.append(
                f"state {state.get('index')}: {state.get('error') or 'failed'}"
            )
    if check_final is not None and not check_final.get("ok"):
        failures.append(f"check-final: {check_final.get('error') or 'failed'}")
    ok = not failures
    return {
        "schema": SCHEMA,
        "cli": str(cli),
        "document": document,
        "generated_document": bool(generated_document),
        "target": target,
        "warm_used": bool(warm_used),
        "cold_args": list(cold_args),
        "warm_args": list(warm_args),
        "edits": edits,
        "states": states,
        "check_final": check_final,
        "ok": ok,
        "failure": "; ".join(failures) if failures else None,
    }


def parse_extra_args(specs: list[str] | None) -> list[str]:
    tokens: list[str] = []
    if specs is None:
        return tokens
    for spec in specs:
        try:
            tokens.extend(shlex.split(spec))
        except ValueError as exc:
            raise EditReplayError(
                f"invalid extra arguments {spec!r}: {exc}"
            ) from exc
    return tokens


def expand_extra_args(tokens: list[str], values: dict[str, str]) -> list[str]:
    expanded = []
    for token in tokens:
        result = token
        for key, value in values.items():
            result = result.replace("{" + key + "}", value)
        expanded.append(result)
    return expanded


def reset_dir(path: pathlib.Path) -> pathlib.Path:
    if path.exists() or path.is_symlink():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    path.mkdir(parents=True, exist_ok=True)
    return path


def prepare_workdir(
    directory: pathlib.Path, doc_name: str, text: str
) -> pathlib.Path:
    reset_dir(directory)
    doc_path = directory / doc_name
    write_utf8(doc_path, text)
    return doc_path


def cli_path(given: str | None = None) -> pathlib.Path:
    if given:
        return pathlib.Path(given).resolve()
    exe = ROOT / "target" / "release" / (
        "prelum.exe" if sys.platform == "win32" else "prelum"
    )
    if not exe.exists():
        subprocess.run(
            ["cargo", "build", "--release", "-p", "prelum-cli", "--features", "lua"],
            cwd=ROOT,
            check=True,
        )
    return exe


def run_build(
    binary: pathlib.Path,
    source_dir: pathlib.Path,
    doc_name: str,
    target: str,
    fonts: list[pathlib.Path],
    inputs: list[pathlib.Path],
    outlines: bool,
    extra_tokens: list[str],
    timeout: float,
    placeholders: dict[str, str],
    output_dir: pathlib.Path,
    output_name: str,
    log_name: str,
    clear_output: bool,
) -> dict:
    output_path = output_dir / output_name
    log_path = output_dir / log_name
    if clear_output:
        output_path.unlink(missing_ok=True)
        log_path.unlink(missing_ok=True)
    expanded = expand_extra_args(extra_tokens, placeholders)
    command = [
        str(binary),
        doc_name,
        "-T",
        target,
        "-o",
        str(output_path),
        "--output-directory",
        str(output_dir),
    ]
    if outlines:
        command.append("--outlines")
    for directory in fonts:
        command += ["--font-dir", str(directory)]
    for directory in inputs:
        command += ["--input-dir", str(directory)]
    command.extend(expanded)
    return run_cli(command, source_dir, timeout, output_path, log_path)


def format_summary(report: dict) -> str:
    lines = []
    mode = "cold+warm" if report["warm_used"] else "cold"
    lines.append(
        f"edit-replay: {len(report['states'])} states, "
        f"target={report['target']}, mode={mode}"
    )
    for state in report["states"]:
        status = "ok" if state["ok"] else "FAIL"
        cold = (
            f"cold {state['cold_size'] if state['cold_size'] is not None else '-'}B "
            f"sha={(state['cold_sha256'] or '-')[:12]} "
            f"rc={state['cold_returncode']} "
            f"{state['cold_elapsed_s'] * 1000:.1f}ms"
        )
        if report["warm_used"]:
            warm = (
                f"warm {state['warm_size'] if state['warm_size'] is not None else '-'}B "
                f"sha={(state['warm_sha256'] or '-')[:12]} "
                f"rc={state['warm_returncode']} "
                f"{(state['warm_elapsed_s'] or 0.0) * 1000:.1f}ms"
            )
            equal = "equal" if state["equal"] else "DIFF"
            line = (
                f"[{state['index']}] {status} {state['edit']} | "
                f"{cold} | {warm} | {equal}"
            )
        else:
            line = f"[{state['index']}] {status} {state['edit']} | {cold}"
        lines.append(line)
        if state["error"]:
            lines.append(f"    error: {state['error']}")
    check = report.get("check_final")
    if check is not None:
        status = "ok" if check["ok"] else "FAIL"
        lines.append(
            f"check-final: {status} cold_equal={check['cold_equal']} "
            f"warm_equal={check['warm_equal']}"
        )
        if check.get("error"):
            lines.append(f"    error: {check['error']}")
    lines.append(f"edit-replay: {'PASS' if report['ok'] else 'FAIL'}")
    if report.get("failure") and not report["ok"]:
        lines.append(f"failure: {report['failure']}")
    return "\n".join(lines)


class _CollectEdits(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        items = getattr(namespace, "edit_items", None)
        if items is None:
            items = []
            setattr(namespace, "edit_items", items)
        kind = "file" if (option_string or "").startswith("--edits") else "spec"
        items.append((kind, values))


def preprocess_argv(argv: list[str]) -> list[str]:
    output = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if (
            arg in ("--edit", "--edits", "--warm-args", "--cold-args")
            and index + 1 < len(argv)
        ):
            output.append(f"{arg}={argv[index + 1]}")
            index += 2
        else:
            output.append(arg)
            index += 1
    return output


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replay scripted document edits and compare cold and warm builds.",
        epilog=(
            "Edit syntax:\n"
            "  --edit OLD::NEW   replace the first OLD with NEW\n"
            "  --edit OLD::      delete the first OLD\n"
            "  --edit ::NEW      append NEW\n"
            "  --edits FILE      JSON list of edits (strings or objects)\n"
            "\n"
            "JSON edit object forms:\n"
            '  {"op":"replace","old":"...","new":"..."}\n'
            '  {"op":"delete","text":"..."}\n'
            '  {"op":"insert","text":"...","before":"..."}\n'
            '  {"op":"insert","text":"...","after":"..."}\n'
            '  {"op":"insert","text":"...","at":12}\n'
            '  {"op":"insert","text":"...","at":"end"}\n'
            '  {"op":"insert","text":"...","append":true}\n'
            'Optional "description" field labels an edit.\n'
            "\n"
            "Placeholders in --cold-args/--warm-args tokens:\n"
            "  {work}, {src}, {cold}, {warm}, {cache}\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--cli",
        metavar="PATH",
        help="prelum binary (default: target/release/prelum, built if missing)",
    )
    parser.add_argument(
        "--doc",
        metavar="FILE",
        help="document to edit (default: generated plain TeX document)",
    )
    parser.add_argument(
        "--edit",
        metavar="OLD::NEW",
        action=_CollectEdits,
        default=None,
        help="scripted edit, repeatable",
    )
    parser.add_argument(
        "--edits",
        metavar="FILE",
        action=_CollectEdits,
        default=None,
        help="JSON edits file, repeatable",
    )
    parser.add_argument(
        "--target",
        choices=TARGETS,
        default="dvi",
        help="output target (default: dvi)",
    )
    parser.add_argument("--json", metavar="FILE", help="write JSON report to FILE")
    parser.add_argument(
        "--work",
        metavar="DIR",
        help="keep work artifacts under DIR (default: temporary directory)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="timeout per CLI run in seconds (default: 600)",
    )
    parser.add_argument(
        "--cold-args",
        metavar="ARGS",
        action="append",
        default=None,
        help="extra args appended to cold runs (shell-quoted string, repeatable)",
    )
    parser.add_argument(
        "--warm-args",
        metavar="ARGS",
        action="append",
        default=None,
        help="extra args appended to warm runs; enables warm mode (repeatable)",
    )
    parser.add_argument(
        "--warm",
        action="store_true",
        help="enable warm/cold comparison without extra warm args",
    )
    parser.add_argument(
        "--check-final",
        action="store_true",
        help="compare final state against a fresh cold build",
    )
    parser.add_argument(
        "--font-dir",
        action="append",
        type=pathlib.Path,
        default=[],
        metavar="DIR",
        help="font directory passed to the CLI (repeatable)",
    )
    parser.add_argument(
        "--input-dir",
        action="append",
        type=pathlib.Path,
        default=[],
        metavar="DIR",
        help="input directory passed to the CLI (repeatable)",
    )
    parser.add_argument(
        "--outlines",
        action="store_true",
        help="pass --outlines to the CLI",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(preprocess_argv(raw_argv))
    if not (args.timeout > 0):
        parser.error("--timeout must be positive")
    try:
        binary = cli_path(args.cli)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"edit-replay: cannot provide prelum CLI: {exc}", file=sys.stderr)
        return 2
    if not binary.is_file():
        print(f"edit-replay: no prelum binary at {binary}", file=sys.stderr)
        return 2
    generated = args.doc is None
    if generated:
        document_text = generate_default_document()
        doc_name = "doc.tex"
        document_label = "generated"
    else:
        source_path = pathlib.Path(args.doc)
        try:
            document_text = read_utf8(source_path)
        except (OSError, UnicodeDecodeError) as exc:
            print(
                f"edit-replay: cannot read document {source_path}: {exc}",
                file=sys.stderr,
            )
            return 2
        doc_name = source_path.name or "doc.tex"
        document_label = str(source_path)
    edit_items = getattr(args, "edit_items", None) or []
    try:
        edits: list[dict] = []
        for kind, value in edit_items:
            if kind == "spec":
                edits.append(normalize_edit(value))
            else:
                edits.extend(load_edits_file(value))
        if not edit_items and generated:
            edits = default_history()
        cold_tokens = parse_extra_args(args.cold_args)
        warm_tokens = parse_extra_args(args.warm_args)
    except EditReplayError as exc:
        print(f"edit-replay: {exc}", file=sys.stderr)
        return 2
    warm_used = bool(args.warm) or args.warm_args is not None
    state_texts = [document_text]
    state_descriptions = ["initial document"]
    state_operations: list[dict | None] = [None]
    current = document_text
    try:
        for index, edit in enumerate(edits, start=1):
            current = _apply_normalized(current, edit)
            state_texts.append(current)
            state_descriptions.append(edit["description"])
            state_operations.append(edit)
    except EditReplayError as exc:
        print(f"edit-replay: edit {index}: {exc}", file=sys.stderr)
        return 2
    fonts = list(args.font_dir)
    if not fonts:
        fonts = [directory for directory in DEFAULT_FONTS if directory.is_dir()]
    inputs = list(args.input_dir)
    target = args.target
    outlines = args.outlines
    stem = pathlib.Path(doc_name).stem or "doc"
    output_name = f"{stem}.{target}"
    log_name = f"{stem}.log"
    temp_handle = None
    if args.work:
        base = pathlib.Path(args.work).resolve()
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(
                f"edit-replay: cannot create work directory {base}: {exc}",
                file=sys.stderr,
            )
            return 2
    else:
        temp_handle = tempfile.TemporaryDirectory(prefix="prelum-edit-replay-")
        base = pathlib.Path(temp_handle.name)
    try:
        warm_root = reset_dir(base / "warm")
        warm_src_dir = reset_dir(warm_root / "src")
        warm_out_dir = reset_dir(warm_root / "out")
        warm_cache_dir = reset_dir(warm_root / "cache")
        cold_root = reset_dir(base / "cold")
        fresh_dir = reset_dir(base / "fresh")
        cold_cache_dir = reset_dir(base / "cold-cache")
        fresh_cache_dir = reset_dir(base / "fresh-cache")
        fresh_warm_dir = reset_dir(base / "fresh-warm")
        states = []
        for index, text in enumerate(state_texts):
            cold_dir = cold_root / f"state-{index:03d}"
            prepare_workdir(cold_dir, doc_name, text)
            cold_placeholders = {
                "work": str(base),
                "src": str(cold_dir),
                "cold": str(cold_dir),
                "warm": str(warm_out_dir),
                "cache": str(cold_cache_dir),
            }
            cold_run = run_build(
                binary,
                cold_dir,
                doc_name,
                target,
                fonts,
                inputs,
                outlines,
                cold_tokens,
                args.timeout,
                cold_placeholders,
                cold_dir,
                output_name,
                log_name,
                False,
            )
            warm_run = None
            if warm_used:
                write_utf8(warm_src_dir / doc_name, text)
                warm_placeholders = {
                    "work": str(base),
                    "src": str(warm_src_dir),
                    "cold": str(cold_dir),
                    "warm": str(warm_out_dir),
                    "cache": str(warm_cache_dir),
                }
                warm_run = run_build(
                    binary,
                    warm_src_dir,
                    doc_name,
                    target,
                    fonts,
                    inputs,
                    outlines,
                    warm_tokens,
                    args.timeout,
                    warm_placeholders,
                    warm_out_dir,
                    output_name,
                    log_name,
                    True,
                )
            state = make_state_report(
                index,
                state_descriptions[index],
                state_operations[index],
                cold_run,
                warm_run,
            )
            states.append(state)
        check_final = None
        if args.check_final:
            prepare_workdir(fresh_dir, doc_name, state_texts[-1])
            fresh_placeholders = {
                "work": str(base),
                "src": str(fresh_dir),
                "cold": str(fresh_dir),
                "warm": str(fresh_warm_dir),
                "cache": str(fresh_cache_dir),
            }
            fresh_run = run_build(
                binary,
                fresh_dir,
                doc_name,
                target,
                fonts,
                inputs,
                outlines,
                cold_tokens,
                args.timeout,
                fresh_placeholders,
                fresh_dir,
                output_name,
                log_name,
                False,
            )
            check_final = make_check_final(states[-1], fresh_run)
        report = build_report(
            cli=binary,
            document=document_label,
            generated_document=generated,
            target=target,
            warm_used=warm_used,
            cold_args=cold_tokens,
            warm_args=warm_tokens,
            edits=edits,
            states=states,
            check_final=check_final,
        )
        print(format_summary(report))
        if args.json:
            json_path = pathlib.Path(args.json)
            try:
                json_path.parent.mkdir(parents=True, exist_ok=True)
                with json_path.open("w", encoding="utf-8", newline="\n") as handle:
                    json.dump(report, handle, indent=2, ensure_ascii=False)
                    handle.write("\n")
            except OSError as exc:
                print(
                    f"edit-replay: cannot write report {json_path}: {exc}",
                    file=sys.stderr,
                )
                return 2
        return 0 if report["ok"] else 1
    finally:
        if temp_handle is not None:
            temp_handle.cleanup()


if __name__ == "__main__":
    sys.exit(main())
