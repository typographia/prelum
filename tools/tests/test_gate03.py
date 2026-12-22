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

spec = importlib.util.spec_from_file_location("gate03", TOOLS / "gate03.py")
g03 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = g03
spec.loader.exec_module(g03)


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


class CorpusTest(unittest.TestCase):
    def test_repository_gate03_documents_and_groups(self):
        documents = {
            doc.stem: doc
            for doc in g03.pm.discover_documents(g03.CORPUS)
        }
        expected = {"microtype", "protrusion", "hyperref", "graphics"}
        self.assertTrue(expected <= set(documents), expected - set(documents))
        self.assertEqual(documents["protrusion"].personalities, ("pdftex",))
        self.assertIn("\\pdfprotrudechars", documents["protrusion"].path.read_text())

        selected = g03.select_documents(g03.CORPUS, "microtype")
        self.assertEqual(
            [doc.stem for doc in selected], ["microtype", "protrusion"]
        )
        pdf = g03.select_documents(g03.CORPUS, "pdf")
        self.assertEqual([doc.stem for doc in pdf], ["graphics", "hyperref"])

    def test_select_documents_group_and_file_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = root / "corpus"
            corpus.mkdir()
            for name in ("microtype", "protrusion", "hyperref", "graphics", "demo"):
                write_doc(
                    corpus,
                    name,
                    "\\documentclass{article}\n"
                    "\\begin{document}\\end{document}\n",
                )
            self.assertEqual(
                [doc.stem for doc in g03.select_documents(corpus, "all")],
                ["graphics", "hyperref", "microtype", "protrusion"],
            )
            self.assertEqual(
                [doc.stem for doc in g03.select_documents(corpus, "all", ["demo"])],
                ["demo"],
            )
            with self.assertRaises(g03.pm.MatrixError):
                g03.select_documents(corpus, "bogus")
            with self.assertRaises(g03.pm.MatrixError):
                g03.select_documents(corpus, "all", ["missing"])


