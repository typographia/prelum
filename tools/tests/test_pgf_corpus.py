import contextlib
import importlib.util
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
REFS = TOOLS.parent.parent / "refs/macros/pgf/doc/generic/pgf"

spec = importlib.util.spec_from_file_location("pgf_corpus", TOOLS / "pgf-corpus.py")
pc = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pc
spec.loader.exec_module(pc)


class PgfCorpusTest(unittest.TestCase):
    def test_display_only_recognizes_multipage_and_code_only(self):
        self.assertTrue(pc.display_only("code only"))
        self.assertTrue(pc.display_only("multipage"))
        self.assertTrue(pc.display_only("preamble={x}, multipage"))
        self.assertTrue(pc.display_only("execute code=false"))
        self.assertFalse(pc.display_only("preamble={x}"))
        self.assertFalse(pc.display_only("execute code=true"))

    def test_multipage_listing_is_skipped_but_setup_code_is_kept(self):
        chapter = r"""
\begin{codeexample}[setup code, multipage]
\def\demo{ok}
\end{codeexample}
\begin{codeexample}[multipage]
<g about="#pgf3" property="rdf:type" />
\end{codeexample}
\begin{codeexample}[code only]
# raw listing
\end{codeexample}
\begin{codeexample}[preamble={\usetikzlibrary{foo}}]
\demo
\end{codeexample}
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            refs = root / "refs"
            refs.mkdir()
            (refs / "pgfmanual-en-demo.tex").write_text(chapter, encoding="utf-8")
            out = root / "out"
            stream = io.StringIO()
            argv = [
                "pgf-corpus.py",
                "--refs",
                str(refs),
                "--out",
                str(out),
                "--chapter",
                "demo",
            ]
            with mock.patch.object(sys, "argv", argv):
                with contextlib.redirect_stdout(stream):
                    code = pc.main()
            self.assertEqual(code, 0)
            self.assertIn("1 documents, 2 skipped", stream.getvalue())
            generated = sorted((out / "demo").glob("*.tex"))
            self.assertEqual([path.name for path in generated], ["004.tex"])
            text = generated[0].read_text(encoding="utf-8")
            self.assertIn("\\def\\demo{ok}", text)
            self.assertIn("\\usetikzlibrary{foo}", text)
            self.assertIn("\\demo", text)
            self.assertNotIn("#pgf3", text)
            self.assertNotIn("# raw listing", text)

    def test_library_rdf_026_is_not_extracted(self):
        if not (REFS / "pgfmanual-en-library-rdf.tex").is_file():
            self.skipTest("pgf reference manual is absent")
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "out"
            stream = io.StringIO()
            argv = [
                "pgf-corpus.py",
                "--refs",
                str(REFS),
                "--out",
                str(out),
                "--chapter",
                "library-rdf",
            ]
            with mock.patch.object(sys, "argv", argv):
                with contextlib.redirect_stdout(stream):
                    code = pc.main()
            self.assertEqual(code, 0)
            self.assertIn("2 documents, 22 skipped", stream.getvalue())
            generated = sorted(path.name for path in (out / "library-rdf").glob("*.tex"))
            self.assertEqual(generated, ["015.tex", "025.tex"])
            self.assertNotIn("026.tex", generated)
            for path in (out / "library-rdf").glob("*.tex"):
                self.assertNotIn("#pgf3", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
