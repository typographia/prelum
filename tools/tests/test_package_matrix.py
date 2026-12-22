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

import texref

spec = importlib.util.spec_from_file_location("package_matrix", TOOLS / "package-matrix.py")
pm = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pm
spec.loader.exec_module(pm)


def captured(function, *args, **kwargs):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = function(*args, **kwargs)
    return code, out.getvalue(), err.getvalue()


def write_doc(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    path = root / f"{name}.tex"
    path.write_text(text, encoding="utf-8")
    return path


class DocumentDiscoveryTest(unittest.TestCase):
    def test_sorted_discovery_parses_packages_classes_and_personalities(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_doc(
                root,
                "beta",
                "\\documentclass{book}\n"
                "\\usepackage[opt]{amsmath, graphicx}\n"
                "\\begin{document}\\end{document}\n",
            )
            write_doc(
                root,
                "alpha",
                "% package-matrix: personalities=xetex,luatex\n"
                "\\documentclass{article}\n"
                "\\usepackage{fontspec}\n"
                "% \\usepackage{commented}\n"
                "\\begin{document}\\end{document}\n",
            )
            (root / "notes.txt").write_text("ignored\n", encoding="utf-8")
            nested = root / "nested"
            nested.mkdir()
            write_doc(nested, "hidden", "\\documentclass{article}\n")

            documents = pm.discover_documents(root)
            self.assertEqual([doc.stem for doc in documents], ["alpha", "beta"])
            alpha, beta = documents
            self.assertEqual(alpha.personalities, ("xetex", "luatex"))
            self.assertEqual(alpha.packages, ("fontspec.sty",))
            self.assertEqual(alpha.classes, ("article.cls",))
            self.assertEqual(beta.personalities, pm.PERSONALITIES)
            self.assertEqual(beta.packages, ("amsmath.sty", "graphicx.sty"))
            self.assertEqual(beta.classes, ("book.cls",))

    def test_file_filter_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_doc(root, "one", "\\documentclass{article}\n")
            write_doc(root, "two", "\\documentclass{report}\n")
            selected = pm.discover_documents(root, ["one.tex"])
            self.assertEqual([doc.stem for doc in selected], ["one"])
            with self.assertRaises(pm.MatrixError):
                pm.discover_documents(root, ["missing"])
            with self.assertRaises(pm.MatrixError):
                pm.discover_documents(root / "absent")

    def test_invalid_personality_directive_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_doc(
                root,
                "bad",
                "% package-matrix: personalities=pdftex,bogus\n"
                "\\documentclass{article}\n",
            )
            with self.assertRaises(pm.MatrixError) as caught:
                pm.discover_documents(root)
            self.assertIn("bogus", str(caught.exception))

    def test_babel_and_polyglossia_language_resources_are_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_doc(
                root,
                "babeldoc",
                "\\documentclass{article}\n"
                "\\usepackage[english]{babel}\n"
                "\\begin{document}\\end{document}\n",
            )
            write_doc(
                root,
                "polyglossiadoc",
                "\\documentclass{article}\n"
                "\\usepackage{polyglossia}\n"
                "\\setdefaultlanguage{english}\n"
                "\\begin{document}\\end{document}\n",
            )
            documents = {doc.stem: doc for doc in pm.discover_documents(root)}
            self.assertEqual(
                documents["babeldoc"].resources,
                ("babel-english.tex", "english.ldf"),
            )
            self.assertIn(
                "gloss-english.ldf", documents["polyglossiadoc"].resources
            )

    def test_repository_matrix_has_the_curated_documents(self):
        documents = {doc.stem: doc for doc in pm.discover_documents(pm.CORPUS)}
        expected = {
            "amsmath",
            "graphics",
            "hyperref",
            "fontspec",
            "unicode-math",
            "babel",
            "polyglossia",
            "microtype",
            "book",
            "report",
            "beamer",
            "memoir",
        }
        self.assertTrue(expected <= set(documents), expected - set(documents))
        for name in ("fontspec", "unicode-math", "polyglossia"):
            self.assertEqual(documents[name].personalities, ("xetex", "luatex"))


class SelectionTest(unittest.TestCase):
    def documents(self):
        return [
            pm.Document(
                path=pathlib.Path("/tmp/a.tex"),
                stem="a",
                packages=("amsmath.sty",),
                classes=("article.cls",),
                personalities=pm.PERSONALITIES,
            ),
            pm.Document(
                path=pathlib.Path("/tmp/b.tex"),
                stem="b",
                packages=("fontspec.sty",),
                classes=("article.cls",),
                personalities=("xetex", "luatex"),
            ),
        ]

    def test_select_cases_honours_document_and_requested_personalities(self):
        docs = self.documents()
        cases = pm.select_cases(docs)
        self.assertEqual(
            [case.id for case in cases],
            ["a:pdftex", "a:xetex", "a:luatex", "b:xetex", "b:luatex"],
        )
        self.assertEqual(
            [case.id for case in pm.select_cases(docs, ["pdftex"])],
            ["a:pdftex"],
        )
        self.assertEqual(
            [case.id for case in pm.select_cases(docs, ["xetex", "luatex"])],
            ["a:xetex", "a:luatex", "b:xetex", "b:luatex"],
        )
        with self.assertRaises(pm.MatrixError):
            pm.select_cases(docs, ["nope"])

    def test_reference_engine_mapping(self):
        docs = self.documents()
        cases = pm.select_cases(docs)
        mapping = {case.personality: case.reference for case in cases if case.document.stem == "a"}
        self.assertEqual(
            mapping,
            {"pdftex": "pdflatex", "xetex": "xelatex", "luatex": "lualatex"},
        )

    def test_personality_argument_parsing_is_canonical_and_validated(self):
        self.assertIsNone(pm.parse_personality_values([]))
        self.assertEqual(
            pm.parse_personality_values(["xetex,pdftex", "xetex"]),
            ("pdftex", "xetex"),
        )
        with self.assertRaises(pm.MatrixError):
            pm.parse_personality_values(["etex"])

    def test_prelum_args_select_personality_and_lua(self):
        doc = self.documents()[0]
        pdf = pm.prelum_args(
            doc, "pdftex", pathlib.Path("/fmt/latex.fmt"), pathlib.Path("/out"),
            [pathlib.Path("/in")], [pathlib.Path("/fonts")],
        )
        self.assertNotIn("--personality", pdf)
        self.assertNotIn("--lua", pdf)
        self.assertIn("-T", pdf)
        self.assertEqual(pdf[pdf.index("-T") + 1], "svg")
        xe = pm.prelum_args(
            doc, "xetex", pathlib.Path("/fmt/latex-xetex.fmt"), pathlib.Path("/out"),
            [], [],
        )
        self.assertEqual(xe[xe.index("--personality") + 1], "xetex")
        lua = pm.prelum_args(
            doc, "luatex", pathlib.Path("/fmt/latex-luatex.fmt"), pathlib.Path("/out"),
            [], [], lua=True,
        )
        self.assertEqual(lua[lua.index("--personality") + 1], "luatex")
        self.assertIn("--lua", lua)
        no_lua = pm.prelum_args(
            doc, "luatex", pathlib.Path("/fmt/latex-luatex.fmt"), pathlib.Path("/out"),
            [], [], lua=False,
        )
        self.assertNotIn("--lua", no_lua)

    def test_format_helpers_name_personalities(self):
        work = pathlib.Path("/tmp/work")
        self.assertEqual(pm.format_path(work, "pdftex"), work / "latex.fmt")
        self.assertEqual(pm.format_path(work, "xetex"), work / "latex-xetex.fmt")
        self.assertEqual(pm.format_path(work, "luatex"), work / "latex-luatex.fmt")

        def header(byte):
            return pm.FORMAT_MAGIC + b"\x00\x00\x00\x0e" + b"\x00" * 8 + bytes([byte])

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            path = root / "latex-xetex.fmt"
            path.write_bytes(header(1))
            self.assertEqual(pm.format_personality(path), "xetex")
            self.assertIsNone(pm.format_personality(root / "missing.fmt"))
            path.write_bytes(b"not a format")
            self.assertIsNone(pm.format_personality(path))

    def test_pdftex_format_source_loads_pdftexconfig_before_latex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            latex_dir = root / "latex"
            work = root / "work"
            latex_dir.mkdir()
            work.mkdir()
            (latex_dir / "latex.ltx").write_text("\\dump\n", encoding="ascii")
            self.assertEqual(
                pm.format_source(latex_dir, work, "pdftex"),
                work / "pdflatex.ini",
            )
            wrapper = (work / "pdflatex.ini").read_text(encoding="ascii")
            self.assertIn("\\input pdftexconfig.tex", wrapper)
            self.assertIn("\\input latex.ltx", wrapper)
            self.assertNotIn("\\pdfoutput=0", wrapper)
            config = (work / "pdftexconfig.tex").read_text(encoding="ascii")
            self.assertIn("\\pdfpagewidth", config)
            self.assertEqual(
                pm.format_source(latex_dir, work, "xetex"),
                latex_dir / "latex.ltx",
            )
            self.assertEqual(
                pm.format_source(latex_dir, work, "luatex"),
                latex_dir / "latex.ltx",
            )


class TranscriptComparisonTest(unittest.TestCase):
    def test_marked_region_ignores_banner_versions_dates_and_paths(self):
        ours = (
            "This is Prelum\n"
            "MATRIX-OUTPUT-BEGIN\n"
            "Package: demo 2024-01-02 v1.0\n"
            "width=12.0pt\n"
            "MATRIX-OUTPUT-END\n"
            "ours trailer\n"
        )
        reference = (
            "This is pdfTeX, Version 3.141592653\n"
            "(/tmp/other/demo.tex)\n"
            "MATRIX-OUTPUT-BEGIN\n"
            "Package: demo 2025-05-06 v2.3.4\n"
            "width=12.0pt\n"
            "MATRIX-OUTPUT-END\n"
            "reference trailer\n"
        )
        passed, reason = pm.compare_transcripts(
            ours, reference, paths=["/tmp/other"]
        )
        self.assertTrue(passed, reason)

    def test_marked_region_reports_first_difference(self):
        ours = "MATRIX-OUTPUT-BEGIN\nwidth=12.0pt\nMATRIX-OUTPUT-END\n"
        reference = "MATRIX-OUTPUT-BEGIN\nwidth=12.5pt\nMATRIX-OUTPUT-END\n"
        passed, reason = pm.compare_transcripts(ours, reference)
        self.assertFalse(passed)
        self.assertIn("line 1:", reason)
        self.assertIn("12.0pt", reason)

    def test_full_log_mode_normalizes_banner_memory_and_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = pathlib.Path(tmp)
            ours = (
                "This is Prelum\n"
                "(./foo.sty)\n"
                "on input line 12\n"
                "Output written on x.dvi (1 page, 100 bytes).\n"
                "Here is how much of TeX's memory you used:\n"
                " 1 string out of 3\n"
            )
            reference = (
                "This is pdfTeX, Version 3.141592653\n"
                f"({work}/foo.sty)\n"
                "on input line 99\n"
            )
            passed, reason = pm.compare_transcripts(
                ours, reference, paths=[work], mode="full"
            )
            self.assertTrue(passed, reason)
            passed, reason = pm.compare_transcripts(
                ours.replace("on input line 12", "changed"), reference, paths=[work], mode="full"
            )
            self.assertFalse(passed)
            self.assertIn("changed", reason)

    def test_missing_markers_fail_visible(self):
        with_markers = "MATRIX-OUTPUT-BEGIN\nx\nMATRIX-OUTPUT-END\n"
        without = "just output\n"
        passed, reason = pm.compare_transcripts(with_markers, without)
        self.assertFalse(passed)
        self.assertIn(pm.MARKER_BEGIN, reason)
        passed, reason = pm.compare_transcripts(without, without, mode="markers")
        self.assertFalse(passed)
        self.assertIn(pm.MARKER_BEGIN, reason)
        passed, reason = pm.compare_transcripts(without, without)
        self.assertTrue(passed, reason)

    def test_extract_marked_region_requires_both_markers(self):
        text = "pre\nMATRIX-OUTPUT-BEGIN\nbody\nMATRIX-OUTPUT-END\npost\n"
        self.assertEqual(pm.extract_marked_region(text), "body")
        self.assertIsNone(pm.extract_marked_region("MATRIX-OUTPUT-BEGIN\nbody\n"))
        self.assertIsNone(pm.extract_marked_region("no markers\n"))


class LocatorTest(unittest.TestCase):
    def test_missing_packages_and_classes_are_reported(self):
        class FakeLocator:
            def __init__(self, table):
                self.table = table
                self.asked = []

            def find(self, name):
                self.asked.append(name)
                return self.table.get(name)

            def input_dirs(self, roots):
                return {path.parent for path in roots}

        base = pathlib.Path("/tex/base")
        ams = pathlib.Path("/tex/ams")
        locator = FakeLocator(
            {"article.cls": base / "article.cls", "amsmath.sty": ams / "amsmath.sty"}
        )
        doc = pm.Document(
            path=pathlib.Path("/tmp/doc.tex"),
            stem="doc",
            packages=("amsmath.sty", "gone.sty"),
            classes=("article.cls", "goneclass.cls"),
            personalities=pm.PERSONALITIES,
        )
        resolution = pm.resolve_document_dependencies(doc, locator)
        self.assertEqual(resolution.missing_packages, ("gone.sty",))
        self.assertEqual(resolution.missing_classes, ("goneclass.cls",))
        self.assertEqual(resolution.input_dirs, tuple(sorted({base, ams}, key=str)))
        self.assertIn(
            "missing package(s): gone.sty",
            pm.missing_reason(resolution.missing_packages, resolution.missing_classes),
        )
        self.assertIn(
            "missing class(es): goneclass.cls",
            pm.missing_reason(resolution.missing_packages, resolution.missing_classes),
        )

    def test_resolved_language_resources_add_input_dirs_without_missing_report(self):
        class FakeLocator:
            def __init__(self, table):
                self.table = table

            def find(self, name):
                return self.table.get(name)

            def input_dirs(self, roots):
                return {path.parent for path in roots}

        base = pathlib.Path("/tex/base")
        english = pathlib.Path("/tex/babel-english/english.ldf")
        locale = pathlib.Path("/tex/babel/locale/en/babel-english.tex")
        locator = FakeLocator(
            {
                "article.cls": base / "article.cls",
                "english.ldf": english,
                "babel-english.tex": locale,
            }
        )
        doc = pm.Document(
            path=pathlib.Path("/tmp/doc.tex"),
            stem="doc",
            packages=(),
            classes=("article.cls",),
            personalities=pm.PERSONALITIES,
            resources=("babel-english.tex", "english.ldf", "missing-lang.ldf"),
        )
        resolution = pm.resolve_document_dependencies(doc, locator)
        self.assertEqual(resolution.missing_packages, ())
        self.assertEqual(resolution.missing_classes, ())
        self.assertEqual(
            resolution.input_dirs,
            tuple(sorted({base, english.parent, locale.parent}, key=str)),
        )


class PrologueInputsTest(unittest.TestCase):
    def test_tex_pro_directory_joins_the_input_path(self):
        class FakeLocator:
            def __init__(self, table):
                self.table = table

            def find(self, name):
                return self.table.get(name)

        prologue = pathlib.Path("/tex/dvips/base/tex.pro")
        locator = FakeLocator({"tex.pro": prologue})
        self.assertEqual(pm.prologue_input_dirs(locator), (prologue.parent,))
        self.assertEqual(pm.prologue_input_dirs(FakeLocator({})), ())


class RunCaseTest(unittest.TestCase):
    def make_case(self, root: pathlib.Path):
        doc_path = write_doc(
            root,
            "demo",
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\typeout{MATRIX-OUTPUT-BEGIN}\n"
            "\\typeout{demo|width=12pt}\n"
            "\\typeout{MATRIX-OUTPUT-END}\n"
            "\\end{document}\n",
        )
        document = pm.Document(
            path=doc_path,
            stem="demo",
            packages=(),
            classes=("article.sty",),
            personalities=pm.PERSONALITIES,
        )
        return pm.Case(document=document, personality="pdftex")

    def test_reference_failure_is_a_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            work = root / "work"
            with mock.patch.object(
                pm,
                "run_command",
                return_value=texref.RunRecord(1, "", "! bad reference"),
            ):
                result = pm.run_case(
                    case,
                    binary=root / "prelum",
                    fmt=root / "latex.fmt",
                    reference=root / "pdflatex",
                    inputs=(),
                    fonts=(),
                    work=work,
                    timeout=5.0,
                    compare="log",
                    dpi=72,
                    lua=False,
                    env={},
                )
            self.assertEqual(result.status, "skip")
            self.assertIn("reference pdflatex", result.reason)
            self.assertEqual(result.checks["reference"]["status"], "skip")

    def test_log_comparison_pass_and_fail_through_run_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            work = root / "work"
            boundary = pm.MARKER_BEGIN
            marker_end = pm.MARKER_END
            calls = []

            def fake_run(command, *, cwd=None, env=None, timeout=None):
                calls.append(list(command))
                case_root = work / "cases" / "demo" / "pdftex"
                if len(calls) == 1:
                    out = case_root / "reference"
                    (out / "demo.log").write_text(
                        "This is pdfTeX\n"
                        f"{boundary}\n"
                        "Package: x 2024-01-01 v1.0\n"
                        "demo|width=12pt\n"
                        f"{marker_end}\n",
                        encoding="utf-8",
                    )
                    (out / "demo.pdf").write_bytes(b"%PDF-1.5\n")
                else:
                    out = case_root / "prelum"
                    (out / "demo.log").write_text(
                        "This is Prelum\n"
                        f"{boundary}\n"
                        "Package: x 2025-02-02 v2.0\n"
                        "demo|width=12pt\n"
                        f"{marker_end}\n",
                        encoding="utf-8",
                    )
                    (out / "demo.svg").write_text("<svg/>\n", encoding="utf-8")
                return texref.RunRecord(0, "", "")

            with mock.patch.object(pm, "run_command", side_effect=fake_run):
                result = pm.run_case(
                    case,
                    binary=root / "prelum",
                    fmt=root / "latex.fmt",
                    reference=root / "pdflatex",
                    inputs=(),
                    fonts=(),
                    work=work,
                    timeout=5.0,
                    compare="log",
                    dpi=72,
                    lua=False,
                    env={},
                )
            self.assertEqual(result.status, "pass", result.reason)
            self.assertEqual(result.checks["log"]["status"], "pass")
            self.assertEqual(len(calls), 2)
            self.assertIn("-interaction=nonstopmode", calls[0])
            self.assertIn("--format", calls[1])
            self.assertIn("-T", calls[1])

            def fake_mismatch(command, *, cwd=None, env=None, timeout=None):
                case_root = work / "cases" / "demo" / "pdftex"
                if command[0].endswith("pdflatex"):
                    out = case_root / "reference"
                    (out / "demo.log").write_text(
                        f"{boundary}\ndemo|width=12pt\n{marker_end}\n",
                        encoding="utf-8",
                    )
                else:
                    out = case_root / "prelum"
                    (out / "demo.log").write_text(
                        f"{boundary}\ndemo|width=13pt\n{marker_end}\n",
                        encoding="utf-8",
                    )
                    (out / "demo.svg").write_text("<svg/>\n", encoding="utf-8")
                return texref.RunRecord(0, "", "")

            with mock.patch.object(pm, "run_command", side_effect=fake_mismatch):
                failed = pm.run_case(
                    case,
                    binary=root / "prelum",
                    fmt=root / "latex.fmt",
                    reference=root / "pdflatex",
                    inputs=(),
                    fonts=(),
                    work=work,
                    timeout=5.0,
                    compare="log",
                    dpi=72,
                    lua=False,
                    env={},
                )
            self.assertEqual(failed.status, "fail")
            self.assertIn("13pt", failed.reason)

    def test_missing_pixel_rasteriser_is_a_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ours = root / "demo.svg"
            ref = root / "demo.pdf"
            ours.write_text("<svg/>\n", encoding="utf-8")
            ref.write_bytes(b"%PDF-1.5\n")
            with mock.patch.object(pm, "pixel_prerequisites", return_value="no rasteriser"):
                status, reason = pm.compare_pixels(
                    ours, ref, dpi=72, report_dir=root / "report", timeout=5.0
                )
            self.assertEqual(status, "skip")
            self.assertIn("no rasteriser", reason)

    def test_compare_pixels_passes_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ours = root / "demo.svg"
            ref = root / "demo.pdf"
            ours.write_text("<svg/>\n", encoding="utf-8")
            ref.write_bytes(b"%PDF-1.5\n")
            with mock.patch.object(pm, "pixel_prerequisites", return_value=None), \
                    mock.patch.object(pm, "run_command", return_value=texref.RunRecord(0, "PASS demo\n", "")):
                status, reason = pm.compare_pixels(
                    ours, ref, dpi=72, report_dir=root / "report", timeout=5.0
                )
            self.assertEqual((status, reason), ("pass", ""))
            with mock.patch.object(pm, "pixel_prerequisites", return_value=None), \
                    mock.patch.object(
                        pm, "run_command", return_value=texref.RunRecord(1, "FAIL demo: pixels\n", "")
                    ):
                status, reason = pm.compare_pixels(
                    ours, ref, dpi=72, report_dir=root / "report", timeout=5.0
                )
            self.assertEqual(status, "fail")
            self.assertIn("FAIL demo", reason)


class MainTest(unittest.TestCase):
    def setup_corpus(self, root: pathlib.Path, name: str = "demo", text: str | None = None):
        corpus = root / "corpus"
        corpus.mkdir()
        write_doc(
            corpus,
            name,
            text
            or (
                "\\documentclass{article}\n"
                "\\usepackage{amsmath}\n"
                "\\begin{document}\n"
                "\\typeout{MATRIX-OUTPUT-BEGIN}\n"
                "\\typeout{demo|width=12pt}\n"
                "\\typeout{MATRIX-OUTPUT-END}\n"
                "\\end{document}\n"
            ),
        )
        return corpus

    def patch_no_external(self, stack, root: pathlib.Path, result_factory):
        fake_binary = root / "prelum"
        fake_binary.write_text("", encoding="utf-8")
        fake_reference = root / "pdflatex"
        fake_reference.write_text("", encoding="utf-8")
        fonts = root / "fonts"
        fonts.mkdir(exist_ok=True)
        stack.enter_context(mock.patch.object(pm, "resolve_kpsewhich", return_value=None))
        stack.enter_context(
            mock.patch.object(
                pm,
                "resolve_document_dependencies",
                return_value=pm.DependencyResolution((), (), ()),
            )
        )
        stack.enter_context(mock.patch.object(pm, "find_reference", return_value=fake_reference))
        stack.enter_context(mock.patch.object(pm, "find_cli", return_value=fake_binary))
        stack.enter_context(mock.patch.object(pm, "font_dirs", return_value=[fonts]))
        stack.enter_context(mock.patch.object(pm, "ensure_latex_dir", return_value=True))
        stack.enter_context(
            mock.patch.object(
                pm, "prepare_formats", return_value=({"pdftex": root / "latex.fmt"}, {})
            )
        )
        stack.enter_context(mock.patch.object(pm, "latex_inputs", return_value=[]))
        stack.enter_context(mock.patch.object(pm, "run_case", side_effect=result_factory))

    def base_args(self, root: pathlib.Path, corpus: pathlib.Path, *extra):
        return [
            "--corpus",
            str(corpus),
            "--work",
            str(root / "work"),
            "--latex-dir",
            str(root / "latex"),
            "--baseline",
            str(root / "baseline.txt"),
            "--personality",
            "pdftex",
            "--compare",
            "log",
            *extra,
        ]

    def test_missing_package_is_visible_skip_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(
                root,
                text="\\documentclass{article}\n\\usepackage{missingpkg}\n"
                "\\begin{document}\\end{document}\n",
            )
            json_path = root / "report.json"
            with mock.patch.object(pm, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        pm,
                        "resolve_document_dependencies",
                        return_value=pm.DependencyResolution((), ("missingpkg.sty",), ()),
                    ):
                code, out, err = captured(
                    pm.main,
                    self.base_args(root, corpus, "--json", str(json_path)),
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn("SKIP demo:pdftex: missing package(s): missingpkg.sty", out)
            report = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["skipped"], 1)
            self.assertEqual(report["summary"]["missing_packages"], ["missingpkg.sty"])
            case = report["cases"][0]
            self.assertEqual(case["status"], "skip")
            self.assertEqual(case["missing_packages"], ["missingpkg.sty"])
            self.assertIn("missing package(s): missingpkg.sty", case["reason"])

            with mock.patch.object(pm, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        pm,
                        "resolve_document_dependencies",
                        return_value=pm.DependencyResolution((), ("missingpkg.sty",), ()),
                    ):
                strict_code, strict_out, _ = captured(
                    pm.main,
                    self.base_args(
                        root,
                        corpus,
                        "--json",
                        str(root / "strict.json"),
                        "--strict-skips",
                    ),
                )
            self.assertEqual(strict_code, 1)
            self.assertIn("--strict-skips", strict_out)

    def test_missing_reference_engine_is_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            with mock.patch.object(pm, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        pm,
                        "resolve_document_dependencies",
                        return_value=pm.DependencyResolution((), (), ()),
                    ), \
                    mock.patch.object(pm, "find_reference", return_value=None):
                code, out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--json", str(root / "report.json")),
                )
            self.assertEqual(code, 0)
            self.assertIn(
                "SKIP demo:pdftex: missing reference engine pdflatex (personality pdftex)",
                out,
            )
            report = json.loads((root / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["cases"][0]["status"], "skip")
            self.assertIn("missing reference engine pdflatex", report["cases"][0]["reason"])

    def test_missing_font_tree_is_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            fake_binary = root / "prelum"
            fake_binary.write_text("", encoding="utf-8")
            fake_reference = root / "pdflatex"
            fake_reference.write_text("", encoding="utf-8")
            with mock.patch.object(pm, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        pm,
                        "resolve_document_dependencies",
                        return_value=pm.DependencyResolution((), (), ()),
                    ), \
                    mock.patch.object(pm, "find_reference", return_value=fake_reference), \
                    mock.patch.object(pm, "find_cli", return_value=fake_binary), \
                    mock.patch.object(pm, "font_dirs", return_value=[]):
                code, out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus),
                )
            self.assertEqual(code, 0)
            self.assertIn("SKIP demo:pdftex: no TFM font tree found", out)

    def test_json_stdout_and_report_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)

            def pass_result(case, **kwargs):
                return pm.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="pass",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, pass_result)
                code, out, err = captured(
                    pm.main,
                    self.base_args(
                        root,
                        corpus,
                        "--json",
                        "-",
                    ),
                )
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(out.strip(), json.dumps(report, indent=2, sort_keys=True))
            self.assertIn("ok   demo:pdftex", err)
            self.assertEqual(report["tool"], "package-matrix")
            self.assertEqual(report["summary"]["total"], 1)
            self.assertEqual(report["summary"]["passed"], 1)
            self.assertEqual(report["summary"]["failed"], 0)
            self.assertEqual(report["cases"][0]["id"], "demo:pdftex")
            self.assertEqual(report["cases"][0]["status"], "pass")
            self.assertEqual(report["cases"][0]["reference"], "pdflatex")

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)

            def pass_result(case, **kwargs):
                return pm.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="pass",
                )

            json_path = root / "nested" / "report.json"
            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, pass_result)
                code, out, err = captured(
                    pm.main,
                    self.base_args(root, corpus, "--json", str(json_path)),
                )
            self.assertEqual(code, 0, out + err)
            self.assertIn("ok   demo:pdftex", out)
            report = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["passed"], 1)

    def test_new_failure_fails_and_recorded_baseline_is_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)

            def fail_result(case, **kwargs):
                return pm.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="fail",
                    reason="boom",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                code, out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--json", str(root / "new.json")),
                )
            self.assertEqual(code, 1)
            self.assertIn("FAIL package-matrix: 1 new failure", out)
            report = json.loads((root / "new.json").read_text(encoding="utf-8"))
            self.assertEqual(report["new_failures"], ["demo:pdftex"])
            self.assertTrue(report["cases"][0]["new_failure"])
            self.assertFalse(report["cases"][0]["known_failure"])

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                record_code, record_out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--record"),
                )
            self.assertEqual(record_code, 0)
            self.assertIn("recorded 1 known failures", record_out)
            self.assertEqual(
                texref.load_ledger(root / "baseline.txt"), ["demo:pdftex"]
            )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                known_code, known_out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--json", str(root / "known.json")),
                )
            self.assertEqual(known_code, 0)
            self.assertIn("FAIL demo:pdftex (known): boom", known_out)
            known_report = json.loads((root / "known.json").read_text(encoding="utf-8"))
            self.assertEqual(known_report["summary"]["known_failures"], 1)
            self.assertEqual(known_report["summary"]["new_failures"], 0)
            self.assertTrue(known_report["cases"][0]["known_failure"])

    def test_record_refuses_to_add_a_new_failure_to_existing_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            baseline = root / "baseline.txt"
            texref.write_ledger(baseline, "package-matrix", ["old:pdftex"])
            before = baseline.read_bytes()

            def fail_result(case, **kwargs):
                return pm.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="fail",
                    reason="boom",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                code, out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--record"),
                )
            self.assertEqual(code, 1)
            self.assertIn("refusing to record 1 new failure", out)
            self.assertIn("demo:pdftex: boom", out)
            self.assertEqual(baseline.read_bytes(), before)

    def test_record_shrinks_observed_passes_and_keeps_unrun_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            baseline = root / "baseline.txt"
            texref.write_ledger(
                baseline,
                "package-matrix",
                ["demo:pdftex", "unrun:pdftex"],
            )

            def pass_result(case, **kwargs):
                return pm.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="pass",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, pass_result)
                code, out, _ = captured(
                    pm.main,
                    self.base_args(root, corpus, "--record"),
                )
            self.assertEqual(code, 0)
            self.assertIn("recorded 0 known failures", out)
            self.assertEqual(texref.load_ledger(baseline), ["unrun:pdftex"])

    def test_list_is_deterministic_and_uses_personality_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = root / "corpus"
            corpus.mkdir()
            write_doc(
                corpus,
                "all",
                "\\documentclass{article}\n"
                "\\begin{document}\\end{document}\n",
            )
            write_doc(
                corpus,
                "unicode",
                "% package-matrix: personalities=xetex,luatex\n"
                "\\documentclass{article}\n"
                "\\usepackage{fontspec}\n"
                "\\begin{document}\\end{document}\n",
            )
            code, out, _ = captured(
                pm.main,
                ["--corpus", str(corpus), "--list", "--personality", "xetex"],
            )
            self.assertEqual(code, 0)
            self.assertEqual(out.splitlines(), ["all:xetex", "unicode:xetex"])
            code, out, _ = captured(
                pm.main,
                ["--corpus", str(corpus), "--list"],
            )
            self.assertEqual(
                out.splitlines(),
                [
                    "all:pdftex",
                    "all:xetex",
                    "all:luatex",
                    "unicode:xetex",
                    "unicode:luatex",
                ],
            )


