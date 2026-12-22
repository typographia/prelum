import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("sizes", TOOLS / "sizes.py")
sizes = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = sizes
spec.loader.exec_module(sizes)


def metadata_fixture():
    return {
        "packages": [
            {"id": "ws-a"},
            {"id": "ws-b"},
            {"id": "ext-a"},
            {"id": "ext-a"},
        ],
        "workspace_members": ["ws-a", "ws-b", "ws-missing"],
    }


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class DependencyReportTest(unittest.TestCase):
    def test_counts_total_workspace_and_external_packages(self):
        self.assertEqual(
            sizes.dependency_report(metadata_fixture()),
            {"total": 3, "workspace": 2, "external": 1},
        )

    def test_load_metadata_uses_locked_all_features_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            done = subprocess.CompletedProcess(
                [],
                0,
                stdout='{"packages": [], "workspace_members": []}',
                stderr="",
            )
            with mock.patch.object(sizes.subprocess, "run", return_value=done) as run:
                data = sizes.load_metadata(root)
            self.assertEqual(data["packages"], [])
            run.assert_called_once()
            command = run.call_args.args[0]
            self.assertEqual(command, sizes.METADATA_COMMAND)
            self.assertIn("--locked", command)
            self.assertIn("--all-features", command)
            self.assertEqual(run.call_args.kwargs["cwd"], root)

    def test_load_metadata_reports_stderr(self):
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="no lock")
        with mock.patch.object(sizes.subprocess, "run", return_value=done):
            with self.assertRaisesRegex(RuntimeError, "no lock"):
                sizes.load_metadata(pathlib.Path("/tmp"))


class ReportFixtureTest(unittest.TestCase):
    def test_report_finds_binary_wasm_rlibs_and_ignores_other_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            binary = root / "target/release/prelum"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"x" * 128)
            wasm = root / "target/wasm32-unknown-unknown"
            for relative, payload in (
                ("release/deps/libb.rlib", b"b" * 20),
                ("release/deps/liba.rlib", b"a" * 10),
                ("debug/deps/libc.rlib", b"c" * 5),
                ("release/deps/notlib.rlib", b"ignored"),
                ("release/deps/liba.rmeta", b"ignored"),
            ):
                path = wasm / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            report = sizes.build_report(root, metadata=metadata_fixture())
            self.assertEqual(
                report["artifacts"],
                [
                    {
                        "name": "prelum-cli-release",
                        "path": "target/release/prelum",
                        "present": True,
                        "bytes": 128,
                    }
                ],
            )
            self.assertEqual(
                report["wasm_rlibs"],
                [
                    {
                        "crate": "a",
                        "path": "target/wasm32-unknown-unknown/release/deps/liba.rlib",
                        "bytes": 10,
                    },
                    {
                        "crate": "b",
                        "path": "target/wasm32-unknown-unknown/release/deps/libb.rlib",
                        "bytes": 20,
                    },
                    {
                        "crate": "c",
                        "path": "target/wasm32-unknown-unknown/debug/deps/libc.rlib",
                        "bytes": 5,
                    },
                ],
            )
            self.assertEqual(report["wasm_rlibs_by_crate"], {"a": 10, "b": 20, "c": 5})
            self.assertEqual(report["wasm_rlibs_total_bytes"], 35)
            self.assertEqual(
                report["dependencies"],
                {"total": 3, "workspace": 2, "external": 1},
            )

    def test_missing_binary_and_wasm_dir_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            report = sizes.build_report(root, metadata=metadata_fixture())
            self.assertFalse(report["artifacts"][0]["present"])
            self.assertIsNone(report["artifacts"][0]["bytes"])
            self.assertEqual(report["wasm_rlibs"], [])
            self.assertEqual(report["wasm_rlibs_by_crate"], {})
            self.assertEqual(report["wasm_rlibs_total_bytes"], 0)

    def test_binary_override_is_relative_to_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            custom = root / "out/prelum"
            custom.parent.mkdir()
            custom.write_bytes(b"abc")
            report = sizes.build_report(
                root, binary=pathlib.Path("out/prelum"), metadata=metadata_fixture()
            )
            self.assertEqual(report["artifacts"][0]["path"], "out/prelum")
            self.assertEqual(report["artifacts"][0]["bytes"], 3)


