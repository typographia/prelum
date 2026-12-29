import contextlib
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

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

    def test_missing_checkdeps_falls_back_to_base_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = pathlib.Path(tmp)
            base = parent / "base"
            base.mkdir()
            bundle = parent / "required" / "cyrillic"
            bundle.mkdir(parents=True)
            (bundle / "build.lua").write_text(
                'maindir = "../.."\n',
                encoding="utf-8",
            )
            config = ltf.load_config(bundle, "build")
            self.assertEqual(config["checkdeps"], [base.resolve()])

    def test_discovery_filters_unsupported_engines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            settings, testdir, support, cases, skipped = ltf.discover_cases(root, "config-xetex")
            self.assertEqual([case[0] for case in cases], ["config-xetex:alpha:xetex"])
            self.assertEqual(skipped, ["luatex"])
            self.assertEqual(support, root / "testfiles/helpers")

    def test_luatex_only_config_is_discovered_and_mixed_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.make_tree(root)
            (root / "config-luatex.lua").write_text(
                'checkengines = {"luatex"}\nstdengine = "luatex"\n',
                encoding="utf-8",
            )
            settings, testdir, support, cases, skipped = ltf.discover_cases(
                root, "config-luatex"
            )
            self.assertEqual([case[0] for case in cases], ["config-luatex:alpha:luatex"])
            self.assertEqual(skipped, [])
            settings, testdir, support, cases, skipped = ltf.discover_cases(
                root, "config-xetex", include_luatex=True
            )
            self.assertEqual(
                [case[0] for case in cases],
                ["config-xetex:alpha:xetex", "config-xetex:alpha:luatex"],
            )
            self.assertEqual(skipped, [])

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

    def test_missing_marker_compares_an_empty_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            expected = root / "t.tlg"
            expected.write_text("", encoding="utf-8")
            passed, reason = ltf.compare_log("no marker\n", expected, root, [])
            self.assertTrue(passed, reason)
            expected.write_text("Don't change this file in any respect.\nx\n", encoding="utf-8")
            passed, reason = ltf.compare_log("no marker\n", expected, root, [])
            self.assertFalse(passed)
            self.assertIn("line 1:", reason)

    def test_external_input_names_match_l3build_parent_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            expected = root / "t.tlg"
            expected.write_text(
                "This is a generated file.\n"
                "Don't change this file in any respect.\n"
                "(../pdfmanagement-init.sty body\n",
                encoding="utf-8",
            )
            log = (
                "START-TEST-LOG\n"
                "This is a generated file.\n"
                "Don't change this file in any respect.\n"
                "(./pdfmanagement-init.sty body\n"
                "END-TEST-LOG\n"
            )
            passed, _ = ltf.compare_log(log, expected, root, [])
            self.assertFalse(passed)
            passed, reason = ltf.compare_log(
                log,
                expected,
                root,
                [],
                external_names={"pdfmanagement-init.sty"},
            )
            self.assertTrue(passed, reason)