class DiagnosticsAndCliTest(unittest.TestCase):
    def test_last_record_line_prefers_panic_over_backtrace_note(self):
        record = texref.RunRecord(
            101,
            "",
            "thread 'main' (7) panicked at crates/prelum-expand/src/interp.rs:3243:14:\n"
            "there is always a level\n"
            "stack backtrace:\n"
            "   0: __rustc::rust_begin_unwind\n"
            "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace\n",
        )
        detail = pm.diagnostic_detail(record)
        self.assertIn("panicked at crates/prelum-expand/src/interp.rs:3243:14", detail)
        self.assertIn("there is always a level", detail)
        self.assertEqual(pm.last_record_line(record), detail)
        self.assertNotIn("RUST_BACKTRACE", detail)

    def test_first_log_problem_includes_following_context(self):
        detail = pm.first_log_problem(
            "noise\n"
            "! Undefined control sequence.\n"
            "<everyjob> ... \\@@data@glyphtounicode\n"
            "l.0\n"
            "later\n"
        )
        self.assertIn("! Undefined control sequence.", detail)
        self.assertIn("<everyjob>", detail)
        self.assertIn("l.0", detail)

    def test_relative_cli_path_is_resolved_before_changing_cwd(self):
        relative = pathlib.Path("relative-prelum")
        self.assertEqual(
            pm.find_cli(str(relative)),
            (pathlib.Path.cwd() / relative).resolve(),
        )


if __name__ == "__main__":
    unittest.main()