class WasmNamingAndDedupeTest(unittest.TestCase):
    def test_crate_name_strips_cargo_hash_and_normalizes_underscores(self):
        self.assertEqual(
            sizes.wasm_crate_name(
                pathlib.Path("libprelum_box-6f1085e4849416fb.rlib")
            ),
            "prelum-box",
        )
        self.assertEqual(
            sizes.wasm_crate_name(
                pathlib.Path("libprelum_font_tfm-c43d33eef121b0b9.rlib")
            ),
            "prelum-font-tfm",
        )
        self.assertEqual(
            sizes.wasm_crate_name(pathlib.Path("libprelum_font_tfm.rlib")),
            "prelum-font-tfm",
        )

    def test_hardlinked_rlib_is_counted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            release = root / "wasm" / "release"
            deps = release / "deps"
            deps.mkdir(parents=True)
            first = release / "libfoo.rlib"
            first.write_bytes(b"rlib")
            try:
                os.link(first, deps / "libfoo-0123456789abcdef.rlib")
            except OSError:
                self.skipTest("hard links unavailable")
            found = sizes.wasm_rlib_report(root / "wasm", root)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["crate"], "foo")
            self.assertEqual(found[0]["bytes"], 4)
            self.assertEqual(sizes.wasm_rlib_by_crate(found), {"foo": 4})


class FormatAndMainTest(unittest.TestCase):
    def test_text_and_json_are_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            binary = root / "target/release/prelum"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"x" * 7)
            rlib = root / "target/wasm32-unknown-unknown/release/deps/libx.rlib"
            rlib.parent.mkdir(parents=True)
            rlib.write_bytes(b"y" * 9)
            meta_path = root / "metadata.json"
            write_json(meta_path, metadata_fixture())
            streams = []
            for _ in range(2):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = sizes.main(
                        [
                            "--root",
                            str(root),
                            "--metadata",
                            str(meta_path),
                            "--json",
                        ]
                    )
                self.assertEqual(code, 0)
                streams.append(stream.getvalue())
            self.assertEqual(streams[0], streams[1])
            report = json.loads(streams[0])
            self.assertEqual(report["artifacts"][0]["bytes"], 7)
            self.assertEqual(report["wasm_rlibs_by_crate"], {"x": 9})
            self.assertEqual(report["wasm_rlibs_total_bytes"], 9)
            self.assertEqual(report["dependencies"]["total"], 3)

            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    ["--root", str(root), "--metadata", str(meta_path)]
                )
            self.assertEqual(code, 0)
            self.assertEqual(
                stream.getvalue(),
                "prelum-cli-release: 7 bytes (target/release/prelum)\n"
                "wasm rlibs: 1 files, 9 bytes\n"
                "  x: 9 bytes "
                "(target/wasm32-unknown-unknown/release/deps/libx.rlib)\n"
                "dependencies: 3 total (2 workspace, 1 external)\n",
            )

    def test_text_reports_missing_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta_path = root / "metadata.json"
            write_json(meta_path, metadata_fixture())
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(["--root", str(root), "--metadata", str(meta_path)])
            self.assertEqual(code, 0)
            self.assertEqual(
                stream.getvalue(),
                "prelum-cli-release: missing (target/release/prelum)\n"
                "wasm rlibs: none\n"
                "dependencies: 3 total (2 workspace, 1 external)\n",
            )

    def test_bad_metadata_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = sizes.main(
                    ["--root", str(root), "--metadata", str(root / "missing.json")]
                )
            self.assertEqual(code, 2)
            self.assertIn("sizes:", err.getvalue())

    def test_missing_default_baseline_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta_path = root / "metadata.json"
            write_json(meta_path, metadata_fixture())
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = sizes.main(
                    ["--root", str(root), "--metadata", str(meta_path), "--check"]
                )
            self.assertEqual(code, 2)
            self.assertIn("sizes-baseline.json", err.getvalue())


