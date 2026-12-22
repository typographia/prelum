import hashlib
import importlib.util
import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent
ROOT = TOOLS.parent
SCRIPT = TOOLS / "edit-replay.py"
sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location("edit_replay", SCRIPT)
er = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(er)

RELEASE_BINARY = ROOT / "target" / "release" / (
    "prelum.exe" if sys.platform == "win32" else "prelum"
)


def write_fake_cli(directory: pathlib.Path) -> pathlib.Path:
    path = directory / "fake-prelum"
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "doc = args[0]\n"
        "out = pathlib.Path(args[args.index('-o') + 1])\n"
        "text = (pathlib.Path.cwd() / doc).read_text(encoding='utf-8')\n"
        "mark = 'W' if '--warm-mark' in args else 'C'\n"
        "out.write_bytes((mark + ':' + text).encode('utf-8'))\n"
        "out.with_suffix('.log').write_text(f'log:{len(text)}\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class EditApplicationTest(unittest.TestCase):
    def test_parse_edit_spec_replace_delete_append(self):
        replace = er.parse_edit_spec("alpha::beta")
        self.assertEqual(replace["op"], "replace")
        self.assertEqual(replace["old"], "alpha")
        self.assertEqual(replace["new"], "beta")
        self.assertIn("alpha", replace["description"])

        delete = er.parse_edit_spec("alpha::")
        self.assertEqual(delete["op"], "delete")
        self.assertEqual(delete["text"], "alpha")

        append = er.parse_edit_spec("::tail")
        self.assertEqual(append["op"], "insert")
        self.assertEqual(append["text"], "tail")
        self.assertEqual(append["at"], "end")

        with self.assertRaises(er.EditReplayError):
            er.parse_edit_spec("no-separator")
        with self.assertRaises(er.EditReplayError):
            er.parse_edit_spec("::")
        self.assertEqual(er.parse_edit_spec("a::b::c")["new"], "b::c")

    def test_replace_first_occurrence_and_missing_text(self):
        self.assertEqual(er.apply_edit("a b a", {"op": "replace", "old": "a", "new": "X"}), "X b a")
        with self.assertRaises(er.EditReplayError):
            er.apply_edit("abc", {"op": "replace", "old": "z", "new": "y"})

    def test_delete_operation(self):
        self.assertEqual(er.apply_edit("one two one", {"op": "delete", "text": "one"}), " two one")
        self.assertEqual(er.apply_edit("one two", {"op": "delete", "old": "two"}), "one ")
        with self.assertRaises(er.EditReplayError):
            er.apply_edit("abc", {"op": "delete", "text": "z"})

    def test_insert_operations(self):
        self.assertEqual(
            er.apply_edit("abc", {"op": "insert", "text": "X", "before": "b"}), "aXbc"
        )
        self.assertEqual(
            er.apply_edit("abc", {"op": "insert", "text": "X", "after": "b"}), "abXc"
        )
        self.assertEqual(
            er.apply_edit("abc", {"op": "insert", "text": "X", "at": 1}), "aXbc"
        )
        self.assertEqual(
            er.apply_edit("abc", {"op": "insert", "text": "X", "at": "end"}), "abcX"
        )
        self.assertEqual(
            er.apply_edit("abc", {"op": "insert", "text": "X", "append": True}), "abcX"
        )
        with self.assertRaises(er.EditReplayError):
            er.apply_edit("abc", {"op": "insert", "text": "X", "at": 9})
        with self.assertRaises(er.EditReplayError):
            er.apply_edit("abc", {"op": "insert", "text": "X", "before": "q"})

    def test_normalize_edit_validation(self):
        self.assertEqual(
            er.normalize_edit({"op": "replace", "old": "a", "new": "b", "description": "d"}),
            {"op": "replace", "old": "a", "new": "b", "description": "d"},
        )
        replaced = er.normalize_edit({"old": "a", "new": "b"})
        self.assertEqual(replaced["op"], "replace")
        self.assertTrue(replaced["description"])
        with self.assertRaises(er.EditReplayError):
            er.normalize_edit({"op": "replace", "old": "", "new": "b"})
        with self.assertRaises(er.EditReplayError):
            er.normalize_edit({"op": "insert", "text": "x"})
        with self.assertRaises(er.EditReplayError):
            er.normalize_edit({"op": "insert", "text": "x", "before": "a", "after": "b"})
        with self.assertRaises(er.EditReplayError):
            er.normalize_edit({"op": "bogus"})
        with self.assertRaises(er.EditReplayError):
            er.normalize_edit({"op": "replace", "old": "a", "new": "b", "extra": 1})

    def test_apply_edits_sequence(self):
        result, edits = er.apply_edits(
            "one two three",
            [
                "two::TWO",
                {"op": "insert", "text": "!", "after": "three"},
                {"op": "delete", "text": "one "},
            ],
        )
        self.assertEqual(result, "TWO three!")
        self.assertEqual(len(edits), 3)

    def test_load_edits_file_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "edits.json"
            path.write_text(
                json.dumps(
                    [
                        "a::b",
                        {"op": "insert", "text": "!", "after": "b"},
                        {"op": "delete", "text": "c"},
                    ]
                ),
                encoding="utf-8",
            )
            loaded = er.load_edits_file(path)
            self.assertEqual([item["op"] for item in loaded], ["replace", "insert", "delete"])
            wrapped = pathlib.Path(tmp) / "wrapped.json"
            wrapped.write_text(
                json.dumps({"edits": [{"op": "replace", "old": "x", "new": "y"}]}),
                encoding="utf-8",
            )
            self.assertEqual(len(er.load_edits_file(wrapped)), 1)
            bad = pathlib.Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(er.EditReplayError):
                er.load_edits_file(bad)
            with self.assertRaises(er.EditReplayError):
                er.load_edits_file(pathlib.Path(tmp) / "missing.json")


