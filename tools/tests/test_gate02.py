import contextlib
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("gate02", TOOLS / "gate02.py")
g02 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = g02
spec.loader.exec_module(g02)

format_spec = importlib.util.spec_from_file_location(
    "latex_format", TOOLS / "latex-format.py"
)
latex_format = importlib.util.module_from_spec(format_spec)
format_spec.loader.exec_module(latex_format)


class Args:
    def __init__(self, **overrides):
        self.only = []
        self.list = False
        self.json_report = None
        self.strict_skips = False
        self.cli = None
        self.work = None
        self.baseline_dir = None
        self.limit = 0
        self.jobs = 0
        self.fuzz_seed = 3
        self.fuzz_count = 2
        self.xdv_mode = "both"
        self.renderer = None
        self.dpi = None
        self.log_mode = None
        self.latex_lab_config = []
        self.no_build_format = False
        self.timeout = 10.0
        self.build_timeout = None
        self.run_timeout = None
        for key, value in overrides.items():
            setattr(self, key, value)


class EntriesTest(unittest.TestCase):
    def test_matrix_has_every_gate02_item(self):
        entries = g02.build_entries(Args())
        ids = [entry.id for entry in entries]
        self.assertEqual(
            ids,
            [
                "bundle:firstaid",
                "bundle:latex-lab",
                "bundle:cyrillic",
                "j2-trip-dvi",
                "j7-pdf-oracle",
                "j9-luatex-corpus",
                "j9-lua-replay",
                "j10-xdv-parity",
                "j11-images",
                "j12-shaping",
                "j13-incremental-replay",
                "j14-fuzz",
            ],
        )
        by_id = {entry.id: entry for entry in entries}
        self.assertIsNone(by_id["j11-images"].skip_reason)
        self.assertIn("image-corpus.py", by_id["j11-images"].command[1])

    def test_bundle_entries_use_their_own_baselines_and_configs(self):
        entries = {entry.id: entry for entry in g02.build_entries(Args())}
        firstaid = entries["bundle:firstaid"].command
        self.assertIn("required/firstaid", firstaid)
        self.assertIn("config-TU", firstaid)
        baseline = firstaid[firstaid.index("--baseline") + 1]
        self.assertTrue(baseline.endswith("firstaid.baseline"))
        self.assertIn("gate02-baselines", baseline)
        lab = entries["bundle:latex-lab"].command
        self.assertIn("required/latex-lab", lab)
        self.assertIn("config-OR", lab)
        self.assertNotIn("config-OR-luatex", lab)
        cyr = entries["bundle:cyrillic"].command
        self.assertIn("required/cyrillic", cyr)

    def test_cli_and_work_are_forwarded(self):
        entries = {
            entry.id: entry
            for entry in g02.build_entries(
                Args(
                    cli="target/release/prelum",
                    work="/tmp/gate02-work",
                    limit=3,
                    no_build_format=True,
                )
            )
        }
        for ident in (
            "bundle:cyrillic",
            "j2-trip-dvi",
            "j7-pdf-oracle",
            "j9-luatex-corpus",
            "j9-lua-replay",
            "j10-xdv-parity",
            "j11-images",
            "j13-incremental-replay",
        ):
            command = entries[ident].command
            self.assertIn("--cli", command, ident)
            self.assertIn(str(pathlib.Path("target/release/prelum").resolve()), command)
        self.assertIn("--limit", entries["bundle:cyrillic"].command)
        self.assertIn("--no-build-format", entries["bundle:cyrillic"].command)
        self.assertIn("--no-build-format", entries["j12-shaping"].command)
        self.assertIn("--work", entries["j2-trip-dvi"].command)
        self.assertIn("--work", entries["j11-images"].command)
        self.assertIn("--cli", entries["j11-images"].command)
        self.assertIn("--warm", entries["j13-incremental-replay"].command)
        self.assertIn("--check-final", entries["j13-incremental-replay"].command)

    def test_image_baseline_dir_is_forwarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            entries = {
                entry.id: entry
                for entry in g02.build_entries(Args(baseline_dir=tmp))
            }
            command = entries["j11-images"].command
            self.assertIn("--baseline", command)
            baseline = command[command.index("--baseline") + 1]
            self.assertEqual(
                baseline,
                str(pathlib.Path(tmp).resolve() / "images.baseline"),
            )

    def test_latex_lab_config_override_replaces_defaults(self):
        entries = {
            entry.id: entry
            for entry in g02.build_entries(
                Args(latex_lab_config=["config-OR,config-toc", "config-title"])
            )
        }
        command = entries["bundle:latex-lab"].command
        configs = [
            command[index + 1]
            for index, value in enumerate(command)
            if value == "--config"
        ]
        self.assertEqual(configs, ["config-OR", "config-toc", "config-title"])
        self.assertNotIn("build", configs)
        firstaid = entries["bundle:firstaid"].command
        self.assertIn("config-TU", firstaid)
        self.assertEqual(g02.split_values(["a,b", "b", "c"]), ["a", "b", "c"])

    def test_runner_timeouts_dpi_and_log_mode_are_forwarded(self):
        entries = {
            entry.id: entry
            for entry in g02.build_entries(
                Args(
                    run_timeout=15.5,
                    build_timeout=120,
                    dpi=150,
                    log_mode="full",
                    cli="target/release/prelum",
                    work="/tmp/gate02-work",
                )
            )
        }
        lab = entries["bundle:latex-lab"].command
        self.assertEqual(lab[lab.index("--run-timeout") + 1], "15.5")
        self.assertEqual(lab[lab.index("--build-timeout") + 1], "120")
        for ident in ("j2-trip-dvi", "j7-pdf-oracle", "j9-luatex-corpus", "j10-xdv-parity", "j11-images", "j12-shaping", "j13-incremental-replay"):
            command = entries[ident].command
            self.assertEqual(command[command.index("--timeout") + 1], "15.5", ident)
        for ident in ("j7-pdf-oracle", "j10-xdv-parity"):
            command = entries[ident].command
            self.assertEqual(command[command.index("--dpi") + 1], "150", ident)
        shaping = entries["j12-shaping"].command
        self.assertEqual(shaping[shaping.index("--log-mode") + 1], "full")

    def test_runner_options_are_absent_by_default(self):
        entries = {entry.id: entry for entry in g02.build_entries(Args())}
        for ident in ("bundle:firstaid", "bundle:latex-lab", "j2-trip-dvi", "j7-pdf-oracle", "j12-shaping"):
            command = entries[ident].command
            self.assertNotIn("--run-timeout", command, ident)
            self.assertNotIn("--build-timeout", command, ident)
            self.assertNotIn("--timeout", command, ident)
        self.assertNotIn("--dpi", entries["j7-pdf-oracle"].command)
        self.assertNotIn("--log-mode", entries["j12-shaping"].command)

    def test_lua_entries_probe_for_the_feature(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = pathlib.Path(tmp) / "fake-prelum"
            fake.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "print('prelum: --lua needs a build with the `lua` feature')\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            entries = {
                entry.id: entry
                for entry in g02.build_entries(Args(cli=str(fake)))
            }
            for ident in ("j9-luatex-corpus", "j9-lua-replay", "j12-shaping"):
                entry = entries[ident]
                self.assertTrue(entry.requires_lua, ident)
                result = g02.run_entry(entry, 10.0)
                self.assertEqual(result.status, "SKIP", ident)
                self.assertIn("lua", result.reason)

    def test_select_entries_supports_comma_and_reports_unknown(self):
        entries = g02.build_entries(Args())
        selected = g02.select_entries(entries, ["j13-incremental-replay,j14-fuzz"])
        self.assertEqual([entry.id for entry in selected], ["j13-incremental-replay", "j14-fuzz"])
        with self.assertRaises(ValueError) as caught:
            g02.select_entries(entries, ["nope"])
        self.assertIn("nope", str(caught.exception))