class BaselineReportTest(unittest.TestCase):
    def test_baseline_snapshot_excludes_current_cli_binary(self):
        snapshot = sizes.baseline_snapshot(
            {
                "artifacts": [
                    {
                        "name": "prelum-cli-release",
                        "path": "target/release/prelum",
                        "present": True,
                        "bytes": 99,
                    }
                ],
                "wasm_rlibs_by_crate": {"a": 10},
                "wasm_rlibs_total_bytes": 10,
                "dependencies": {"total": 3, "workspace": 2, "external": 1},
            }
        )
        self.assertEqual(
            snapshot,
            {
                "schema": 1,
                "wasm_rlibs": {"a": 10},
                "wasm_rlibs_total_bytes": 10,
                "dependencies": {"total": 3, "workspace": 2, "external": 1},
            },
        )
        self.assertNotIn("artifacts", snapshot)

    def test_growth_regression_uses_tolerance(self):
        self.assertIsNone(sizes.growth_regression("x", 100, 104, 0.05))
        self.assertIsNone(sizes.growth_regression("x", 100, 105, 0.05))
        self.assertIsNotNone(sizes.growth_regression("x", 100, 106, 0.05))
        self.assertIsNone(sizes.growth_regression("x", 100, 90, 0.05))
        self.assertIn("unbounded", sizes.growth_regression("x", 0, 1, 0.05))
        with self.assertRaises(ValueError):
            sizes.growth_regression("x", -1, 1, 0.05)

    def test_compare_reports_growth_and_dependency_regressions(self):
        baseline = {
            "wasm_rlibs": {"a": 100, "b": 50},
            "wasm_rlibs_total_bytes": 150,
            "dependencies": {"total": 100, "workspace": 10, "external": 90},
        }
        report = {
            "wasm_rlibs_by_crate": {"a": 106, "b": 52},
            "wasm_rlibs_total_bytes": 158,
            "dependencies": {"total": 110, "workspace": 10, "external": 100},
        }
        result = sizes.compare_report(report, baseline)
        self.assertFalse(result["ok"])
        joined = "\n".join(result["regressions"])
        self.assertIn("wasm rlib a: 100 -> 106", joined)
        self.assertIn("wasm rlibs total: 150 -> 158", joined)
        self.assertIn("dependency total: 100 -> 110", joined)
        self.assertIn("dependency external: 90 -> 100", joined)

    def test_compare_within_tolerance_passes(self):
        baseline = {
            "wasm_rlibs": {"a": 100},
            "wasm_rlibs_total_bytes": 100,
            "dependencies": {"total": 100, "workspace": 10, "external": 90},
        }
        report = {
            "wasm_rlibs_by_crate": {"a": 105},
            "wasm_rlibs_total_bytes": 105,
            "dependencies": {"total": 104, "workspace": 10, "external": 94},
        }
        result = sizes.compare_report(report, baseline, 0.05)
        self.assertTrue(result["ok"])
        self.assertEqual(result["regressions"], [])
        self.assertEqual(result["skips"], [])

    def test_compare_marks_missing_and_new_artifacts_as_visible_skips(self):
        baseline = {
            "wasm_rlibs": {"a": 100},
            "wasm_rlibs_total_bytes": 100,
            "dependencies": {"total": 3, "workspace": 2, "external": 1},
        }
        report = {
            "wasm_rlibs_by_crate": {"b": 20},
            "wasm_rlibs_total_bytes": 20,
            "dependencies": {"total": 3, "workspace": 2, "external": 1},
        }
        result = sizes.compare_report(report, baseline)
        self.assertTrue(result["ok"])
        skips = "\n".join(result["skips"])
        self.assertIn("wasm rlib a: missing (baseline 100 bytes)", skips)
        self.assertIn("wasm rlib b: not in baseline (20 bytes)", skips)

    def test_compare_marks_missing_baseline_fields_as_visible_skips(self):
        result = sizes.compare_report(
            {
                "wasm_rlibs_by_crate": {},
                "wasm_rlibs_total_bytes": 0,
                "dependencies": {},
            },
            {},
        )
        skips = "\n".join(result["skips"])
        self.assertIn("wasm rlibs: missing from baseline", skips)
        self.assertIn("wasm rlibs total: missing from baseline", skips)
        self.assertIn("dependencies: missing from baseline", skips)


