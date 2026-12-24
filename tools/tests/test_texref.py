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
            "Applying: [....-..-..] on input line ...\n"
            "l. ...\\show\\foo",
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


    def test_omit_timo_blocks_are_skipped(self):
        text = (
            "before\n"
            "OMIT\n"
            "hidden\n"
            "TIMO\n"
            "after\n"
            "just a message  > OMIT\n"
            "also hidden\n"
            ")TIMO\n"
            "end\n"
        )
        self.assertEqual(texref.normalize_transcript(text), "before\nafter\nend")

    def test_l_line_number_consumes_the_space(self):
        text = "l.42 \\show\\foo\nl.7\n"
        self.assertEqual(
            texref.normalize_transcript(text),
            "l. ...\\show\\foo\nl. ...",
        )

    def test_line_number_shapes_keep_trailing_period(self):
        text = (
            "on input line 17\n"
            "on line 23.\n"
            "at lines 4--5\n"
            "at line 6.\n"
            "line 9\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "on input line ...\n"
            "on line ....\n"
            "at lines ...\n"
            "at line ....\n"
            "line ...",
        )

    def test_box_and_register_allocations_are_masked(self):
        text = (
            "> \\box0=\n"
            "> \\box12=void\n"
            "\\c@part=\\count280\n"
            "\\abovecaptionskip=\\skip49\n"
            "\\toks@=\\toks3\n"
            "\\write@=\\write2\n"
            "\\count@=\\count1\n"
            "\\foo=value\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "> \\box...=\n"
            "> \\box...=void\n"
            "\\c@part=\\count...\n"
            "\\abovecaptionskip=\\skip...\n"
            "\\toks@=\\toks...\n"
            "\\write@=\\write...\n"
            "\\count@=\\count...\n"
            "\\foo=value",
        )

    def test_fd_trace_is_dropped_until_its_closing_paren(self):
        text = (
            "keep\n"
            "(omscmr.fd\n"
            "File: omscmr.fd 2024/11/19 v2.5n Standard LaTeX font definitions\n"
            ")\n"
            "(ly1xlmr.fd))\n"
            "after\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "keep\n(ly1xlmr.fd))\nafter",
        )

    def test_paths_enc_and_xetex_specials_are_normalized(self):
        text = (
            "(/usr/share/texmf/tex/latex/foo.sty\n"
            "<C:/texmf/fonts/foo.pfb>\n"
            "x {/usr/share/texmf/fonts/enc/foo.enc} y\n"
            ".\\XeTeXpicfile /usr/share/texmf/tex/generic/foo.png\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "(../foo.sty\n"
            "<../foo.pfb>\n"
            "x  y\n"
            ".\\XeTeXpicfile ../foo.png",
        )

    def test_external_input_names_get_l3build_parent_prefix(self):
        text = (
            "(./pdfmanagement-init.sty\n"
            "(./local.sty) (./tagpdf.sty\n"
            "(../already.sty\n"
            "<image.png>\n"
        )
        external = ["pdfmanagement-init.sty", "tagpdf.sty", "already.sty", "image.png"]
        self.assertEqual(
            texref.normalize_transcript(text, external_names=external),
            "(../pdfmanagement-init.sty\n"
            "(local.sty) (../tagpdf.sty\n"
            "(../already.sty\n"
            "<../image.png>",
        )
        self.assertEqual(
            texref.normalize_transcript("(./pdfmanagement-init.sty\n"),
            "(pdfmanagement-init.sty",
        )

    def test_control_characters_become_caret_notation(self):
        text = "a\x01b\x7f\n"
        self.assertEqual(texref.normalize_transcript(text), "a^^Ab^^?")

    def test_wrapped_lines_join_at_max_print_line(self):
        self.assertEqual(
            texref.normalize_transcript(
                "abcdefghij\nklm\n", max_print_line=10
            ),
            "abcdefghijklm",
        )
        self.assertEqual(
            texref.normalize_transcript(
                "abcdefg...\nxyz\n", max_print_line=10
            ),
            "abcdefg...\nxyz",
        )

    def test_xetex_and_dvi_backend_specials_are_dropped(self):
        text = (
            ".\\special{pdf: docinfo << /Creator (TeX) >>}\n"
            "..\\special{ps: /setdistillerparams where}\n"
            "...\\special{! <</12345678UUID>>}\n"
            "..\\special{header=l3backend-dvips.pro}\n"
            "...\\special{dvipdfmx:config z 0}\n"
            "..\\special{papersize=1,1}\n"
            "..\\OT1/cmr/m/n/10 x\n"
        )
        self.assertEqual(
            texref.normalize_transcript(text),
            "..\\OT1/cmr/m/n/10 x",
        )

    def test_leading_spaces_before_file_and_page_lines_are_dropped(self):
        text = "  (foo.sty)\n   [12\n"
        self.assertEqual(texref.normalize_transcript(text), "(foo.sty)\n[12")

    def test_classic_version_and_date_forms(self):
        text = "Package: demo 1.0 v1.0s and v2.3.4 and vv1.0q\n"
        self.assertEqual(
            texref.normalize_transcript(text),
            "Package: demo 1.0 v... and v... and vv...",
        )

    def test_generic_tfm_dirs_scan_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cm = root / "public" / "cm"
            cmextra = root / "public" / "amsfonts" / "cmextra"
            symbols = root / "public" / "amsfonts" / "symbols"
            lm = root / "public" / "lm"
            for directory, name in (
                (cm, "cmr10.tfm"),
                (cmextra, "cmex7.tfm"),
                (symbols, "msam10.tfm"),
                (lm, "ec-lmr10.tfm"),
            ):
                directory.mkdir(parents=True)
                (directory / name).write_bytes(b"tfm")
            dirs = texref.tfm_font_dirs([], roots=[root])
            self.assertEqual(
                dirs,
                [cmextra.resolve(), symbols.resolve(), cm.resolve(), lm.resolve()],
            )
            self.assertEqual(
                texref.tfm_font_dirs([str(lm)], roots=[root]),
                [lm.resolve()],
            )

    def test_kpsewhich_tfm_roots_are_optional_and_skip_dot(self):
        self.assertIsInstance(texref.kpsewhich_tfm_roots(), list)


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

    def test_record_refuses_to_add_a_new_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["old"])
            before = ledger.read_bytes()
            code, out = captured(
                texref.judge,
                "demo",
                {"old", "new"},
                {"old": "reason", "new": "boom"},
                ledger,
                record=True,
            )
            self.assertEqual(code, 1)
            self.assertIn("refusing to record", out)
            self.assertEqual(ledger.read_bytes(), before)

    def test_record_shrinks_and_keeps_unrun_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            texref.write_ledger(ledger, "demo", ["a", "b", "c"])
            code, out = captured(
                texref.judge, "demo", {"a", "b"}, {"b": "reason"}, ledger, record=True
            )
            self.assertEqual(code, 0)
            self.assertEqual(texref.load_ledger(ledger), ["b", "c"])
            self.assertIn("1 removed", out)

    def test_record_preserves_crlf_line_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            ledger.write_bytes(
                texref.LEDGER_HEADER.format(suite="demo").replace("\n", "\r\n").encode()
                + b"old\r\n"
            )
            code, _ = captured(
                texref.judge, "demo", {"old"}, {"old": "reason"}, ledger, record=True
            )
            self.assertEqual(code, 0)
            data = ledger.read_bytes()
            self.assertIn(b"\r\n", data)
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
            self.assertEqual(texref.load_ledger(ledger), ["old"])

    def test_record_preserves_custom_comment_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "ledger.txt"
            ledger.write_bytes(b"# custom note\n# second line\nold\n")
            code, _ = captured(
                texref.judge, "demo", {"old"}, {"old": "reason"}, ledger, record=True
            )
            self.assertEqual(code, 0)
            self.assertEqual(
                ledger.read_bytes(), b"# custom note\n# second line\nold\n"
            )

    def test_real_baseline_rewrite_is_byte_identical(self):
        baseline = pathlib.Path(__file__).resolve().parent.parent / "latex-testfiles.baseline"
        if not baseline.exists():
            self.skipTest("no testfiles baseline in this checkout")
        original = baseline.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "baseline"
            target.write_bytes(original)
            texref.write_ledger(target, "latex-testfiles", texref.load_ledger(target))
            self.assertEqual(target.read_bytes(), original)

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
