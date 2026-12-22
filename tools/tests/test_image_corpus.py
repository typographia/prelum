import contextlib
import importlib.util
import io
import pathlib
import stat
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location(
    "image_corpus", TOOLS / "image-corpus.py"
)
ic = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ic
spec.loader.exec_module(ic)


def make_executable(path: pathlib.Path, text: str) -> pathlib.Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class FixtureDiscoveryTest(unittest.TestCase):
    def test_locate_prefers_the_reference_tree_then_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            refs = root / "refs"
            shared = root / "shared"
            local = root / "local"
            for directory in (refs, shared, local):
                directory.mkdir()
            (shared / "1-4.jpg").write_bytes(b"shared")
            (local / "1-4.jpg").write_bytes(b"local")
            dirs = (refs, shared, local)
            self.assertEqual(ic.locate_fixture("1-4.jpg", dirs), shared / "1-4.jpg")
            self.assertEqual(ic.locate_fixture("missing.png", dirs), None)
            (shared / "1-4.jpg").unlink()
            self.assertEqual(ic.locate_fixture("1-4.jpg", dirs), local / "1-4.jpg")

    def test_missing_fixtures_lists_fixture_assets_and_basic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tests = root / "tests"
            shared = root / "shared"
            local = root / "local"
            for directory in (tests, shared, local):
                directory.mkdir()
            case = next(case for case in ic.CASES if case.id == "pdftex:pdfimage")
            missing = ic.missing_fixtures(case, (tests, shared, local))
            self.assertIn("pdfimage.tex", missing)
            self.assertIn("basic.tex", missing)
            self.assertIn("B.pdf", missing)
            (tests / "pdfimage.tex").write_text("fixture\n", encoding="utf-8")
            (shared / "basic.tex").write_text("basic\n", encoding="utf-8")
            for name in ("1-4.jpg", "B.pdf", "lily-ledger-broken.png"):
                (shared / name).write_bytes(b"asset")
            self.assertEqual(ic.missing_fixtures(case, (tests, shared, local)), [])

    def test_pdfreuse_does_not_require_basic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tests = root / "tests"
            tests.mkdir()
            (tests / "pdfreuse.tex").write_text("fixture\n", encoding="utf-8")
            case = next(case for case in ic.CASES if case.id == "pdftex:pdfreuse")
            self.assertEqual(ic.missing_fixtures(case, (tests,)), [])


class CommandConstructionTest(unittest.TestCase):
    def test_prelum_command_carries_dirs_target_and_format(self):
        command = ic.prelum_command(
            pathlib.Path("/bin/prelum"),
            pathlib.Path("doc.tex"),
            target="pdf",
            output_directory=pathlib.Path("/tmp/work"),
            jobname="doc",
            input_dirs=[pathlib.Path("/tmp/work"), pathlib.Path("/tmp/refs")],
            font_dirs=[pathlib.Path("/tmp/fonts")],
            format_path=pathlib.Path("/tmp/work/doc.fmt"),
            outlines=True,
        )
        self.assertEqual(command[0], "/bin/prelum")
        self.assertIn("-T", command)
        self.assertEqual(command[command.index("-T") + 1], "pdf")
        self.assertIn("--outlines", command)
        self.assertEqual(
            command[command.index("--format") + 1], "/tmp/work/doc.fmt"
        )
        self.assertEqual(
            command.count("--input-dir"), 2
        )
        self.assertIn("--font-dir", command)
        self.assertEqual(command[command.index("--font-dir") + 1], "/tmp/fonts")
        self.assertIn("--jobname", command)
        self.assertEqual(command[command.index("--jobname") + 1], "doc")

    def test_ini_and_personality_are_placed_before_the_document(self):
        command = ic.prelum_command(
            pathlib.Path("prelum"),
            pathlib.Path("doc.tex"),
            target="xdv",
            output_directory=pathlib.Path("out"),
            jobname="doc",
            personality="xetex",
            ini=True,
        )
        self.assertEqual(command[1:3], ["--personality", "xetex"])
        self.assertLess(command.index("-ini"), command.index("doc.tex"))
        self.assertEqual(command[command.index("-T") + 1], "xdv")
        self.assertNotIn("--format", command)

    def test_tiny_png_and_eps_wrapper_are_deterministic(self):
        png = ic.tiny_png()
        self.assertEqual(png, ic.tiny_png())
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", png)
        eps = ic.eps_wrapper(png)
        self.assertTrue(eps.startswith("%!PS-Adobe-3.0 EPSF-3.0"))
        self.assertIn("%%BeginBinary", eps)
        self.assertIn("beginimage", eps)
        self.assertIn("~>", eps)
        self.assertIn("%%EndBinary", eps)
        self.assertEqual(eps, ic.eps_wrapper(ic.tiny_png()))

    def test_tiny_pdf_is_a_deterministic_valid_single_page_pdf(self):
        pdf = ic.tiny_pdf()
        self.assertEqual(pdf, ic.tiny_pdf())
        self.assertTrue(pdf.startswith(b"%PDF-1.4\n"))
        self.assertIn(b"/Type /Page ", pdf)
        self.assertIn(b"/MediaBox [0 0 12 8]", pdf)
        self.assertIn(b"/Contents 4 0 R", pdf)
        self.assertIn(b"stream\n0.8 0.2 0.1 rg", pdf)
        self.assertTrue(pdf.endswith(b"%%EOF\n"))


