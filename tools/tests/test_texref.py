import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import texref


def captured(function, *args, **kwargs):
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = function(*args, **kwargs)
    return code, stream.getvalue()


class NormalizeTest(unittest.TestCase):
    def test_dates_versions_line_numbers(self):
        text = (
            "Package: fltrace 2024-06-01 v2.3.1 Tracing\n"
            "Applying: [2020/01/02] on input line 17\n"
            "l.42 \\show\\foo\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "Package: fltrace ....-..-.. v... Tracing\n"
            "Applying: [....-..-..] on input line ....\n"
            "l. ... \\show\\foo",
        )

    def test_blank_lines_are_dropped(self):
        # l3build's `.tlg` files contain no blank lines; TeX's log has them.
        self.assertEqual(
            texref.normalize_transcript("a\n\n   \nb\n"), "a\nb"
        )

    def test_already_normalized_is_stable(self):
        text = (
            "Package: fltrace ....-..-.. v... Tracing\n"
            "Applying: [....-..-..] on input line ....\n"
            "l. ... \\show\\foo\n"
        )
        self.assertEqual(texref.normalize_transcript(text), text.rstrip("\n"))

    def test_paths_and_trailing_spaces(self):
        work = pathlib.Path("/tmp/suite/work")
        text = f"(./{work}/article.cls   \n({work}\\foo.sty)\n"
        self.assertEqual(
            texref.normalize_transcript(text, paths=[work]),
            "(article.cls\n(foo.sty)",
        )

    def test_memory_noise_is_dropped(self):
        text = (
            "real output\n"
            "Output written on doc.dvi (1 page, 100 bytes).\n"
            "No pages of output.\n"
            "Transcript written on doc.log.\n"
            "Here is how much of TeX's memory you used:\n"
            " 1234 strings out of 478237\n"
            " 5678 string characters out of 1000000\n"
            " 789 words of memory out of 1000000\n"
            " 12 multiletter control sequences out of 10000\n"
            " 34 words of font info for 5 fonts, out of 1000 for 10\n"
            " 1 hyphenation exception out of 100\n"
            " 9 stack positions out of 100\n"
            "\n"
        )
        self.assertEqual(texref.normalize_transcript(text), "real output")

    def test_leading_banner_is_dropped(self):
        text = (
            "This is pdfTeX, Version 3.141592653\n"
            "entering extended mode\n"
            "**doc\n"
            "real output\n"
        )
        self.assertEqual(texref.normalize_transcript(text), "real output")

    def test_longest_path_wins(self):
        outer = pathlib.Path("/tmp/suite")
        inner = outer / "work"
        text = f"({inner}/a.sty)\n({outer}/b.sty)\n"
        self.assertEqual(
            texref.normalize_transcript(text, paths=[outer, inner]),
            "(a.sty)\n(b.sty)",
        )


class BodyTest(unittest.TestCase):
    def test_log_body_between_markers(self):
        text = (
            "preamble\n"
            "START-TEST-LOG\n"
            "\n"
            "This is a generated file for the LaTeX2e validation system.\n"
            "\n"
            "Don't change this file in any respect.\n"
            "\n"
            "body line\n"
            "END-TEST-LOG\n"
            "trailer\n"
        )
        self.assertEqual(texref.extract_test_body(text), "body line")

    def test_tlg_body_after_header(self):
        text = (
            "This is a generated file for the LaTeX2e validation system.\n"
            "Don't change this file in any respect.\n"
            "body line\n"
            "second\n"
        )
        self.assertEqual(texref.extract_test_body(text), "body line\nsecond")

    def test_no_header_returns_stripped_text(self):
        self.assertEqual(texref.extract_test_body("\nplain\n\n"), "plain")


class DifferenceTest(unittest.TestCase):
    def test_reports_first_differing_line(self):
        detail = texref.first_difference("same\na\nb", "same\nx\nb")
        self.assertIn("line 2:", detail)
        self.assertIn("'a'", detail)
        self.assertIn("'x'", detail)

    def test_missing_line_is_reported(self):
        self.assertIn("<end>", texref.first_difference("a", "a\nb"))


class LedgerTest(unittest.TestCase):
    def test_load_skips_comments_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "ledger.txt"
            path.write_text("# header\n\nb\na\nb\n", encoding="utf-8")
            self.assertEqual(texref.load_ledger(path), ["a", "b"])
            self.assertEqual(texref.load_ledger(pathlib.Path(tmp) / "none.txt"), [])

    def test_new_failure_fails_the_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["old"])
            code, out = captured(
                texref.judge, "demo", {"old", "new"}, {"old": "because", "new": "boom"}, ledger
            )
            self.assertEqual(code, 1)
            self.assertIn("FAIL demo", out)
            self.assertIn("new failure new: boom", out)

    def test_known_failure_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["old"])
            code, out = captured(texref.judge, "demo", {"old", "fresh"}, {"old": "because"}, ledger)
            self.assertEqual(code, 0)
            self.assertIn("1 passed, 1 known failures", out)

    def test_stale_entry_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["old", "older"])
            code, out = captured(texref.judge, "demo", {"old", "older", "fresh"}, {}, ledger)
            self.assertEqual(code, 0)
            self.assertIn("remove from ledger): old", out)
            self.assertIn("remove from ledger): older", out)
            self.assertIn("ledger can shrink by 2", out)

    def test_record_writes_the_observed_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            code, _ = captured(
                texref.judge, "demo", {"a", "b"}, {"b": "reason"}, ledger, record=True
            )
            self.assertEqual(code, 0)
            self.assertEqual(texref.load_ledger(ledger), ["b"])
            self.assertIn("Known failures for demo", ledger.read_text(encoding="utf-8"))

    def test_untouched_ledger_entries_are_not_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["only"])
            code, out = captured(texref.judge, "demo", set(), {}, ledger)
            self.assertEqual(code, 0)
            self.assertNotIn("can shrink", out)


class ToolTest(unittest.TestCase):
    def test_explicit_reference_must_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            existing = pathlib.Path(tmp) / "tool"
            existing.write_text("", encoding="utf-8")
            self.assertEqual(texref.resolve_reference(str(existing), "nope"), existing)
            self.assertIsNone(texref.resolve_reference(str(pathlib.Path(tmp) / "no"), "nope"))

    def test_prelum_cli_honours_explicit_path(self):
        explicit = pathlib.Path("some/explicit/prelum")
        self.assertEqual(texref.prelum_cli(str(explicit)), explicit)

    def test_skip_and_fail_lines(self):
        code, out = captured(texref.skip, "no fixture")
        self.assertEqual((code, out), (0, "SKIP no fixture\n"))
        code, out = captured(texref.fail, "broke")
        self.assertEqual((code, out), (1, "FAIL broke\n"))

    def test_run_timeout_is_a_recorded_failure(self):
        record = texref.run(pathlib.Path(sys.executable), ["-c", "import time; time.sleep(5)"], timeout=0.2)
        self.assertEqual(record.returncode, 124)
        self.assertTrue(record.timed_out)

    def test_run_captures_streams(self):
        record = texref.run(pathlib.Path(sys.executable), ["-c", "print('out'); raise SystemExit(3)"])
        self.assertEqual(record.returncode, 3)
        self.assertEqual(record.stdout.strip(), "out")


if __name__ == "__main__":
    unittest.main()
