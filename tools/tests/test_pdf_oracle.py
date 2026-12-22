import contextlib
import importlib.util
import io
import pathlib
import re
import stat
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("pdf_oracle", TOOLS / "pdf-oracle.py")
po = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = po
spec.loader.exec_module(po)


class PdfOracleHelpersTest(unittest.TestCase):
    def test_document_is_deterministic_and_format_free(self):
        text = po.document_text()
        self.assertIn("\\hoffset=-1in \\voffset=-1in", text)
        self.assertIn("\\shipout\\vbox to 600bp", text)
        self.assertIn("\\hrule width 600bp height 300bp", text)
        self.assertIn("\\vrule width 150bp height 300bp", text)
        self.assertIn("\\vrule width 300bp height 300bp", text)
        self.assertTrue(text.endswith("\\end\n"))
        self.assertEqual(text, po.document_text())
        self.assertTrue(all(int(value) % 150 == 0 for value in re.findall(r"(\d+)bp", text)))

    def test_pdf_feature_message_is_a_visible_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = pathlib.Path(tmp) / "out.pdf"
            reason = po.pdf_skip_reason(
                "prelum: -T pdf needs a build with the `pdf` feature", pdf
            )
            self.assertIsNotNone(reason)
            self.assertIn("pdf", reason)
            self.assertIn("feature", reason)

    def test_missing_and_empty_pdf_are_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = pathlib.Path(tmp) / "out.pdf"
            self.assertEqual(po.pdf_skip_reason("", pdf), "Prelum wrote no PDF")
            pdf.write_bytes(b"")
            self.assertEqual(po.pdf_skip_reason("", pdf), "Prelum wrote an empty PDF")
            pdf.write_bytes(b"%PDF-1.7\n")
            self.assertIsNone(po.pdf_skip_reason("", pdf))

    def test_parity_skip_reason_handles_exit_43_and_skip_lines(self):
        self.assertEqual(
            po.parity_skip_reason(43, "SKIP: no SVG rasteriser"),
            "no SVG rasteriser",
        )
        self.assertEqual(
            po.parity_skip_reason(0, "SKIP no PDF rasteriser\n"),
            "no PDF rasteriser",
        )
        self.assertIsNone(po.parity_skip_reason(0, "PASS a.svg vs a.pdf\n"))
        self.assertIsNone(po.parity_skip_reason(1, "FAIL a.svg vs a.pdf\n"))

    def test_main_reports_a_visible_skip_without_pdf_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = root / "fake-prelum"
            fake.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = pathlib.Path(args[args.index('--output-directory') + 1])\n"
                "job = args[args.index('--jobname') + 1]\n"
                "if 'svg' in args:\n"
                "    (out / (job + '.svg')).write_text('<svg/>', encoding='utf-8')\n"
                "else:\n"
                "    print('prelum: -T pdf needs a build with the `pdf` feature')\n",
                encoding="utf-8",
            )
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            stream = io.StringIO()
            argv = sys.argv
            sys.argv = [
                "pdf-oracle.py",
                "--cli",
                str(fake),
                "--work",
                str(root / "work"),
            ]
            try:
                with contextlib.redirect_stdout(stream):
                    code = po.main()
            finally:
                sys.argv = argv
            self.assertEqual(code, 0)
            self.assertTrue(stream.getvalue().startswith("SKIP "))
            self.assertIn("pdf", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
