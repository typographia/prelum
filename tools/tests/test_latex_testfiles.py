import contextlib
import importlib.util
import io
import pathlib
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

import texref

spec = importlib.util.spec_from_file_location("latex_testfiles", TOOLS / "latex-testfiles.py")
ltf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ltf)


def captured(function, *args, **kwargs):
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = function(*args, **kwargs)
    return code, stream.getvalue()


class LuaValueTest(unittest.TestCase):
    def test_strings_numbers_and_identifiers(self):
        env = {"maindir": ".."}
        self.assertEqual(ltf.eval_lua_value('"testfiles"', env), "testfiles")
        self.assertEqual(ltf.eval_lua_value("2", env), 2)
        self.assertEqual(ltf.eval_lua_value("maindir", env), "..")
        self.assertIsNone(ltf.eval_lua_value("unknown", env))

    def test_concat_and_tables(self):
        env = {"maindir": ".."}
        self.assertEqual(ltf.eval_lua_value('maindir .. "/support"', env), "../support")
        self.assertEqual(
            ltf.eval_lua_value('{"pdftex", "xetex"}', env), ["pdftex", "xetex"]
        )
        self.assertEqual(
            ltf.eval_lua_value('{maindir .. "/required/tools"}', env),
            ["../required/tools"],
        )

    def test_multiline_table_is_skipped_not_guessed(self):
        values = ltf.parse_lua_assignments(
            'checkengines = {"pdftex"}\nfoo =\n  {\n  "a",\n  }\n', {}
        )
        self.assertEqual(values, {"checkengines": ["pdftex"]})

    def test_comment_stripping_respects_strings(self):
        self.assertEqual(ltf.strip_lua_comment('x = "a--b" -- comment'), 'x = "a--b" ')
        values = ltf.parse_lua_assignments('testfiledir = "testfiles" -- here\n', {})
        self.assertEqual(values, {"testfiledir": "testfiles"})


class ConfigTest(unittest.TestCase):
    def make_tree(self, root: pathlib.Path):
        (root / "testfiles").mkdir()
        (root / "testfiles" / "alpha.lvt").write_text("\\END\n", encoding="utf-8")
        (root / "testfiles" / "alpha.tlg").write_text("out\n", encoding="utf-8")
        (root / "testfiles" / "alpha.xetex.tlg").write_text("xe\n", encoding="utf-8")
        (root / "testfiles-1run").mkdir()
        (root / "testfiles-1run" / "one.lvt").write_text("\\END\n", encoding="utf-8")
        (root / "build.lua").write_text(
            'maindir = ".."\n'
            'testsuppdir = "testfiles/helpers"\n'
            'checkdeps = { maindir .. "/required/firstaid" }\n'
            "checkconfigs = {\n"
            '  "build",\n'
            '  "config-1run",\n'
            "}\n",
            encoding="utf-8",
        )
        (root / "config-1run.lua").write_text(
            'checksearch  = false\ntestfiledir  = "testfiles-1run"\ncheckruns     = 1\n',
            encoding="utf-8",
        )
        (root / "config-xetex.lua").write_text(
            'checkengines = {"xetex", "luatex"}\nstdengine = "xetex"\n',
            encoding="utf-8",
        )

    def test_defaults_and_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            build = ltf.load_config(root, "build")
            self.assertEqual(build["testfiledir"], "testfiles")
            self.assertEqual(build["testsuppdir"], "testfiles/helpers")
            self.assertEqual(build["checkruns"], 2)
            self.assertEqual(build["checkengines"], ["pdftex", "xetex", "luatex"])
            self.assertEqual(build["stdengine"], "pdftex")

            one = ltf.load_config(root, "config-1run")
            self.assertEqual(one["testfiledir"], "testfiles-1run")
            self.assertEqual(one["checkruns"], 1)
            self.assertEqual(one["testsuppdir"], "testfiles/helpers")

            xe = ltf.load_config(root, "config-xetex")
            self.assertEqual(xe["checkengines"], ["xetex", "luatex"])
            self.assertEqual(xe["stdengine"], "xetex")

    def test_short_config_name_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            self.assertEqual(ltf.load_config(root, "1run")["testfiledir"], "testfiles-1run")
            with self.assertRaises(ltf.ConfigError):
                ltf.load_config(root, "missing")

    def test_discovery_filters_unsupported_engines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            settings, testdir, support, cases, skipped = ltf.discover_cases(root, "config-xetex")
            self.assertEqual([case[0] for case in cases], ["config-xetex:alpha:xetex"])
            self.assertEqual(skipped, ["luatex"])
            self.assertEqual(support, root / "testfiles/helpers")

    def test_expected_transcript_selection_prefers_engine_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            testdir = root / "testfiles"
            self.assertTrue((testdir / "alpha.xetex.tlg").exists())
            self.assertTrue((testdir / "alpha.tlg").exists())