class DiagnosticsTest(unittest.TestCase):
    def test_first_log_error_includes_context(self):
        log = (
            "Package microtype Info: Loading configuration file microtype.cfg.\n"
            "! Undefined control sequence.\n"
            "<recently read> \\pdfmatch\n"
            "l.75    }\n"
        )
        detail = g03.first_log_error(log)
        self.assertIn("! Undefined control sequence.", detail)
        self.assertIn("\\pdfmatch", detail)
        self.assertIn("l.75", detail)
        self.assertEqual(g03.first_log_error("no errors\n"), "")

    def test_panic_is_preferred_over_backtrace_note(self):
        record = texref.RunRecord(
            101,
            "",
            "thread 'main' (123) panicked at crates/prelum-expand/src/interp.rs:3228:14:\n"
            "there is always a level\n"
            "stack backtrace:\n"
            "   0: __rustc::rust_begin_unwind\n"
            "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace\n",
        )
        panic = g03.extract_panic(record)
        self.assertIn("panicked at crates/prelum-expand/src/interp.rs:3228:14", panic)
        self.assertIn("there is always a level", panic)
        detail = g03.diagnostic_detail(record)
        self.assertIn("there is always a level", detail)
        self.assertNotIn("RUST_BACKTRACE", detail)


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
        document = g03.pm.Document(
            path=doc_path,
            stem="demo",
            packages=(),
            classes=("article.cls",),
            personalities=g03.PERSONALITIES,
        )
        return g03.pm.Case(document=document, personality="pdftex")

    def test_reference_failure_is_a_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            with mock.patch.object(
                g03,
                "run_command",
                return_value=texref.RunRecord(1, "", "! bad reference"),
            ):
                result = g03.run_case(
                    case,
                    binary=root / "prelum",
                    fmt=root / "latex.fmt",
                    reference=root / "pdflatex",
                    inputs=(),
                    fonts=(),
                    work=root / "work",
                    timeout=5.0,
                    compare="log",
                    dpi=72,
                    lua=False,
                    env={},
                )
            self.assertEqual(result.status, "skip")
            self.assertIn("reference pdflatex", result.reason)
            self.assertEqual(result.checks["reference"]["status"], "skip")

    def test_panic_is_reported_with_reference_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            work = root / "work"
            boundary = g03.pm.MARKER_BEGIN
            marker_end = g03.pm.MARKER_END
            calls = []

            def fake_run(command, *, cwd=None, env=None, timeout=None):
                calls.append(list(command))
                case_root = work / "cases" / "demo" / "pdftex"
                if command[0].endswith("pdflatex"):
                    out = case_root / "reference"
                    (out / "demo.log").write_text(
                        "This is pdfTeX\n"
                        f"{boundary}\n"
                        "demo|width=12pt\n"
                        f"{marker_end}\n",
                        encoding="utf-8",
                    )
                    (out / "demo.pdf").write_bytes(b"%PDF-1.5\n")
                    return texref.RunRecord(0, "", "")
                return texref.RunRecord(
                    101,
                    "",
                    "thread 'main' (4) panicked at crates/prelum-expand/src/interp.rs:3228:14:\n"
                    "there is always a level\n"
                    "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace\n",
                )

            with mock.patch.object(g03, "run_command", side_effect=fake_run):
                result = g03.run_case(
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
            self.assertEqual(result.status, "fail")
            self.assertIn("panicked at crates/prelum-expand/src/interp.rs:3228:14", result.reason)
            self.assertIn("there is always a level", result.reason)
            self.assertIn("panicked at", result.panic)
            self.assertEqual(result.reference_markers, "demo|width=12pt")
            self.assertEqual(result.checks["run"]["status"], "fail")
            self.assertEqual(len(calls), 2)

    def test_log_compare_pass_fail_and_recorded_error_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            work = root / "work"
            boundary = g03.pm.MARKER_BEGIN
            marker_end = g03.pm.MARKER_END

            def fake_run(reference_text, ours_text, ours_rc=0):
                def run(command, *, cwd=None, env=None, timeout=None):
                    case_root = work / "cases" / "demo" / "pdftex"
                    if command[0].endswith("pdflatex"):
                        out = case_root / "reference"
                        (out / "demo.log").write_text(reference_text, encoding="utf-8")
                        (out / "demo.pdf").write_bytes(b"%PDF-1.5\n")
                    else:
                        out = case_root / "prelum"
                        (out / "demo.log").write_text(ours_text, encoding="utf-8")
                        (out / "demo.svg").write_text("<svg/>\n", encoding="utf-8")
                    return texref.RunRecord(ours_rc, "", "")
                return run

            ref = f"{boundary}\ndemo|width=12pt\n{marker_end}\n"
            with mock.patch.object(
                g03, "run_command", side_effect=fake_run(ref, ref)
            ):
                passed = g03.run_case(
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
            self.assertEqual(passed.status, "pass", passed.reason)
            self.assertEqual(passed.checks["diagnostics"]["status"], "pass")

            with mock.patch.object(
                g03, "run_command", side_effect=fake_run(ref, ref.replace("12pt", "13pt"))
            ):
                failed = g03.run_case(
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

            noisy = "! Undefined control sequence: \\pdfmatch\n" + ref
            with mock.patch.object(
                g03, "run_command", side_effect=fake_run(ref, noisy)
            ):
                visible = g03.run_case(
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
            self.assertEqual(visible.status, "fail")
            self.assertIn("\\pdfmatch", visible.first_error)
            self.assertEqual(visible.checks["diagnostics"]["status"], "fail")

    def test_pixel_and_dvi_comparators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            svg = root / "demo.svg"
            pdf = root / "demo.pdf"
            dvi = root / "demo.dvi"
            svg.write_text("<svg/>\n", encoding="utf-8")
            pdf.write_bytes(b"%PDF-1.5\n")
            dvi.write_bytes(b"\xf7\x02\x01\x83")
            with mock.patch.object(g03, "pixel_prerequisites", return_value="no rasteriser"):
                status, reason = g03.compare_pixels(
                    svg, pdf, dpi=72, report_dir=root / "report", timeout=5.0
                )
            self.assertEqual((status, reason), ("skip", "no rasteriser"))

            with mock.patch.object(g03, "pixel_prerequisites", return_value=None), \
                    mock.patch.object(
                        g03,
                        "run_command",
                        return_value=texref.RunRecord(0, "PASS demo\n", ""),
                    ):
                self.assertEqual(
                    g03.compare_pixels(
                        svg, pdf, dpi=72, report_dir=root / "report", timeout=5.0
                    ),
                    ("pass", ""),
                )

            with mock.patch.object(g03, "dvi_prerequisites", return_value="no dvitype"):
                self.assertEqual(
                    g03.compare_dvi(dvi, svg, timeout=5.0),
                    ("skip", "no dvitype"),
                )
            with mock.patch.object(g03, "dvi_prerequisites", return_value=None), \
                    mock.patch.object(
                        g03,
                        "run_command",
                        return_value=texref.RunRecord(0, "", ""),
                    ):
                self.assertEqual(
                    g03.compare_dvi(dvi, svg, timeout=5.0), ("pass", "")
                )
            with mock.patch.object(g03, "dvi_prerequisites", return_value=None), \
                    mock.patch.object(
                        g03,
                        "run_command",
                        return_value=texref.RunRecord(2, "", "FAIL 2 disagreements"),
                    ):
                status, reason = g03.compare_dvi(dvi, svg, timeout=5.0)
            self.assertEqual(status, "fail")
            self.assertIn("disagreements", reason)
            self.assertEqual(
                g03.compare_dvi(root / "absent.dvi", svg, timeout=5.0)[0], "fail"
            )

    def test_prelum_dvi_args_replace_output_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            case = self.make_case(root)
            args = g03.prelum_args(
                case.document,
                "pdftex",
                root / "latex.fmt",
                root / "out",
                (),
                (),
                output="dvi",
            )
            self.assertEqual(args[args.index("-T") + 1], "dvi")
            self.assertNotIn("--outlines", args)


class MainTest(unittest.TestCase):
    def setup_corpus(self, root: pathlib.Path, name: str = "demo"):
        corpus = root / "corpus"
        corpus.mkdir()
        write_doc(
            corpus,
            name,
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\typeout{MATRIX-OUTPUT-BEGIN}\n"
            "\\typeout{demo|width=12pt}\n"
            "\\typeout{MATRIX-OUTPUT-END}\n"
            "\\end{document}\n",
        )
        return corpus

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
            "--file",
            "demo",
            "--personality",
            "pdftex",
            "--compare",
            "log",
            *extra,
        ]

    def patch_no_external(self, stack, root: pathlib.Path, result_factory):
        fake_binary = root / "prelum"
        fake_binary.write_text("", encoding="utf-8")
        fake_reference = root / "pdflatex"
        fake_reference.write_text("", encoding="utf-8")
        fonts = root / "fonts"
        fonts.mkdir(exist_ok=True)
        stack.enter_context(mock.patch.object(g03, "resolve_kpsewhich", return_value=None))
        stack.enter_context(
            mock.patch.object(
                g03,
                "resolve_document_dependencies",
                return_value=g03.pm.DependencyResolution((), (), ()),
            )
        )
        stack.enter_context(mock.patch.object(g03, "find_reference", return_value=fake_reference))
        stack.enter_context(mock.patch.object(g03, "find_cli", return_value=fake_binary))
        stack.enter_context(mock.patch.object(g03, "font_dirs", return_value=[fonts]))
        stack.enter_context(mock.patch.object(g03, "ensure_latex_dir", return_value=True))
        stack.enter_context(
            mock.patch.object(
                g03, "prepare_formats", return_value=({"pdftex": root / "latex.fmt"}, {})
            )
        )
        stack.enter_context(mock.patch.object(g03, "latex_inputs", return_value=[]))
        stack.enter_context(mock.patch.object(g03, "run_case", side_effect=result_factory))

    def test_missing_reference_engine_is_visible_skip_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            json_path = root / "report.json"
            with mock.patch.object(g03, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        g03,
                        "resolve_document_dependencies",
                        return_value=g03.pm.DependencyResolution((), (), ()),
                    ), \
                    mock.patch.object(g03, "find_reference", return_value=None):
                code, out, _ = captured(
                    g03.main,
                    self.base_args(root, corpus, "--json", str(json_path)),
                )
            self.assertEqual(code, 0, out)
            self.assertIn(
                "SKIP demo:pdftex: missing reference engine pdflatex", out
            )
            report = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["tool"], "gate03")
            self.assertEqual(report["summary"]["skipped"], 1)
            self.assertIn("missing reference engine", report["cases"][0]["reason"])
            self.assertIn("reference_markers", report["cases"][0])

    def test_json_stdout_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)

            def pass_result(case, **kwargs):
                return g03.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="pass",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, pass_result)
                code, out, err = captured(
                    g03.main,
                    self.base_args(root, corpus, "--json", "-"),
                )
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(out.strip(), json.dumps(report, indent=2, sort_keys=True))
            self.assertEqual(report["tool"], "gate03")
            self.assertEqual(report["group"], "all")
            self.assertEqual(report["summary"]["total"], 1)
            self.assertEqual(report["summary"]["passed"], 1)
            self.assertEqual(report["summary"]["panics"], 0)
            self.assertIn("ok   demo:pdftex", err)

    def test_new_failure_and_recorded_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)

            def fail_result(case, **kwargs):
                return g03.CaseResult(
                    case_id=case.id,
                    document=case.document.stem,
                    personality=case.personality,
                    reference=case.reference,
                    status="fail",
                    reason="boom",
                    panic="panicked at interp.rs:3228: there is always a level",
                )

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                code, out, _ = captured(
                    g03.main,
                    self.base_args(root, corpus, "--json", str(root / "new.json")),
                )
            self.assertEqual(code, 1)
            self.assertIn("FAIL gate03: 1 new failure: demo:pdftex", out)
            report = json.loads((root / "new.json").read_text(encoding="utf-8"))
            self.assertEqual(report["new_failures"], ["demo:pdftex"])
            self.assertEqual(report["summary"]["panics"], 1)
            self.assertTrue(report["cases"][0]["new_failure"])

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                record_code, record_out, _ = captured(
                    g03.main,
                    self.base_args(root, corpus, "--record"),
                )
            self.assertEqual(record_code, 0)
            self.assertIn("recorded 1 known failures", record_out)
            self.assertEqual(texref.load_ledger(root / "baseline.txt"), ["demo:pdftex"])
            self.assertIn("# Known failures for gate03.", (root / "baseline.txt").read_text())

            with contextlib.ExitStack() as stack:
                self.patch_no_external(stack, root, fail_result)
                known_code, known_out, _ = captured(
                    g03.main,
                    self.base_args(root, corpus, "--json", str(root / "known.json")),
                )
            self.assertEqual(known_code, 0)
            self.assertIn("FAIL demo:pdftex (known): boom", known_out)
            known_report = json.loads((root / "known.json").read_text(encoding="utf-8"))
            self.assertEqual(known_report["summary"]["known_failures"], 1)
            self.assertEqual(known_report["summary"]["new_failures"], 0)

    def test_missing_font_tree_is_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            corpus = self.setup_corpus(root)
            fake_binary = root / "prelum"
            fake_binary.write_text("", encoding="utf-8")
            fake_reference = root / "pdflatex"
            fake_reference.write_text("", encoding="utf-8")
            with mock.patch.object(g03, "resolve_kpsewhich", return_value=None), \
                    mock.patch.object(
                        g03,
                        "resolve_document_dependencies",
                        return_value=g03.pm.DependencyResolution((), (), ()),
                    ), \
                    mock.patch.object(g03, "find_reference", return_value=fake_reference), \
                    mock.patch.object(g03, "find_cli", return_value=fake_binary), \
                    mock.patch.object(g03, "font_dirs", return_value=[]):
                code, out, _ = captured(
                    g03.main, self.base_args(root, corpus)
                )
            self.assertEqual(code, 0)
            self.assertIn("SKIP demo:pdftex: no TFM font tree found", out)


if __name__ == "__main__":
    unittest.main()