class ClassifyTest(unittest.TestCase):
    def entry(self, **overrides):
        values = {
            "id": "demo",
            "label": "demo label",
            "command": ("demo",),
            "skip_reason": None,
        }
        values.update(overrides)
        return g02.Entry(**values)

    def test_pass_skip_and_failure_classification(self):
        entry = self.entry()
        self.assertEqual(g02.classify(entry, 0, "ok   done\n", False).status, "PASS")
        skipped = g02.classify(entry, 0, "ok   header\nSKIP missing thing\n", False)
        self.assertEqual(skipped.status, "SKIP")
        self.assertEqual(skipped.reason, "missing thing")
        self.assertEqual(skipped.skips, ("SKIP missing thing",))
        skipped43 = g02.classify(entry, 43, "SKIP no rasteriser\n", False)
        self.assertEqual(skipped43.status, "SKIP")
        self.assertEqual(skipped43.reason, "no rasteriser")
        failed = g02.classify(entry, 1, "some output\nFAIL bad thing\n", False)
        self.assertEqual(failed.status, "FAIL")
        self.assertEqual(failed.reason, "bad thing")
        self.assertEqual(failed.exit_code, 1)
        timed_out = g02.classify(entry, None, "", True)
        self.assertEqual(timed_out.status, "FAIL")
        self.assertEqual(timed_out.reason, "timed out")

    def test_builtin_skip_reason_wins(self):
        entry = self.entry(skip_reason="no fixture")
        result = g02.classify(entry, 1, "FAIL ignored\n", False)
        self.assertEqual(result.status, "SKIP")
        self.assertEqual(result.reason, "no fixture")

    def test_run_entry_executes_a_real_subprocess(self):
        entry = self.entry(
            command=(sys.executable, "-c", "print('SKIP absent fixture')")
        )
        result = g02.run_entry(entry, 10.0)
        self.assertEqual(result.status, "SKIP")
        self.assertEqual(result.reason, "absent fixture")

    def test_report_shape_is_deterministic(self):
        results = [
            g02.Result("a", "label a", "PASS", ("cmd",), 0, "ok"),
            g02.Result("b", "label b", "SKIP", ("cmd",), 0, "reason", ("SKIP reason",)),
            g02.Result("c", "label c", "FAIL", ("cmd",), 1, "bad"),
        ]
        report = g02.build_report(results)
        self.assertEqual(
            report["summary"],
            {"total": 3, "passed": 1, "failed": 1, "skipped": 1},
        )
        self.assertEqual([entry["id"] for entry in report["entries"]], ["a", "b", "c"])
        first = json.dumps(report, indent=2, sort_keys=True) + "\n"
        second = json.dumps(g02.build_report(results), indent=2, sort_keys=True) + "\n"
        self.assertEqual(first, second)

    def test_write_json_to_file_and_stdout(self):
        report = {"tool": "gate02", "version": 1, "summary": {}, "entries": []}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "nested" / "report.json"
            g02.write_json(report, str(path))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            g02.write_json(report, "-")
        self.assertEqual(json.loads(stream.getvalue()), report)

    def test_main_list_and_unknown_only(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = g02.main(["--list"])
        self.assertEqual(code, 0)
        output = stream.getvalue()
        self.assertIn("bundle:firstaid:", output)
        self.assertIn("j11-images:", output)
        self.assertIn("image-corpus.py", output)
        err = io.StringIO()
        with contextlib.redirect_stdout(err):
            code = g02.main(["--only", "missing-id"])
        self.assertEqual(code, 1)
        self.assertIn("unknown gate id", err.getvalue())

    def test_strict_skips_rejects_skip_lines_inside_a_passing_entry(self):
        results = [
            g02.Result(
                "demo",
                "demo",
                "PASS",
                ("cmd",),
                0,
                "ok (1 skipped)",
                ("SKIP missing luatex format",),
            )
        ]
        report = g02.build_report(results)
        self.assertEqual(report["summary"]["passed"], 1)
        self.assertEqual(report["summary"]["skipped"], 0)
        self.assertEqual(len(results[0].skips), 1)
        entry = self.entry(
            command=(
                sys.executable,
                "-c",
                "print('SKIP missing thing'); print('ok   done')",
            )
        )
        result = g02.run_entry(entry, 10.0)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.skips, ("SKIP missing thing",))

    def test_main_rejects_non_positive_timeouts(self):
        for option in ("--timeout", "--build-timeout", "--run-timeout", "--dpi"):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    g02.main(["--only", "j2-trip-dvi", option, "0"])
            self.assertEqual(caught.exception.code, 2)

    def test_main_strict_skips_fails_on_inner_skip_line(self):
        entry = g02.Entry(
            "demo",
            "demo",
            (
                sys.executable,
                "-c",
                "print('SKIP missing luatex'); print('ok   done')",
            ),
        )
        stream = io.StringIO()
        with mock.patch.object(g02, "build_entries", return_value=[entry]):
            with contextlib.redirect_stdout(stream):
                code = g02.main(["--only", "demo", "--strict-skips"])
        self.assertEqual(code, 1)
        self.assertIn("PASS  demo", stream.getvalue())
        self.assertIn("--strict-skips", stream.getvalue())


class CyrillicFormatTest(unittest.TestCase):
    def test_latex_format_generates_the_cyrillic_bundle(self):
        self.assertIn("cyrillic/cyrlatex.ins", latex_format.REQUIRED_INSTALLERS)
        self.assertIn("ot2enc.def", latex_format.REQUIRED_OUTPUTS)
        self.assertIn("t2aenc.def", latex_format.REQUIRED_OUTPUTS)


if __name__ == "__main__":
    unittest.main()
