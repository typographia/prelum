import importlib.util
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pgf_pixels", TOOLS / "pgf-pixels.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)


class PgfPixelsTest(unittest.TestCase):
    def test_percent_parses_a_reader_verdict_with_ink_box_note(self):
        text = (
            "FAIL x.svg: 13117 of 6233799 pixels differ (0.21042%), "
            "largest difference 255/255 [reader ink-box delta 8px <= slack 16px]"
        )
        self.assertEqual(pp.percent(text), 0.21042)
        self.assertIsNone(pp.percent("FAIL x.svg: the ink is 10x10 against 12x10"))

    def test_second_reader_tolerance_and_slack_are_explicit(self):
        self.assertEqual(pp.TOLERANCE, 1.5)
        self.assertEqual(pp.READER_INK_SLACK, 16)

    def test_reference_spread_passes_the_reader_ink_slack(self):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            return SimpleNamespace(
                stdout="FAIL x.svg: 1 of 2 pixels differ (0.09131%), largest 2/255\n",
                stderr="",
                returncode=1,
            )

        with mock.patch.object(pp.subprocess, "run", side_effect=fake_run):
            spread = pp.reference_spread(
                pathlib.Path("ref.pdf"), pathlib.Path("ours.svg"), SimpleNamespace()
            )
        self.assertEqual(spread, 0.09131)
        command = seen["command"]
        self.assertIn("--reader-ink-slack", command)
        index = command.index("--reader-ink-slack")
        self.assertEqual(command[index + 1], str(pp.READER_INK_SLACK))


if __name__ == "__main__":
    unittest.main()