class DefaultDocumentTest(unittest.TestCase):
    def test_generated_document(self):
        doc = er.generate_default_document()
        self.assertTrue(doc.startswith("\\font\\tenrm=cmr10 at 10pt\n"))
        self.assertIn("\\baselineskip=12pt", doc)
        self.assertGreaterEqual(doc.count("\\par\n"), 4)
        self.assertTrue(doc.endswith("\\end\n"))
        self.assertGreater(doc.count("\n"), 5)

    def test_default_history_applies_sequentially(self):
        doc = er.generate_default_document()
        current = doc
        history = er.default_history()
        self.assertEqual(len(history), 3)
        self.assertEqual({item["op"] for item in history}, {"replace", "insert", "delete"})
        for edit in history:
            current = er.apply_edit(current, edit)
            self.assertNotEqual(current, doc)
            self.assertTrue(edit["description"])
        self.assertIn("warm/cold", current)
        self.assertIn("An inserted paragraph", current)
        self.assertNotIn(" during the replay", current)
        self.assertTrue(current.endswith("\\end\n"))


class DigestCompareTest(unittest.TestCase):
    def test_sha256_and_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "out.bin"
            payload = b"prelum bytes\n"
            path.write_bytes(payload)
            self.assertEqual(er.sha256_file(path), hashlib.sha256(payload).hexdigest())
            info = er.artifact(path)
            self.assertTrue(info["exists"])
            self.assertEqual(info["size"], len(payload))
            missing = er.artifact(pathlib.Path(tmp) / "missing.bin")
            self.assertEqual(missing, {"sha256": None, "size": None, "exists": False})
            self.assertIsNone(er.sha256_file(pathlib.Path(tmp) / "missing.bin"))

    def test_compare_runs_and_runs_equal(self):
        def run(out="a", out_size=1, log="l", log_size=1, code=0):
            return {
                "output_sha256": out,
                "output_size": out_size,
                "log_sha256": log,
                "log_size": log_size,
                "returncode": code,
            }

        equal, diffs = er.compare_runs(run(), run())
        self.assertTrue(equal)
        self.assertEqual(diffs, [])
        self.assertTrue(er.runs_equal(run(), run()))
        equal, diffs = er.compare_runs(run(out="a"), run(out="b"))
        self.assertFalse(equal)
        self.assertTrue(any("output sha256" in item for item in diffs))
        equal, diffs = er.compare_runs(run(code=0), run(code=1))
        self.assertFalse(equal)
        self.assertTrue(any("return code" in item for item in diffs))
        equal, diffs = er.compare_runs(run(log="l"), run(log="m"))
        self.assertFalse(equal)
        self.assertTrue(any("log sha256" in item for item in diffs))

    def test_make_run_result_and_evaluate_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            out = root / "doc.dvi"
            log = root / "doc.log"
            out.write_bytes(b"dvi")
            log.write_text("log\n", encoding="utf-8")
            result = er.make_run_result(0, 0.1234567, out, log, b"", b"")
            self.assertEqual(result["output_sha256"], er.sha256_file(out))
            self.assertEqual(result["output_size"], 3)
            self.assertEqual(result["log_sha256"], er.sha256_file(log))
            self.assertEqual(result["returncode"], 0)
            self.assertEqual(result["elapsed_s"], 0.123457)
            self.assertEqual(er.evaluate_run(result, "cold"), [])
            failed = er.make_run_result(1, 0.1, root / "no.dvi", root / "no.log", b"", b"! bad\n")
            errors = er.evaluate_run(failed, "cold")
            self.assertTrue(any("return code 1" in item for item in errors))
            self.assertTrue(any("output missing" in item for item in errors))
            self.assertTrue(any("log missing" in item for item in errors))
            timed = er.make_run_result(None, 0.2, out, log, b"", b"", True, "timed out")
            self.assertTrue(er.evaluate_run(timed, "warm"))


