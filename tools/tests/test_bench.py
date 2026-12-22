import importlib.util
import json
import pathlib
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent


def load():
    spec = importlib.util.spec_from_file_location("prelum_bench", TOOLS / "bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def report(case, seconds, rss=100, size=10):
    return {
        "results": [
            {
                "case": case,
                "seconds": {"median": seconds},
                "rss_kb": rss,
                "output_bytes": size,
            }
        ]
    }


class BenchCountersTest(unittest.TestCase):
    def test_parses_prelum_timing_line(self):
        bench = load()
        counters = bench.parse_counters(
            "prelum: 123 steps, 4.5ms expanding, save 7, groups 2, assigns 9, scanned 3\n"
        )
        self.assertEqual(
            counters,
            {"steps": 123, "save": 7, "groups": 2, "assigns": 9, "scanned": 3},
        )
        self.assertIsNone(bench.parse_counters("no timing here"))


class BenchCompareTest(unittest.TestCase):
    def test_within_tolerance_passes(self):
        bench = load()
        base = report("doc", 1.0)
        cur = report("doc", 1.049)
        self.assertEqual(bench.compare_reports(cur, base), [])

    def test_timing_and_memory_regressions_are_reported(self):
        bench = load()
        base = report("doc", 1.0, rss=100, size=10)
        cur = report("doc", 1.1, rss=106, size=10)
        problems = bench.compare_reports(cur, base)
        self.assertEqual(len(problems), 2)
        self.assertIn("seconds.median", problems[0])
        self.assertIn("rss_kb", problems[1])

    def test_output_growth_and_zero_baseline(self):
        bench = load()
        base = report("doc", 1.0, size=10)
        cur = report("doc", 1.0, size=11)
        self.assertEqual(len(bench.compare_reports(cur, base)), 1)
        zero_base = report("doc", 0.0)
        self.assertEqual(len(bench.compare_reports(report("doc", 0.1), zero_base)), 1)
        self.assertEqual(bench.compare_reports(report("doc", 0.0), zero_base), [])

    def test_engine_counters_must_match_when_present(self):
        bench = load()
        base = report("doc", 1.0)
        base["results"][0]["counters"] = {"steps": 10, "save": 2}
        cur = report("doc", 1.0)
        cur["results"][0]["counters"] = {"steps": 11, "save": 2}
        problems = bench.compare_reports(cur, base)
        self.assertEqual(problems, ["doc: counter steps 10 -> 11"])

    def test_output_digest_change_is_a_regression_even_with_same_size(self):
        bench = load()
        base = report("doc", 1.0, size=10)
        base["results"][0]["output_sha256"] = "a" * 64
        cur = report("doc", 1.0, size=10)
        cur["results"][0]["output_sha256"] = "b" * 64
        self.assertEqual(
            bench.compare_reports(cur, base), ["doc: output_sha256 changed"]
        )

    def test_a_case_that_becomes_skipped_is_a_regression(self):
        bench = load()
        base = report("doc", 1.0)
        cur = {"results": [{"case": "doc", "skipped": "missing latex format"}]}
        self.assertEqual(
            bench.compare_reports(cur, base),
            ["doc: skipped now (missing latex format)"],
        )

    def test_missing_or_skipped_cases_are_not_failures(self):
        bench = load()
        base = {"results": [{"case": "skip", "skipped": "missing"}]}
        cur = {"results": [{"case": "new", "seconds": {"median": 9}, "rss_kb": 1, "output_bytes": 1},
                           {"case": "skip", "seconds": {"median": 9}, "rss_kb": 1, "output_bytes": 1}]}
        self.assertEqual(bench.compare_reports(cur, base), [])

    def test_output_bytes_are_exact_even_with_generous_tolerance(self):
        bench = load()
        base = report("doc", 1.0, rss=100, size=100)
        cur = report("doc", 1.0, rss=100, size=101)
        problems = bench.compare_reports(cur, base, tolerance=0.5)
        self.assertEqual(problems, ["doc: output_bytes 100 -> 101"])

    def test_baseline_tolerance_field_is_used(self):
        bench = load()
        base = report("doc", 1.0)
        base["tolerance"] = 0.2
        self.assertEqual(bench.compare_reports(report("doc", 1.15), base), [])
        self.assertEqual(len(bench.compare_reports(report("doc", 1.25), base)), 1)

    def test_per_metric_tolerances_override_baseline_tolerance(self):
        bench = load()
        base = report("doc", 1.0, rss=100)
        base["tolerance"] = 0.5
        base["tolerances"] = {"seconds.median": 0.25, "rss_kb": 0.05}
        self.assertEqual(bench.compare_reports(report("doc", 1.2, rss=105), base), [])
        problems = bench.compare_reports(report("doc", 1.2, rss=110), base)
        self.assertEqual(len(problems), 1)
        self.assertIn("rss_kb", problems[0])

    def test_cli_metric_tolerance_overrides_take_precedence(self):
        bench = load()
        base = report("doc", 1.0, rss=100)
        base["tolerances"] = {"seconds.median": 0.5, "rss_kb": 0.5}
        cur = report("doc", 1.1, rss=110)
        problems = bench.compare_reports(
            cur, base, tolerances={"seconds.median": 0.05, "rss_kb": 0.05}
        )
        self.assertEqual(len(problems), 2)
        self.assertEqual(
            bench.compare_reports(cur, base, tolerance=0.05, tolerances={"rss_kb": 0.5}),
            ["doc: seconds.median 1.0 -> 1.1 (+10.0%)"],
        )

    def test_extra_or_missing_counter_keys_are_regressions(self):
        bench = load()
        base = report("doc", 1.0)
        base["results"][0]["counters"] = {"steps": 10}
        cur = report("doc", 1.0)
        cur["results"][0]["counters"] = {"steps": 10, "parsed": 1}
        self.assertEqual(
            bench.compare_reports(cur, base),
            ["doc: counter parsed None -> 1"],
        )


class BenchBaselineSchemaTest(unittest.TestCase):
    def write(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_loads_schema_one_baseline_with_metadata_and_tolerances(self):
        bench = load()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            data = {
                "schema": 1,
                "cli": "/bin/prelum",
                "metadata": {
                    "engine_sha256": "a" * 64,
                    "engine_version": "prelum 0.0.1",
                },
                "tolerance": 0.05,
                "tolerances": {"seconds.median": 0.2, "rss_kb": 0.1},
                "results": [report("doc", 1.0)["results"][0]],
            }
            self.write(path, data)
            self.assertEqual(bench.load_baseline(path), data)

    def test_rejects_missing_or_wrong_schema(self):
        bench = load()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            for data in (
                {"results": []},
                {"schema": 2, "results": []},
                {"schema": 1, "results": "nope"},
                {"schema": 1, "results": [{}]},
            ):
                self.write(path, data)
                with self.assertRaises(ValueError):
                    bench.load_baseline(path)

    def test_rejects_invalid_tolerances_and_bad_json(self):
        bench = load()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "baseline.json"
            for data in (
                {"schema": 1, "results": [], "tolerance": -0.1},
                {"schema": 1, "results": [], "tolerance": True},
                {"schema": 1, "results": [], "tolerances": []},
                {"schema": 1, "results": [], "tolerances": {"output_bytes": 0.1}},
                {"schema": 1, "results": [], "tolerances": {"rss_kb": -1}},
            ):
                self.write(path, data)
                with self.assertRaises(ValueError):
                    bench.load_baseline(path)
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                bench.load_baseline(path)


class CommittedBaselineTest(unittest.TestCase):
    def test_committed_baseline_schema_and_metadata(self):
        bench = load()
        path = TOOLS / "bench-baseline.json"
        self.assertTrue(path.is_file(), f"missing committed baseline {path}")
        baseline = bench.load_baseline(path)
        self.assertEqual(baseline["schema"], 1)
        self.assertIn("tolerance", baseline)
        self.assertIn("tolerances", baseline)
        metadata = baseline["metadata"]
        self.assertEqual(len(metadata["engine_sha256"]), 64)
        int(metadata["engine_sha256"], 16)
        self.assertGreater(metadata["engine_bytes"], 0)
        self.assertIn("prelum", metadata["engine_version"])
        self.assertGreaterEqual(metadata["runs"], 3)
        self.assertIn("target/release/prelum", baseline["cli"])
        cases = {result["case"]: result for result in baseline["results"]}
        self.assertEqual(
            set(cases), {"generated-dvi", "generated-svg", "article-dvi"}
        )
        for result in cases.values():
            self.assertEqual(result["exit_code"], 0)
            self.assertGreater(result["seconds"]["median"], 0)
            self.assertGreater(result["rss_kb"], 0)
            self.assertGreater(result["output_bytes"], 0)
            self.assertEqual(len(result["output_sha256"]), 64)
            self.assertEqual(
                set(result["counters"]),
                {"steps", "save", "groups", "assigns", "scanned"},
            )


if __name__ == "__main__":
    unittest.main()