class BaselineMainTest(unittest.TestCase):
    def fixture(self, root, *, wasm=None, rlibs=None):
        meta_path = root / "metadata.json"
        write_json(meta_path, metadata_fixture())
        wasm_dir = root / "target/wasm32-unknown-unknown"
        for relative, payload in (rlibs or {}).items():
            path = wasm_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * payload)
        baseline_path = root / "baseline.json"
        if wasm is not None:
            write_json(
                baseline_path,
                {
                    "schema": 1,
                    "wasm_rlibs": wasm,
                    "wasm_rlibs_total_bytes": sum(wasm.values()),
                    "dependencies": {"total": 3, "workspace": 2, "external": 1},
                },
            )
        return meta_path, baseline_path

    def test_baseline_pass_text_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta, baseline = self.fixture(
                root,
                wasm={"alpha": 100, "beta": 50},
                rlibs={
                    "release/deps/libalpha-0123456789abcdef.rlib": 100,
                    "release/deps/libbeta-0123456789abcdef.rlib": 50,
                },
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                    ]
                )
            self.assertEqual(code, 0)
            output = stream.getvalue()
            self.assertIn("baseline check: ok (6 checks, 0 skipped)", output)
            self.assertNotIn("SKIP ", output)
            self.assertNotIn("REGRESSION ", output)

            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            report = json.loads(stream.getvalue())
            self.assertTrue(report["baseline_check"]["ok"])
            self.assertEqual(report["baseline_check"]["regressions"], [])
            self.assertEqual(report["baseline_check"]["skips"], [])

    def test_baseline_growth_above_tolerance_fails_and_respects_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta, baseline = self.fixture(
                root,
                wasm={"alpha": 100},
                rlibs={
                    "release/deps/libalpha-0123456789abcdef.rlib": 106,
                },
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                    ]
                )
            self.assertEqual(code, 1)
            output = stream.getvalue()
            self.assertIn("REGRESSION wasm rlib alpha: 100 -> 106", output)
            self.assertIn("baseline check: FAILED", output)

            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                        "--tolerance",
                        "0.1",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertIn("baseline check: ok", stream.getvalue())

    def test_dependency_regression_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta, baseline = self.fixture(
                root,
                wasm={"alpha": 100},
                rlibs={
                    "release/deps/libalpha-0123456789abcdef.rlib": 100,
                },
            )
            baseline_data = json.loads(baseline.read_text(encoding="utf-8"))
            baseline_data["dependencies"]["total"] = 2
            write_json(baseline, baseline_data)
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                    ]
                )
            self.assertEqual(code, 1)
            output = stream.getvalue()
            self.assertIn("REGRESSION dependency total: 2 -> 3", output)

    def test_missing_wasm_artifacts_are_visible_skips_not_silent_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta, baseline = self.fixture(
                root, wasm={"alpha": 100, "beta": 50}, rlibs={}
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                    ]
                )
            self.assertEqual(code, 0)
            output = stream.getvalue()
            self.assertIn("SKIP wasm rlib alpha: missing", output)
            self.assertIn("SKIP wasm rlib beta: missing", output)
            self.assertIn("SKIP wasm rlibs total: missing", output)
            self.assertIn("baseline check: ok (3 checks, 3 skipped)", output)

            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--baseline",
                        str(baseline),
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            report = json.loads(stream.getvalue())
            self.assertTrue(report["baseline_check"]["ok"])
            self.assertTrue(report["baseline_check"]["skips"])
            self.assertTrue(
                any(
                    "wasm rlib alpha: missing" in skip
                    for skip in report["baseline_check"]["skips"]
                )
            )

    def test_check_uses_default_baseline_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            meta, _ = self.fixture(root)
            baseline = root / "tools/sizes-baseline.json"
            write_json(
                baseline,
                {
                    "schema": 1,
                    "wasm_rlibs": {},
                    "wasm_rlibs_total_bytes": 0,
                    "dependencies": {"total": 3, "workspace": 2, "external": 1},
                },
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = sizes.main(
                    [
                        "--root",
                        str(root),
                        "--metadata",
                        str(meta),
                        "--check",
                        "--json",
                    ]
                )
            self.assertEqual(code, 0)
            report = json.loads(stream.getvalue())
            self.assertEqual(
                report["baseline_check"]["baseline"], "tools/sizes-baseline.json"
            )
            self.assertTrue(report["baseline_check"]["ok"])


class CommittedBaselineTest(unittest.TestCase):
    def test_committed_baseline_has_per_crate_total_and_dependencies(self):
        baseline = json.loads(
            (TOOLS / "sizes-baseline.json").read_text(encoding="utf-8")
        )
        self.assertEqual(baseline["schema"], 1)
        rlibs = baseline["wasm_rlibs"]
        self.assertIsInstance(rlibs, dict)
        self.assertGreaterEqual(len(rlibs), 6)
        for crate, size in rlibs.items():
            self.assertIsInstance(crate, str)
            self.assertIsInstance(size, int)
            self.assertGreater(size, 0)
        self.assertEqual(baseline["wasm_rlibs_total_bytes"], sum(rlibs.values()))
        deps = baseline["dependencies"]
        self.assertEqual(set(deps), {"total", "workspace", "external"})
        self.assertEqual(deps["total"], deps["workspace"] + deps["external"])


if __name__ == "__main__":
    unittest.main()