class ReportShapeTest(unittest.TestCase):
    def make_run(self, digest="a", size=10, log_digest="b", log_size=5, code=0, elapsed=0.01):
        return {
            "output_sha256": digest,
            "output_size": size,
            "output_exists": digest is not None,
            "log_sha256": log_digest,
            "log_size": log_size,
            "log_exists": log_digest is not None,
            "returncode": code,
            "stdout_sha256": er.sha256_bytes(b""),
            "stdout_size": 0,
            "stderr_sha256": er.sha256_bytes(b""),
            "stderr_size": 0,
            "stderr_tail": "",
            "elapsed_s": elapsed,
            "timed_out": False,
            "error": None,
        }

    def test_state_report_cold_only(self):
        cold = self.make_run()
        state = er.make_state_report(0, "initial document", None, cold)
        self.assertEqual(state["index"], 0)
        self.assertEqual(state["edit"], "initial document")
        self.assertEqual(state["cold_sha256"], "a")
        self.assertEqual(state["cold_size"], 10)
        self.assertIsNone(state["warm_sha256"])
        self.assertIsNone(state["warm_size"])
        self.assertIsNone(state["equal"])
        self.assertEqual(state["cold_returncode"], 0)
        self.assertIsNone(state["warm_returncode"])
        self.assertIsNone(state["warm_elapsed_s"])
        self.assertTrue(state["ok"])
        self.assertIsNone(state["error"])
        for key in (
            "cold", "warm", "cold_log_sha256", "cold_elapsed_s",
            "warm_log_sha256", "warm_elapsed_s", "operation",
        ):
            self.assertIn(key, state)

    def test_state_report_warm_equal_and_different(self):
        operation = {"op": "replace", "old": "a", "new": "b", "description": "replace a"}
        state = er.make_state_report(1, "replace a", operation, self.make_run(), self.make_run(elapsed=0.02))
        self.assertTrue(state["equal"])
        self.assertTrue(state["ok"])
        self.assertEqual(state["warm_sha256"], "a")
        self.assertEqual(state["warm_size"], 10)
        self.assertEqual(state["warm_returncode"], 0)
        self.assertEqual(state["warm_elapsed_s"], 0.02)

        different = er.make_state_report(1, "replace a", operation, self.make_run(), self.make_run(digest="c"))
        self.assertFalse(different["equal"])
        self.assertFalse(different["ok"])
        self.assertIn("warm differs from cold", different["error"])

        failed = er.make_state_report(1, "replace a", operation, self.make_run(), self.make_run(code=1))
        self.assertFalse(failed["equal"])
        self.assertFalse(failed["ok"])
        self.assertIn("warm return code 1", failed["error"])

        cold_failed = er.make_state_report(0, "initial document", None, self.make_run(code=1))
        self.assertFalse(cold_failed["ok"])
        self.assertIn("cold return code 1", cold_failed["error"])

    def test_check_final_and_report_shape(self):
        cold = self.make_run(digest="a")
        warm = self.make_run(digest="a")
        state = er.make_state_report(0, "initial document", None, cold, warm)
        check = er.make_check_final(state, self.make_run(digest="a"))
        self.assertTrue(check["requested"])
        self.assertTrue(check["equal"])
        self.assertTrue(check["ok"])
        self.assertTrue(check["cold_equal"])
        self.assertTrue(check["warm_equal"])

        bad_check = er.make_check_final(state, self.make_run(digest="z"))
        self.assertFalse(bad_check["equal"])
        self.assertFalse(bad_check["ok"])
        self.assertFalse(bad_check["cold_equal"])
        self.assertFalse(bad_check["warm_equal"])

        report = er.build_report(
            cli=pathlib.Path("/bin/prelum"),
            document="generated",
            generated_document=True,
            target="dvi",
            warm_used=True,
            cold_args=["--cold"],
            warm_args=["--cache", "{cache}"],
            edits=[{"op": "replace", "old": "a", "new": "b", "description": "replace a"}],
            states=[state],
            check_final=check,
        )
        for key in (
            "schema", "cli", "document", "generated_document", "target",
            "warm_used", "cold_args", "warm_args", "edits", "states",
            "check_final", "ok", "failure",
        ):
            self.assertIn(key, report)
        self.assertEqual(report["schema"], "edit-replay/v1")
        self.assertTrue(report["ok"])
        self.assertIsNone(report["failure"])
        json.dumps(report)

        failed_report = er.build_report(
            cli="/bin/prelum",
            document="generated",
            generated_document=True,
            target="dvi",
            warm_used=False,
            cold_args=[],
            warm_args=[],
            edits=[],
            states=[er.make_state_report(0, "initial document", None, self.make_run(code=1))],
            check_final=None,
        )
        self.assertFalse(failed_report["ok"])
        self.assertIn("state 0", failed_report["failure"])
        self.assertIn("FAIL", er.format_summary(failed_report))

    def test_extra_args_and_argv(self):
        tokens = er.parse_extra_args(["--cache {cache}", "--flag='a b'"])
        self.assertEqual(tokens, ["--cache", "{cache}", "--flag=a b"])
        expanded = er.expand_extra_args(tokens, {"cache": "/tmp/cache"})
        self.assertEqual(expanded, ["--cache", "/tmp/cache", "--flag=a b"])
        self.assertEqual(er.parse_extra_args(None), [])
        self.assertEqual(er.parse_extra_args([""]), [])
        with self.assertRaises(er.EditReplayError):
            er.parse_extra_args(["'unterminated"])
        self.assertEqual(
            er.preprocess_argv(["--warm-args", "--state=/x", "rest"]),
            ["--warm-args=--state=/x", "rest"],
        )