class CompareTest(unittest.TestCase):
    def test_body_and_normalization_compare_equal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            expected = root / "t.tlg"
            expected.write_text(
                "This is a generated file.\n"
                "Don't change this file in any respect.\n"
                "Package: demo 2024-01-02 v1.0\n"
                "on input line 12\n",
                encoding="utf-8",
            )
            log = (
                "prefix\n"
                "START-TEST-LOG\n\n"
                "This is a generated file.\n\n"
                "Don't change this file in any respect.\n\n"
                "Package: demo 2025-02-03 v2.4\n"
                f"on input line 34\n{root}/x prints\n"
                "END-TEST-LOG\n"
            )
            passed, reason = ltf.compare_log(log, expected, root, [])
            self.assertFalse(passed)
            self.assertIn("line 3:", reason)
            log = log.replace(f"{root}/x prints\n", "")
            passed, reason = ltf.compare_log(log, expected, root, [])
            self.assertTrue(passed, reason)

    def test_missing_marker_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            expected = root / "t.tlg"
            expected.write_text("Don't change this file in any respect.\nx\n", encoding="utf-8")
            passed, reason = ltf.compare_log("no marker\n", expected, root, [])
            self.assertFalse(passed)
            self.assertIn("START-TEST-LOG", reason)


class PrepareTest(unittest.TestCase):
    def test_support_and_stem_files_are_copied_without_transcripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            testdir = root / "tests"
            support = testdir / "helpers"
            testdir.mkdir()
            support.mkdir()
            (support / "helper.tex").write_text("help\n", encoding="utf-8")
            (testdir / "alpha.lvt").write_text("lvt\n", encoding="utf-8")
            (testdir / "alpha.tlg").write_text("tlg\n", encoding="utf-8")
            (testdir / "alpha.xetex.tlg").write_text("xe\n", encoding="utf-8")
            (testdir / "alpha.sty").write_text("sty\n", encoding="utf-8")
            (testdir / "beta.sty").write_text("beta\n", encoding="utf-8")
            work = root / "work"
            ltf.prepare_test(work, "alpha", testdir, support)
            names = sorted(path.name for path in work.iterdir())
            self.assertEqual(names, ["alpha.lvt", "alpha.sty", "helper.tex"])
            self.assertEqual((work / "alpha.lvt").read_text(encoding="utf-8"), "lvt\n")
            self.assertFalse((work / "alpha.tlg").exists())


class ReferenceFilesTest(unittest.TestCase):
    def test_packages_classes_and_inputs_are_named(self):
        text = (
            "\\documentclass[11pt]{article}\n"
            "\\usepackage[demo]{graphicx,amsmath}\n"
            "\\RequirePackage{expl3}\n"
            "\\input{test2e}\n"
            "\\input foo.bar.eps\n"
        )
        self.assertEqual(
            ltf.referenced_files(text),
            [
                "graphicx.sty",
                "amsmath.sty",
                "expl3.sty",
                "article.cls",
                "test2e.tex",
                "foo.bar.eps",
            ],
        )

    def test_duplicate_names_are_reported_once(self):
        self.assertEqual(
            ltf.referenced_files("\\usepackage{x}\\usepackage{x}\\input{x}"),
            ["x.sty", "x.tex"],
        )


class BudgetTest(unittest.TestCase):
    def test_case_id_shape(self):
        self.assertEqual(ltf.case_id("build", "alpha", "pdftex"), "build:alpha:pdftex")
        self.assertEqual(
            ltf.case_id("build", "alpha", "pdftex", "amsmath"),
            "amsmath:build:alpha:pdftex",
        )

    def test_default_configs_are_known_configs(self):
        for config in ltf.DEFAULT_CONFIGS:
            self.assertIn(config, ltf.ALL_CONFIGS)

    def test_bundle_resolution(self):
        self.assertEqual(ltf.resolve_bundle("base"), (ltf.BASE, "base"))
        self.assertEqual(
            ltf.resolve_bundle("required/amsmath"), (ltf.LATEX / "required/amsmath", "amsmath")
        )
        self.assertEqual(
            ltf.resolve_bundle("tools"), (ltf.LATEX / "required/tools", "tools")
        )
        self.assertIn("required/amsmath", ltf.DEFAULT_BUNDLES)

    def test_required_bundle_discovery_uses_its_own_build_lua(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "required" / "demo"
            (root / "testfiles").mkdir(parents=True)
            (root / "testfiles" / "demo-test.lvt").write_text("\\END\n", encoding="utf-8")
            (root / "build.lua").write_text(
                'maindir = "../.."\ncheckengines = {"etex", "xetex"}\n', encoding="utf-8"
            )
            settings, testdir, support, cases, skipped = ltf.discover_cases(root, "build", "demo")
            self.assertEqual(testdir, (root / "testfiles").resolve())
            self.assertEqual(
                [case[0] for case in cases],
                ["demo:build:demo-test:etex", "demo:build:demo-test:xetex"],
            )
            self.assertEqual(skipped, [])


if __name__ == "__main__":
    unittest.main()
