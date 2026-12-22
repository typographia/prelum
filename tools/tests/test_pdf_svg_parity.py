import importlib.util
import pathlib
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent


def load():
    spec = importlib.util.spec_from_file_location(
        "pdf_svg_parity", TOOLS / "pdf-svg-parity.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PdfSvgParityTest(unittest.TestCase):
    def test_tolerance_threshold_is_inclusive(self):
        tool = load()
        self.assertEqual(tool.verdict(5, 10000, 0.0005), ("PASS", 0.0005))
        self.assertEqual(tool.verdict(6, 10000, 0.0005)[0], "FAIL")
        self.assertEqual(tool.verdict(0, 0, 0.0005), ("FAIL", 1.0))

    def test_page_pixel_fraction_accepts_small_edge_antialiasing(self):
        tool = load()
        # The shape fixture: 165 edge pixels of a 1246x416 page are 0.0318%,
        # inside the 0.05% gate; doubling them crosses it.
        self.assertEqual(tool.verdict(165, 1246 * 416, 0.0005)[0], "PASS")
        self.assertEqual(tool.verdict(520, 1246 * 416, 0.0005)[0], "FAIL")

    def test_module_loads_svg_pixels_helpers(self):
        tool = load()
        svg = tool.load_svg_pixels()
        self.assertTrue(hasattr(svg, "rasterise"))
        self.assertTrue(hasattr(svg, "render_pdf"))
        self.assertTrue(hasattr(svg, "compare"))
        self.assertGreater(svg.TOLERANCE, 0)

    def test_first_page_extracts_one_svg_root(self):
        import tempfile

        tool = load()
        svg = tool.load_svg_pixels()
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "two.svg"
            src.write_text(
                '<svg width="1pt" height="1pt"></svg><svg width="2pt" height="2pt"></svg>',
                encoding="utf-8",
            )
            page = svg.first_page(src, pathlib.Path(tmp))
            text = page.read_text(encoding="utf-8")
            self.assertEqual(text.count("<svg"), 1)
            self.assertIn('width="1pt"', text)
            self.assertNotIn('width="2pt"', text)

    def test_page_selection_extracts_requested_svg_root(self):
        import tempfile

        tool = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            src = root / "two.svg"
            src.write_text(
                '<svg width="1pt" height="1pt"><rect/></svg>\n'
                '<svg width="2pt" height="2pt"><circle/></svg>\n',
                encoding="utf-8",
            )
            self.assertEqual(tool.count_svg_pages(src), 2)
            first = tool.select_svg_page(src, root, 1)
            first_text = first.read_text(encoding="utf-8")
            self.assertIn('width="1pt"', first_text)
            self.assertNotIn('width="2pt"', first_text)
            second = tool.select_svg_page(src, root, 2)
            second_text = second.read_text(encoding="utf-8")
            self.assertIn('width="2pt"', second_text)
            self.assertNotIn('width="1pt"', second_text)
            self.assertIsNone(tool.select_svg_page(src, root, 3))
            single = root / "one.svg"
            single.write_text('<svg width="1pt" height="1pt"></svg>', encoding="utf-8")
            self.assertEqual(tool.select_svg_page(single, root, 1), single)

    def test_missing_input_skip_is_visible_and_writes_json(self):
        import json
        import subprocess
        import sys
        import tempfile

        tool_path = TOOLS / "pdf-svg-parity.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            report = root / "skip.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(tool_path),
                    "--svg",
                    str(root / "missing.svg"),
                    "--pdf",
                    str(root / "missing.pdf"),
                    "--json",
                    str(report),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 43)
            self.assertIn("SKIP", proc.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "SKIP")
            self.assertIn("missing", data["reason"])

    def test_pdf_page_commands_name_the_requested_page(self):
        import importlib.util
        import tempfile

        tool = load()
        svg_px = tool.load_svg_pixels()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            pdf = root / "doc.pdf"
            out = root / "page.png"
            poppler = tool.pdf_page_command(svg_px, pdf, out, 300, "poppler", 2)
            self.assertEqual(poppler[:2], ["pdftoppm", "-r"])
            self.assertIn("-f", poppler)
            f = poppler.index("-f")
            self.assertEqual(poppler[f + 1 : f + 3], ["2", "-l"])
            self.assertEqual(poppler[f + 3], "2")
            self.assertEqual(poppler[-1], str(out.with_suffix("")))
            mupdf = tool.pdf_page_command(svg_px, pdf, out, 300, "mupdf", 3)
            self.assertEqual(mupdf[:2], ["mutool", "draw"])
            self.assertEqual(mupdf[-1], "3")
            self.assertIn(str(out), mupdf)
            torcular = tool.pdf_page_command(
                svg_px, pdf, out, 300, "torcular", 4
            )
            self.assertEqual(torcular[1:3], ["render", str(pdf)])
            self.assertEqual(torcular[3], "4")
            self.assertIn("--dpi", torcular)
            self.assertEqual(torcular[torcular.index("--dpi") + 1], "300")


if __name__ == "__main__":
    unittest.main()