class FormatTest(unittest.TestCase):
    def header(self, personality_byte):
        return ltf.FORMAT_MAGIC + b"\x00\x00\x00\x0d" + b"\x00" * 8 + bytes([personality_byte])

    def test_format_path_is_per_personality(self):
        work = pathlib.Path("/tmp/work")
        self.assertEqual(ltf.format_path(work, "pdftex"), work / "latex.fmt")
        self.assertEqual(ltf.format_path(work, "etex"), work / "latex.fmt")
        self.assertEqual(
            ltf.format_path(work, "pdftex", pdflatex=False), work / "latex-dvi.fmt"
        )
        self.assertEqual(
            ltf.format_path(work, "etex", pdflatex=False), work / "latex-dvi.fmt"
        )
        self.assertEqual(ltf.format_path(work, "xetex"), work / "latex-xetex.fmt")
        self.assertEqual(
            ltf.format_path(work, "xetex", pdflatex=False), work / "latex-xetex.fmt"
        )
        self.assertEqual(ltf.format_path(work, "luatex"), work / "latex-luatex.fmt")

    def test_format_personality_reads_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            path = root / "latex-xetex.fmt"
            path.write_bytes(self.header(1))
            self.assertEqual(ltf.format_personality(path), "xetex")
            path.write_bytes(self.header(2))
            self.assertEqual(ltf.format_personality(path), "luatex")
            self.assertIsNone(ltf.format_personality(root / "missing.fmt"))
            path.write_bytes(b"not a format at all")
            self.assertIsNone(ltf.format_personality(path))

    def test_format_is_current_checks_personality_and_newness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            source = root / "latex.ltx"
            source.write_text("\\relax\n", encoding="utf-8")
            fmt = root / "latex-xetex.fmt"
            fmt.write_bytes(self.header(1))
            os.utime(source, ns=(1_000_000_000, 1_000_000_000))
            os.utime(fmt, ns=(2_000_000_000, 2_000_000_000))
            self.assertTrue(ltf.format_is_current(fmt, "xetex", [source]))
            self.assertFalse(ltf.format_is_current(fmt, "pdftex", [source]))
            os.utime(source, ns=(3_000_000_000, 3_000_000_000))
            self.assertFalse(ltf.format_is_current(fmt, "xetex", [source]))

    def test_format_inputs_match_tracks_input_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fmt = root / "latex.fmt"
            fmt.write_bytes(self.header(1))
            generated = root / "generated"
            support = root / "support"
            self.assertFalse(ltf.format_inputs_match(fmt, [generated, support]))
            ltf.format_inputs_stamp(fmt).write_text(
                f"{generated}\n{support}", encoding="utf-8"
            )
            self.assertTrue(ltf.format_inputs_match(fmt, [generated, support]))
            self.assertFalse(ltf.format_inputs_match(fmt, [support, generated]))

    def test_build_format_uses_personality_specific_args_and_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            work = root / "work"
            calls = []

            def fake_run(binary, args, timeout=None, cwd=None):
                calls.append(list(args))
                jobname = args[args.index("--jobname") + 1]
                directory = pathlib.Path(
                    args[args.index("--output-directory") + 1]
                )
                if "--personality" in args:
                    personality = args[args.index("--personality") + 1]
                    byte = {"xetex": 1, "luatex": 2}.get(personality, 0)
                else:
                    byte = 0
                (directory / f"{jobname}.fmt").write_bytes(self.header(byte))
                return ltf.texref.RunRecord(1, "diagnostics", "")

            with mock.patch.object(ltf.texref, "run", side_effect=fake_run):
                ok, reason = ltf.build_format(
                    pathlib.Path("prelum"),
                    latex_dir,
                    work,
                    [],
                    [],
                    10.0,
                    personality="xetex",
                )
            self.assertTrue(ok, reason)
            self.assertEqual(
                calls[0],
                [
                    "--personality",
                    "xetex",
                    "-ini",
                    str(work / "l3build-epoch.ini"),
                    "--output-directory",
                    str(work),
                    "--jobname",
                    "latex-xetex",
                ],
            )
            self.assertEqual(ltf.format_personality(work / "latex-xetex.fmt"), "xetex")

    def test_build_format_luatex_uses_personality_lua_and_stem(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            work = root / "work"
            calls = []

            def fake_run(binary, args, timeout=None, cwd=None):
                calls.append(list(args))
                jobname = args[args.index("--jobname") + 1]
                directory = pathlib.Path(
                    args[args.index("--output-directory") + 1]
                )
                (directory / f"{jobname}.fmt").write_bytes(self.header(2))
                return ltf.texref.RunRecord(0, "", "")

            with mock.patch.object(ltf.texref, "run", side_effect=fake_run):
                ok, reason = ltf.build_format(
                    pathlib.Path("prelum"),
                    latex_dir,
                    work,
                    [],
                    [],
                    10.0,
                    personality="luatex",
                )
            self.assertTrue(ok, reason)
            self.assertEqual(
                calls[0],
                [
                    "--personality",
                    "luatex",
                    "--lua",
                    "-ini",
                    str(work / "l3build-epoch.ini"),
                    "--output-directory",
                    str(work),
                    "--jobname",
                    "latex-luatex",
                ],
            )
            self.assertEqual(ltf.format_personality(work / "latex-luatex.fmt"), "luatex")

    def test_format_source_pdftex_loads_pdftexconfig_before_latex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            tex_src = root / "texmf" / "tex"
            ini = tex_src / "generic" / "tex-ini-files"
            ini.mkdir(parents=True)
            (ini / "pdftexconfig.tex").write_text("\\pdfoutput=1\n", encoding="ascii")
            work = root / "work"
            with mock.patch.object(ltf, "TEX_SRC", tex_src):
                source = ltf.format_source(latex_dir, work, "pdftex")
                again = ltf.format_source(latex_dir, work, "pdftex")
                self.assertEqual(
                    ltf.format_source(latex_dir, work, "xetex"),
                    work / "l3build-epoch.ini",
                )
            self.assertEqual(source, work / "pdflatex.ini")
            self.assertEqual(again, source)
            self.assertEqual(
                source.read_text(encoding="ascii"),
                "% generated from pdftexconfig.tex + latex.ltx\n"
                "\\year=2016\\month=5\\day=20\\time=540\n"
                "\\input pdftexconfig.tex\n"
                "\\input latex.ltx\n"
                "\\endinput\n",
            )
            self.assertEqual(
                (work / "l3build-epoch.ini").read_text(encoding="ascii"),
                "% generated from latex.ltx with l3build's fixed epoch\n"
                "\\year=2016\\month=5\\day=20\\time=540\n"
                "\\input latex.ltx\n"
                "\\endinput\n",
            )
            self.assertEqual(
                (work / "pdftexconfig.tex").read_text(encoding="ascii"),
                "\\pdfoutput=1\n",
            )

    def test_format_source_without_pdftexconfig_falls_back_to_latex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            with mock.patch.object(ltf, "TEX_SRC", root / "missing"):
                self.assertEqual(
                    ltf.format_source(latex_dir, root / "work", "pdftex"),
                    latex_dir / "latex.ltx",
                )

    def test_pdflatex_format_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            self.assertEqual(
                ltf.format_source(
                    latex_dir, root / "work", "pdftex", pdflatex=False
                ),
                root / "work" / "l3build-epoch.ini",
            )
            self.assertEqual(
                ltf.use_pdflatex_format("auto", ltf.DEFAULT_BUNDLES), True
            )
            self.assertEqual(
                ltf.use_pdflatex_format("auto", ["required/latex-lab"]), True
            )
            self.assertEqual(ltf.use_pdflatex_format("on", ["base"]), True)
            self.assertEqual(ltf.use_pdflatex_format("off", ["required/firstaid"]), False)
            self.assertEqual(ltf.engine_uses_pdflatex("pdftex", True), True)
            self.assertEqual(ltf.engine_uses_pdflatex("etex", True), False)
            self.assertEqual(ltf.engine_uses_pdflatex("xetex", True), False)
            self.assertEqual(ltf.engine_uses_pdflatex("pdftex", False), False)
            with self.assertRaises(ValueError):
                ltf.use_pdflatex_format("maybe", ["required/firstaid"])

    def test_build_format_pdftex_uses_generated_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            tex_src = root / "texmf" / "tex"
            ini = tex_src / "generic" / "tex-ini-files"
            ini.mkdir(parents=True)
            (ini / "pdftexconfig.tex").write_text("\\pdfoutput=1\n", encoding="ascii")
            work = root / "work"
            calls = []

            def fake_run(binary, args, timeout=None, cwd=None):
                calls.append((list(args), timeout))
                jobname = args[args.index("--jobname") + 1]
                directory = pathlib.Path(
                    args[args.index("--output-directory") + 1]
                )
                (directory / f"{jobname}.fmt").write_bytes(self.header(0))
                return ltf.texref.RunRecord(0, "", "")

            with mock.patch.object(ltf, "TEX_SRC", tex_src):
                with mock.patch.object(ltf.texref, "run", side_effect=fake_run):
                    ok, reason = ltf.build_format(
                        pathlib.Path("prelum"),
                        latex_dir,
                        work,
                        [],
                        [],
                        42.0,
                        personality="pdftex",
                    )
            self.assertTrue(ok, reason)
            args, timeout = calls[0]
            self.assertEqual(args[args.index("-ini") + 1], str(work / "pdflatex.ini"))
            self.assertEqual(timeout, 42.0)
            self.assertEqual(ltf.format_personality(work / "latex.fmt"), "pdftex")

    def test_build_format_bare_pdftex_uses_dvi_format_name_and_latex_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            work = root / "work"
            calls = []

            def fake_run(binary, args, timeout=None, cwd=None):
                calls.append(list(args))
                jobname = args[args.index("--jobname") + 1]
                directory = pathlib.Path(
                    args[args.index("--output-directory") + 1]
                )
                (directory / f"{jobname}.fmt").write_bytes(self.header(0))
                return ltf.texref.RunRecord(0, "", "")

            with mock.patch.object(ltf.texref, "run", side_effect=fake_run):
                ok, reason = ltf.build_format(
                    pathlib.Path("prelum"),
                    latex_dir,
                    work,
                    [],
                    [],
                    42.0,
                    personality="pdftex",
                    pdflatex=False,
                )
            self.assertTrue(ok, reason)
            args = calls[0]
            self.assertEqual(
                args[args.index("-ini") + 1],
                str(work / "l3build-epoch.ini"),
            )
            self.assertEqual(args[args.index("--jobname") + 1], "latex-dvi")
            self.assertEqual(
                ltf.format_personality(work / "latex-dvi.fmt"), "pdftex"
            )

    def test_format_dependencies_include_pdftex_wrapper_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            latex_dir.mkdir()
            (latex_dir / "latex.ltx").write_text("\\relax\n", encoding="utf-8")
            tex_src = root / "texmf" / "tex"
            ini = tex_src / "generic" / "tex-ini-files"
            ini.mkdir(parents=True)
            (ini / "pdftexconfig.tex").write_text("\\pdfoutput=1\n", encoding="ascii")
            work = root / "work"
            binary = root / "prelum"
            with mock.patch.object(ltf, "TEX_SRC", tex_src):
                pdf_sources = ltf.format_dependencies(
                    latex_dir, work, "pdftex", binary
                )
                xe_sources = ltf.format_dependencies(
                    latex_dir, work, "xetex", binary
                )
            self.assertIn(work / "pdflatex.ini", pdf_sources)
            self.assertIn(work / "pdftexconfig.tex", pdf_sources)
            self.assertEqual(
                xe_sources,
                [latex_dir / "latex.ltx", binary, work / "l3build-epoch.ini"],
            )

    def test_run_case_luatex_passes_personality_and_lua(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            testdir = root / "tests"
            support = root / "support"
            testdir.mkdir()
            support.mkdir()
            (testdir / "alpha.lvt").write_text("\\END\n", encoding="utf-8")
            (testdir / "alpha.tlg").write_text(
                "Don't change this file in any respect.\nbody\n", encoding="utf-8"
            )
            fmt = root / "latex-luatex.fmt"
            fmt.write_bytes(self.header(2))
            calls = []

            def fake_run(binary, args, **kwargs):
                calls.append(list(args))
                directory = pathlib.Path(
                    args[args.index("--output-directory") + 1]
                )
                stem = args[args.index("--jobname") + 1]
                (directory / f"{stem}.log").write_text(
                    "START-TEST-LOG\n"
                    "This is a generated file.\n"
                    "Don't change this file in any respect.\n"
                    "body\n"
                    "END-TEST-LOG\n",
                    encoding="utf-8",
                )
                return ltf.texref.RunRecord(0, "", "")

            with mock.patch.object(ltf.texref, "run", side_effect=fake_run):
                ident, reason = ltf.run_case(
                    ("config:alpha:luatex", "base", "build", "alpha", "luatex"),
                    binary=pathlib.Path("prelum"),
                    fmt=fmt,
                    tests_root=root / "work",
                    testdir=testdir,
                    support=support,
                    inputs=[],
                    fonts=[],
                    checkruns=1,
                    timeout=10.0,
                )
            self.assertEqual(ident, "config:alpha:luatex")
            self.assertIsNone(reason, reason)
            args = calls[0]
            self.assertEqual(args[args.index("--personality") + 1], "luatex")
            self.assertIn("--lua", args)

    def test_transitive_dependencies_add_their_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            first = root / "first.sty"
            second = root / "second.sty"
            first.write_text("\\RequirePackage{second}\n", encoding="utf-8")
            second.write_text("no dependencies\n", encoding="utf-8")
            cache = {"second.sty": second}

            def fake_resolve(names, kpse, cache=None):
                found = {}
                for name in names:
                    found[name] = cache.get(name) if cache is not None else None
                return found

            with mock.patch.object(ltf, "resolve_via_kpsewhich", side_effect=fake_resolve):
                dirs = ltf.resolve_dependency_dirs([first], "kpsewhich", cache)
            self.assertEqual(dirs, [root.resolve()])

    def test_lua_feature_reason_reports_missing_feature(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            missing = root / "missing-lua"
            missing.write_text(
                "#!/usr/bin/env python3\n"
                "print('prelum: --lua needs a build with the `lua` feature')\n",
                encoding="utf-8",
            )
            missing.chmod(0o755)
            reason = ltf.lua_feature_reason(missing, timeout=10.0)
            self.assertIsNotNone(reason)
            self.assertIn("lua", reason)
            present = root / "with-lua"
            present.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            present.chmod(0o755)
            self.assertIsNone(ltf.lua_feature_reason(present, timeout=10.0))

    def test_generic_font_discovery_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            extra = root / "public" / "amsfonts" / "cmextra"
            lm = root / "public" / "lm"
            extra.mkdir(parents=True)
            lm.mkdir(parents=True)
            (extra / "cmex7.tfm").write_bytes(b"tfm")
            (lm / "ec-lmr10.tfm").write_bytes(b"tfm")
            self.assertEqual(
                ltf.font_dirs([], roots=[root]),
                [extra.resolve(), lm.resolve()],
            )

    def test_font_dirs_add_opentype_roots_without_explicit_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tfm = root / "tfm"
            otf = root / "otf"
            tfm.mkdir()
            otf.mkdir()
            (otf / "lmroman10-regular.otf").write_bytes(b"otf")
            with (
                mock.patch.object(ltf.texref, "tfm_font_dirs", return_value=[tfm]),
                mock.patch.object(ltf, "OPEN_TYPE_ROOTS", (str(otf),)),
            ):
                self.assertEqual(ltf.font_dirs([]), [tfm, otf.resolve()])

    def test_format_inputs_put_support_before_generated_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex = root / "latex"
            work = root / "work"
            support = root / "support"
            for directory in (latex, work, support):
                directory.mkdir()
            dirs = ltf.latex_inputs(latex, work, [support], extra_first=True)
            self.assertEqual(dirs[0], work)
            self.assertLess(dirs.index(support), dirs.index(latex))


class ExternalNamesTest(unittest.TestCase):
    def test_external_file_names_exclude_local_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            external_a = root / "external-a"
            external_b = root / "external-b"
            local = root / "local"
            for directory in (external_a, external_b, local):
                directory.mkdir()
            (external_a / "pdfmanagement-init.sty").write_text("x\n", encoding="utf-8")
            (external_a / "shared.sty").write_text("x\n", encoding="utf-8")
            (external_b / "tagpdf-base.sty").write_text("x\n", encoding="utf-8")
            (local / "shared.sty").write_text("x\n", encoding="utf-8")
            (local / "article.cls").write_text("x\n", encoding="utf-8")
            self.assertEqual(
                ltf.external_file_names([external_a, external_b], [local, root / "missing"]),
                frozenset({"pdfmanagement-init.sty", "tagpdf-base.sty"}),
            )


class TimeoutTest(unittest.TestCase):
    @staticmethod
    def args(timeout=300.0, build_timeout=None, run_timeout=None):
        return mock.Mock(
            timeout=timeout,
            build_timeout=build_timeout,
            run_timeout=run_timeout,
        )

    def test_timeout_settings_fall_back_to_timeout(self):
        self.assertEqual(ltf.timeout_settings(self.args()), (300.0, 300.0))
        self.assertEqual(
            ltf.timeout_settings(self.args(build_timeout=120.0, run_timeout=15.0)),
            (120.0, 15.0),
        )
        self.assertEqual(
            ltf.timeout_settings(self.args(timeout=7.0, run_timeout=2.0)),
            (7.0, 2.0),
        )


class CliPathTest(unittest.TestCase):
    def test_relative_cli_path_is_resolved(self):
        relative = pathlib.Path("tools") / "missing-prelum"
        self.assertEqual(
            ltf.cli(str(relative)),
            (pathlib.Path.cwd() / relative).resolve(),
        )
        absolute = pathlib.Path("/tmp/prelum-cli")
        self.assertEqual(ltf.cli(str(absolute)), absolute)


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

    def test_filecontents_leftovers_follow_l3build_test_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            testdir = root / "tests"
            support = testdir / "helpers"
            testdir.mkdir()
            support.mkdir()
            (testdir / "alpha.lvt").write_text(
                "\\begin{filecontents}{shared.sty}\nfirst\n\\end{filecontents}\n"
                "\\begin{filecontents}{drop.tst}\nignored\n\\end{filecontents}\n"
                "\\begin{filecontents}[force]{forced.sty}\nold\n\\end{filecontents}\n"
                "\\begin{filecontents}{\\jobname-j.sty}\njob\n\\end{filecontents}\n"
                "\\begin{filecontents*}{star.sty}\nstar\n\\end{filecontents*}\n"
                "\\begin{filecontents*}{\"one two three\"}\nflat\n\\end{filecontents*}\n",
                encoding="utf-8",
            )
            (testdir / "beta.lvt").write_text(
                "\\begin{filecontents}{shared.sty}\nsecond\n\\end{filecontents}\n"
                "\\begin{filecontents}[force]{forced.sty}\nfinal\n\\end{filecontents}\n",
                encoding="utf-8",
            )
            (testdir / "gamma.lvt").write_text("\\END\n", encoding="utf-8")

            self.assertEqual(
                ltf.filecontents_leftovers(testdir, "alpha", ("*.tst",)), []
            )
            beta = dict(ltf.filecontents_leftovers(testdir, "beta", ("*.tst",)))
            self.assertEqual(
                set(beta),
                {
                    "shared.sty",
                    "forced.sty",
                    "alpha-j.sty",
                    "star.sty",
                    "one two three.tex",
                },
            )
            self.assertIn("first\n", beta["shared.sty"])
            self.assertIn("old\n", beta["forced.sty"])
            self.assertIn("job\n", beta["alpha-j.sty"])
            self.assertEqual(beta["star.sty"], "star\n")
            self.assertEqual(beta["one two three.tex"], "flat\n")
            self.assertNotIn("drop.tst", beta)

            gamma = dict(ltf.filecontents_leftovers(testdir, "gamma", ("*.tst",)))
            self.assertIn("first\n", gamma["shared.sty"])
            self.assertIn("final\n", gamma["forced.sty"])

            work = root / "work"
            ltf.prepare_test(work, "gamma", testdir, support, dynamicfiles=("*.tst",))
            self.assertIn("first\n", (work / "shared.sty").read_text(encoding="utf-8"))
            self.assertIn("final\n", (work / "forced.sty").read_text(encoding="utf-8"))
            self.assertEqual("star\n", (work / "star.sty").read_text(encoding="utf-8"))
            self.assertFalse((work / "drop.tst").exists())
            self.assertFalse((work / "gamma-j.sty").exists())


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
