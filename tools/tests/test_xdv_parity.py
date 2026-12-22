import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("xdv_parity", TOOLS / "xdv-parity.py")
xp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = xp
spec.loader.exec_module(xp)


class XdvDocumentTest(unittest.TestCase):
    def test_documents_select_fonts_by_mode(self):
        rules = xp.document_text("rules")
        text = xp.document_text("text")
        self.assertIn("\\shipout", rules)
        self.assertNotIn("cmr10", rules)
        self.assertIn("cmr10", text)
        self.assertEqual(xp.document_text("both"), text)
        with self.assertRaises(ValueError):
            xp.document_text("bogus")


class PrerequisiteTest(unittest.TestCase):
    def test_renderer_prerequisites_use_the_supplied_lookup(self):
        self.assertIn(
            "pdftoppm",
            xp.renderer_prerequisite("poppler", which=lambda name: None),
        )
        self.assertIsNone(
            xp.renderer_prerequisite("poppler", which=lambda name: "/bin/" + name)
        )
        self.assertIn(
            "mutool",
            xp.renderer_prerequisite("mupdf", which=lambda name: None),
        )
        self.assertIsNone(
            xp.renderer_prerequisite("mupdf", which=lambda name: "/bin/" + name)
        )
        self.assertIn("unknown", xp.renderer_prerequisite("bogus"))

    def test_explicit_font_dir_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.assertEqual(xp.find_font_dir([str(root)]), root)
            self.assertIsNone(xp.find_font_dir([str(root / "missing")]))


class ComparePagesTest(unittest.TestCase):
    class FakePixels:
        TOLERANCE = 0.0005

        def __init__(self, left, right):
            self.left = left
            self.right = right

        def render_pdf(self, pdf, out, dpi, drawer):
            out.write_bytes(b"png")

        def read_png(self, path):
            return 2, 2, b""

        def ink_box(self, rgb, width, height):
            return (0, 0, 1, 1)

        def compare(self, a, b, w1, h1, w2, h2, box_a, box_b, same_page):
            return self.left, 0, None, b""

    def test_passing_and_failing_pixel_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            left = root / "ours.pdf"
            right = root / "ref.pdf"
            left.write_bytes(b"")
            right.write_bytes(b"")
            fake = self.FakePixels(0, 0)
            with mock.patch.object(xp, "load_svg_pixels", return_value=fake):
                status, detail = xp.compare_pages(
                    left, right, dpi=300, drawer="poppler", scratch=root
                )
            self.assertEqual(status, "PASS", detail)
            fake = self.FakePixels(5, 0)
            with mock.patch.object(xp, "load_svg_pixels", return_value=fake):
                status, detail = xp.compare_pages(
                    left, right, dpi=300, drawer="poppler", scratch=root
                )
            self.assertEqual(status, "FAIL")
            self.assertIn("pixels differ", detail)

    def test_blank_and_different_page_sizes_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            left = root / "ours.pdf"
            right = root / "ref.pdf"
            left.write_bytes(b"")
            right.write_bytes(b"")
            blank = self.FakePixels(0, 0)
            blank.ink_box = lambda rgb, w, h: None
            with mock.patch.object(xp, "load_svg_pixels", return_value=blank):
                status, detail = xp.compare_pages(
                    left, right, dpi=300, drawer="poppler", scratch=root
                )
            self.assertEqual(status, "FAIL")
            self.assertIn("blank", detail)

            sized = self.FakePixels(0, 0)
            sizes = iter([(2, 2), (3, 2)])
            sized.read_png = lambda path: (*next(sizes), b"")
            with mock.patch.object(xp, "load_svg_pixels", return_value=sized):
                status, detail = xp.compare_pages(
                    left, right, dpi=300, drawer="poppler", scratch=root
                )
            self.assertEqual(status, "FAIL")
            self.assertIn("page size", detail)


if __name__ == "__main__":
    unittest.main()