class FailureParsingTest(unittest.TestCase):
    def test_parse_failure_prefers_specific_undefined_control_sequence(self):
        detail = ic.parse_failure(
            "! Undefined control sequence: \\pdfximage\n",
            "",
            "! Undefined control sequence.\n",
        )
        self.assertEqual(detail, "! Undefined control sequence: \\pdfximage")

    def test_parse_failure_uses_log_then_prelum_line(self):
        self.assertEqual(
            ic.parse_failure("", "", "! Missing number, treated as zero\n"),
            "! Missing number, treated as zero",
        )
        self.assertEqual(
            ic.parse_failure("prelum: -T pdf needs a build with the `pdf` feature\n", "", ""),
            "prelum: -T pdf needs a build with the `pdf` feature",
        )
        self.assertEqual(ic.parse_failure("", "", ""), "")

    def test_failure_detail_reports_timeouts_and_exit(self):
        timed_out = ic.texref.RunRecord(124, "", "timed out after 1s", True)
        self.assertEqual(ic.failure_detail(timed_out), "timed out")
        failed = ic.texref.RunRecord(2, "", "", False)
        self.assertIn("exit 2", ic.failure_detail(failed))

    def test_pdf_feature_message_is_a_visible_skip_reason(self):
        record = ic.texref.RunRecord(
            3, "", "prelum: -T pdf needs a build with the `pdf` feature", False
        )
        self.assertTrue(ic.pdf_feature_missing(record))
        self.assertIn("--features pdf", ic.pdf_feature_skip_reason())
        self.assertFalse(
            ic.pdf_feature_missing(ic.texref.RunRecord(0, "ok", "", False))
        )

    def test_image_markers_are_checked_in_pdf_and_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            pdf = root / "a.pdf"
            svg = root / "a.svg"
            pdf.write_bytes(b"%PDF-1.7\n/Subtype /Image\n")
            svg.write_text(
                '<svg><image xlink:href="data:image/png;base64,AA=="/></svg>',
                encoding="utf-8",
            )
            self.assertTrue(ic.pdf_has_image(pdf))
            self.assertFalse(ic.pdf_has_form(pdf))
            self.assertTrue(ic.svg_has_image(svg))
            self.assertFalse(ic.svg_has_pdf_image(svg))
            pdf.write_bytes(b"%PDF-1.7\n/Subtype/Form\n")
            svg.write_text(
                '<svg><image xlink:href="data:application/pdf;base64,AA=="/></svg>',
                encoding="utf-8",
            )
            self.assertTrue(ic.pdf_has_form(pdf))
            self.assertFalse(ic.pdf_has_image(pdf))
            self.assertFalse(ic.svg_has_image(svg))
            self.assertTrue(ic.svg_has_pdf_image(svg))
            pdf.write_bytes(b"%PDF-1.7\n")
            svg.write_text("<svg></svg>", encoding="utf-8")
            self.assertFalse(ic.pdf_has_image(pdf))
            self.assertFalse(ic.pdf_has_form(pdf))
            self.assertFalse(ic.svg_has_image(svg))
            self.assertFalse(ic.svg_has_pdf_image(svg))