class FakeCliIntegrationTest(unittest.TestCase):
    def run_harness(self, extra, fake):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            doc = root / "doc.tex"
            doc.write_text("alpha beta\n", encoding="utf-8")
            report_path = root / "report.json"
            done = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--cli",
                    str(fake),
                    "--doc",
                    str(doc),
                    "--edit",
                    "alpha::beta",
                    "--json",
                    str(report_path),
                    *extra,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
            )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            return done, report

    def test_warm_equal_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = write_fake_cli(pathlib.Path(tmp))
            done, report = self.run_harness(["--warm"], fake)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertTrue(report["warm_used"])
            self.assertEqual(len(report["states"]), 2)
            self.assertTrue(report["states"][1]["equal"])
            self.assertIn("PASS", done.stdout)

            done, report = self.run_harness(["--warm-args", "--warm-mark"], fake)
            self.assertEqual(done.returncode, 1)
            self.assertFalse(report["ok"])
            self.assertFalse(report["states"][1]["equal"])
            self.assertNotEqual(
                report["states"][1]["cold_sha256"],
                report["states"][1]["warm_sha256"],
            )
            self.assertEqual(report["states"][1]["warm_returncode"], 0)
            self.assertIn("warm differs from cold", report["states"][1]["error"])

    def test_json_edits_and_check_final(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = write_fake_cli(root)
            doc = root / "doc.tex"
            doc.write_text("alpha beta\n", encoding="utf-8")
            edits_path = root / "edits.json"
            edits_path.write_text(
                json.dumps(
                    [
                        {"op": "replace", "old": "alpha", "new": "beta", "description": "rename"},
                        {"op": "insert", "text": " tail", "append": True, "description": "append tail"},
                    ]
                ),
                encoding="utf-8",
            )
            report_path = root / "report.json"
            done = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--cli",
                    str(fake),
                    "--doc",
                    str(doc),
                    "--edits",
                    str(edits_path),
                    "--warm-args",
                    "",
                    "--check-final",
                    "--json",
                    str(report_path),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(len(report["states"]), 3)
            self.assertTrue(report["states"][1]["equal"])
            self.assertTrue(report["check_final"]["ok"])
            self.assertTrue(report["check_final"]["warm_equal"])
            self.assertIn("check-final: ok", done.stdout)

    def test_document_compile_failure_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = root / "bad-prelum"
            fake.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "sys.stderr.write('! broken document\\n')\n"
                "sys.exit(1)\n",
                encoding="utf-8",
            )
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            doc = root / "doc.tex"
            doc.write_text("alpha beta\n", encoding="utf-8")
            report_path = root / "report.json"
            done = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--cli",
                    str(fake),
                    "--doc",
                    str(doc),
                    "--edit",
                    "alpha::beta",
                    "--json",
                    str(report_path),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(done.returncode, 1)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertFalse(report["ok"])
            self.assertFalse(report["states"][0]["ok"])
            self.assertEqual(report["states"][0]["cold_returncode"], 1)
            self.assertIsNone(report["states"][0]["cold_sha256"])


