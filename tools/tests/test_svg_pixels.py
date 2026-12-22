import contextlib
import importlib.util
import io
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent


def load():
    spec = importlib.util.spec_from_file_location(
        "prelum_svg_pixels_tested", TOOLS / "svg-pixels.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def page(width, height, black=()):
    data = bytearray(b"\xff" * (width * height * 3))
    for x, y in black:
        i = (y * width + x) * 3
        data[i : i + 3] = b"\x00\x00\x00"
    return bytes(data)


class SvgPixelsHelpersTest(unittest.TestCase):
    def test_blank_page_has_no_ink_box(self):
        sp = load()
        self.assertIsNone(sp.ink_box(page(4, 3), 4, 3))

    def test_ink_box_is_tight_around_non_white_pixels(self):
        sp = load()
        self.assertEqual(
            sp.ink_box(page(5, 4, [(1, 1), (3, 2)]), 5, 4), (1, 1, 3, 2)
        )

    def test_compare_counts_pixels_over_slack(self):
        sp = load()
        white = page(4, 4)
        almost = bytearray(white)
        almost[(2 * 4 + 2) * 3 : (2 * 4 + 2) * 3 + 3] = b"\xfa\xfa\xfa"
        black = page(4, 4, [(1, 1)])
        box = (0, 0, 3, 3)
        count, worst, first, mask = sp.compare(
            black, white, 4, 4, 4, 4, box, box, True
        )
        self.assertEqual((count, worst, first), (1, 255, (1, 1)))
        self.assertEqual(len(mask), 4 * 4 * 3)
        count, worst, first, _ = sp.compare(
            almost, white, 4, 4, 4, 4, box, box, True
        )
        self.assertEqual(count, 0)
        self.assertEqual(worst, 5)

    def test_first_page_ignores_later_roots(self):
        sp = load()
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "pages.svg"
            src.write_text(
                '<svg width="1pt"></svg><svg width="2pt"></svg>', encoding="utf-8"
            )
            out = sp.first_page(src, pathlib.Path(tmp))
            self.assertEqual(out.read_text(encoding="utf-8"), '<svg width="1pt"></svg>')



    def test_ink_box_slack_ignores_near_white_pixels(self):
        sp = load()
        data = bytearray(page(4, 3))
        i = 0
        data[i : i + 3] = b"\xfa\xfa\xfa"
        rgb = bytes(data)
        self.assertEqual(sp.ink_box(rgb, 4, 3), (0, 0, 0, 0))
        self.assertEqual(sp.ink_box(rgb, 4, 3, 4), (0, 0, 0, 0))
        self.assertIsNone(sp.ink_box(rgb, 4, 3, 8))

    def test_reader_ink_box_settings_are_explicit(self):
        sp = load()
        svg_args = SimpleNamespace(
            reference_dvi=None,
            reference_pdf=None,
            ink_slack=1,
            reader_ink_slack=16,
        )
        self.assertFalse(sp.reader_reference(svg_args))
        self.assertEqual(sp.ink_box_settings(svg_args), (0, 1))
        reader_args = SimpleNamespace(
            reference_dvi=None,
            reference_pdf=pathlib.Path("ref.pdf"),
            ink_slack=1,
            reader_ink_slack=16,
        )
        self.assertTrue(sp.reader_reference(reader_args))
        self.assertEqual(sp.ink_box_settings(reader_args), (sp.SLACK, 16))
        reader_args.ink_slack = 20
        self.assertEqual(sp.ink_box_settings(reader_args), (sp.SLACK, 20))

    @staticmethod
    def synthetic(width, height, rects):
        rgb = bytearray(b"\xff" * (width * height * 3))
        for x0, y0, x1, y1 in rects:
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    i = (y * width + x) * 3
                    rgb[i : i + 3] = b"\x00\x00\x00"
        return bytes(rgb)

    def run_reader_main(self, ours_rects, ref_rects, *, extra=(), pdf2=False):
        sp = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ours = root / "ours.svg"
            pdf = root / "ref.pdf"
            ours.write_text("<svg/>", encoding="utf-8")
            pdf.write_bytes(b"%PDF-1.7\n")

            def write(out, rects):
                rgb = self.synthetic(30, 30, rects)
                sp.write_png(out, 30, 30, rgb)

            calls = {"n": 0}

            def render_pdf(pdf_path, out, dpi, drawer):
                if pdf2:
                    calls["n"] += 1
                    write(out, ref_rects if calls["n"] == 1 else ours_rects)
                else:
                    write(out, ref_rects)

            stream = io.StringIO()
            argv = [
                "svg-pixels.py",
                str(ours),
                "--reference-pdf",
                str(pdf),
                "--dpi",
                "600",
                "--report",
                str(root),
                *extra,
            ]
            if pdf2:
                argv += ["--pdf-renderer2", "mupdf"]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(
                sp, "rasterise", side_effect=lambda svg, out, dpi: write(out, ours_rects)
            ), mock.patch.object(sp, "render_pdf", side_effect=render_pdf):
                with contextlib.redirect_stdout(stream):
                    code = sp.main()
            return code, stream.getvalue()

    def test_second_reader_proceeds_with_visible_ink_box_slack(self):
        code, output = self.run_reader_main([(5, 5, 10, 10)], [(3, 5, 10, 10)])
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)
        self.assertIn("pixels differ (0.00000%)", output)
        self.assertIn("reader ink-box delta 2px <= slack 16px", output)

    def test_second_reader_still_fails_a_real_pixel_mismatch(self):
        code, output = self.run_reader_main([(5, 5, 10, 10)], [(8, 5, 13, 10)])
        self.assertEqual(code, 1, output)
        self.assertIn("FAIL", output)
        self.assertIn("pixels differ", output)
        self.assertIn("%", output)

    def test_second_reader_refuses_an_ink_box_beyond_the_slack(self):
        code, output = self.run_reader_main([(2, 2, 4, 4)], [(20, 2, 22, 4)])
        self.assertEqual(code, 1, output)
        self.assertIn("the ink is", output)
        self.assertIn("reader ink-box delta 18px > slack 16px", output)
        self.assertNotIn("pixels differ", output)

    def test_second_renderer_spread_path_uses_reader_slack(self):
        code, output = self.run_reader_main(
            [(5, 5, 10, 10)], [(3, 5, 10, 10)], pdf2=True
        )
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)
        self.assertIn("reader ink-box delta 2px <= slack 16px", output)

    def test_svg_reference_keeps_the_strict_ink_box_check(self):
        sp = load()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ours = root / "ours.svg"
            ref = root / "ref.svg"
            ours.write_text("<svg/>", encoding="utf-8")
            ref.write_text("<svg/>", encoding="utf-8")
            images = {
                ours.name: self.synthetic(30, 30, [(5, 5, 10, 10)]),
                ref.name: self.synthetic(30, 30, [(3, 5, 10, 10)]),
            }

            def rasterise(svg, out, dpi):
                sp.write_png(out, 30, 30, images[pathlib.Path(svg).name])

            stream = io.StringIO()
            argv = [
                "svg-pixels.py",
                str(ours),
                str(ref),
                "--dpi",
                "600",
                "--report",
                str(root),
            ]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(
                sp, "rasterise", side_effect=rasterise
            ):
                with contextlib.redirect_stdout(stream):
                    code = sp.main()
            output = stream.getvalue()
            self.assertEqual(code, 1, output)
            self.assertIn("the ink is", output)
            self.assertNotIn("pixels differ", output)


if __name__ == "__main__":
    unittest.main()