class CaseHandlingTest(unittest.TestCase):
    def test_missing_fixture_is_a_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            empty = root / "empty"
            empty.mkdir()
            fake = make_executable(root / "fake-prelum", "#!/bin/sh\nexit 0\n")
            stream = io.StringIO()
            with mock.patch.object(ic, "PDFTEX_TESTS", empty), mock.patch.object(
                ic, "SHARED_TESTS", empty
            ), mock.patch.object(ic, "LOCAL_FIXTURES", empty):
                with contextlib.redirect_stdout(stream):
                    code = ic.main(
                        [
                            "--cli",
                            str(fake),
                            "--work",
                            str(root / "work"),
                            "--only",
                            "pdftex:jpgcopy",
                        ]
                    )
            self.assertEqual(code, 0)
            self.assertTrue(stream.getvalue().startswith("SKIP "))
            self.assertIn("pdftex:jpgcopy", stream.getvalue())

    def test_prelum_failure_is_not_hidden_by_missing_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = make_executable(
                root / "fake-prelum",
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "print('! \\\\XeTeXpicfile is not implemented yet')\n"
                "sys.exit(1)\n",
            )
            case = next(case for case in ic.CASES if case.id == "special:xdv-image")
            with mock.patch.object(
                ic.texref, "resolve_reference", return_value=None
            ):
                result = ic.run_case(
                    case, root / "work", fake, 5.0, dirs=()
                )
            self.assertEqual(result.status, "failed")
            self.assertIn("not implemented", result.detail)

    def test_psfile_eps_passing_path_checks_all_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = make_executable(
                root / "fake-prelum",
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "target = args[args.index('-T') + 1]\n"
                "if target == 'dvi':\n"
                "    (out / (job + '.dvi')).write_bytes(b'psfile=\"tiny.eps\"')\n"
                "elif target == 'pdf':\n"
                "    (out / (job + '.pdf')).write_bytes(b'/Subtype/Image')\n"
                "elif target == 'svg':\n"
                "    if '--outlines' not in args:\n"
                "        print('! missing --outlines'); sys.exit(1)\n"
                "    (out / (job + '.svg')).write_text('<image xlink:href=\"data:image/png;base64,AA==\"/>')\n"
                "else:\n"
                "    sys.exit(2)\n",
            )
            case = next(case for case in ic.CASES if case.id == "special:psfile-eps")
            result = ic.run_case(case, root / "work", fake, 5.0, dirs=())
            self.assertEqual(result.status, "passed", result.detail)

    def test_psfile_pdf_passing_path_checks_all_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = make_executable(
                root / "fake-prelum",
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "target = args[args.index('-T') + 1]\n"
                "if target == 'dvi':\n"
                "    (out / (job + '.dvi')).write_bytes(b'psfile=\"tiny.pdf\"')\n"
                "elif target == 'pdf':\n"
                "    (out / (job + '.pdf')).write_bytes(b'/Subtype/Form')\n"
                "elif target == 'svg':\n"
                "    if '--outlines' not in args:\n"
                "        print('! missing --outlines'); sys.exit(1)\n"
                "    (out / (job + '.svg')).write_text('<image xlink:href=\"data:application/pdf;base64,AA==\"/>')\n"
                "else:\n"
                "    sys.exit(2)\n",
            )
            case = next(case for case in ic.CASES if case.id == "special:psfile-pdf")
            result = ic.run_case(case, root / "work", fake, 5.0, dirs=())
            self.assertEqual(result.status, "passed", result.detail)
            self.assertIn("application/pdf", result.detail)

    def test_psfile_pdf_rejects_missing_form_and_pdf_mime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = make_executable(
                root / "fake-prelum",
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "target = args[args.index('-T') + 1]\n"
                "if target == 'dvi':\n"
                "    (out / (job + '.dvi')).write_bytes(b'psfile=\"tiny.pdf\"')\n"
                "elif target == 'pdf':\n"
                "    (out / (job + '.pdf')).write_bytes(b'%PDF-1.7')\n"
                "else:\n"
                "    (out / (job + '.svg')).write_text('<image xlink:href=\"data:image/png;base64,AA==\"/>')\n",
            )
            case = next(case for case in ic.CASES if case.id == "special:psfile-pdf")
            result = ic.run_case(case, root / "work-one", fake, 5.0, dirs=())
            self.assertEqual(result.status, "failed")
            self.assertIn("no Form or image XObject", result.detail)
            fake_ok_pdf = make_executable(
                root / "fake-prelum-svg",
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "target = args[args.index('-T') + 1]\n"
                "if target == 'dvi':\n"
                "    (out / (job + '.dvi')).write_bytes(b'psfile=\"tiny.pdf\"')\n"
                "elif target == 'pdf':\n"
                "    (out / (job + '.pdf')).write_bytes(b'/Subtype /Form')\n"
                "else:\n"
                "    (out / (job + '.svg')).write_text('<image xlink:href=\"data:image/png;base64,AA==\"/>')\n",
            )
            result = ic.run_case(case, root / "work-two", fake_ok_pdf, 5.0, dirs=())
            self.assertEqual(result.status, "failed")
            self.assertIn("application/pdf data URI", result.detail)

    def test_main_records_known_failure_and_shrinks_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tests = root / "tests"
            shared = root / "shared"
            local = root / "local"
            for directory in (tests, shared, local):
                directory.mkdir()
            (tests / "jpgcopy.tex").write_text("fixture\n", encoding="utf-8")
            (shared / "basic.tex").write_text("basic\n", encoding="utf-8")
            (shared / "1-4.jpg").write_bytes(b"jpeg")
            fake = make_executable(
                root / "fake-prelum",
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "if '-ini' in args:\n"
                "    (out / (job + '.fmt')).write_bytes(b'fmt')\n"
                "    sys.exit(0)\n"
                "print('! Undefined control sequence: \\\\pdfximage')\n"
                "sys.exit(1)\n",
            )
            baseline = root / "images.baseline"
            argv = [
                "--cli",
                str(fake),
                "--work",
                str(root / "work"),
                "--baseline",
                str(baseline),
                "--only",
                "pdftex:jpgcopy",
            ]
            with mock.patch.object(ic, "PDFTEX_TESTS", tests), mock.patch.object(
                ic, "SHARED_TESTS", shared
            ), mock.patch.object(ic, "LOCAL_FIXTURES", local):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = ic.main(argv)
                self.assertEqual(code, 1)
                self.assertIn("new failure", stream.getvalue())
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = ic.main([*argv, "--record"])
                self.assertEqual(code, 0)
                self.assertIn("known failures recorded", stream.getvalue())
                self.assertEqual(
                    ic.texref.load_ledger(baseline), ["pdftex:jpgcopy"]
                )
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = ic.main(argv)
                self.assertEqual(code, 0)
                self.assertIn("1 known failures", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