@unittest.skipUnless(RELEASE_BINARY.is_file(), "release prelum binary not built")
class CliPathTest(unittest.TestCase):
    def test_relative_cli_path_is_resolved(self):
        relative = pathlib.Path("tools") / "missing-prelum"
        self.assertEqual(
            er.cli_path(str(relative)),
            (pathlib.Path.cwd() / relative).resolve(),
        )
        absolute = pathlib.Path("/tmp/prelum-cli")
        self.assertEqual(er.cli_path(str(absolute)), absolute)


class PrelumSmokeTest(unittest.TestCase):
    def test_default_history_warm_and_check_final(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = pathlib.Path(tmp) / "report.json"
            done = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--cli",
                    str(RELEASE_BINARY),
                    "--warm",
                    "--check-final",
                    "--json",
                    str(report_path),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(report["ok"])
            self.assertTrue(report["warm_used"])
            self.assertEqual(len(report["states"]), 1 + len(er.default_history()))
            self.assertTrue(report["check_final"]["ok"])
            for state in report["states"]:
                self.assertTrue(state["ok"])
                self.assertTrue(state["equal"])
                self.assertIsNotNone(state["cold_sha256"])
                self.assertEqual(state["cold_sha256"], state["warm_sha256"])
                self.assertIsNotNone(state["cold_log_sha256"])
                self.assertEqual(state["cold_log_sha256"], state["warm_log_sha256"])
                self.assertEqual(state["cold_returncode"], 0)
                self.assertEqual(state["warm_returncode"], 0)
            self.assertIn("PASS", done.stdout)


if __name__ == "__main__":
    unittest.main()
