import importlib.util
import pathlib
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("etrip", TOOLS / "etrip.py")
etrip = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = etrip
spec.loader.exec_module(etrip)


class EtripNormalizationTest(unittest.TestCase):
    def test_widths_match_reference_texmf_cnf(self):
        self.assertEqual(
            etrip.WIDTHS,
            {"max_print_line": "72", "half_error_line": "32", "error_line": "64"},
        )

    def test_memory_stats_and_banner_noise_are_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = pathlib.Path(tmp) / "etrip.log"
            log.write_text(
                "This is Prelum, Version 0.0.1 (pdftex)\n"
                "Memory usage before: 52&185; after: 36&179; still untouched: 1671\n"
                "! Undefined control sequence.\n"
                "Transcript written on etrip.log.\n",
                encoding="ascii",
            )
            self.assertEqual(
                etrip.filtered(log, reference=False),
                ["! Undefined control sequence."],
            )


if __name__ == "__main__":
    unittest.main()
