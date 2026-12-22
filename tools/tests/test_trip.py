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
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("trip_gate", TOOLS / "trip.py")
trip = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = trip
spec.loader.exec_module(trip)


class DvitypeNormalizationTest(unittest.TestCase):
    def test_commands_drop_offsets_font_numbers_and_quotes(self):
        text = (
            "1: setchar65 h:=1+2=3\n"
            "2: fntdef1 3: cmr10\n"
            "3: fntnum1 cmr10\n"
            "4: Font 1: cmr10\n"
            "5: Postamble starts at byte 99\n"
            "6: 'comment\n"
            "not a command\n"
        )
        self.assertEqual(
            trip.dvitype_commands(text),
            [
                "setchar65 h:=1+2=3",
                "fntdef: cmr10",
                "fntnum cmr10",
                "Font: cmr10",
                "Postamble",
            ],
        )

    def test_first_command_difference_reports_index_and_missing_side(self):
        self.assertIsNone(trip.first_command_difference(["a", "b"], ["a", "b"]))
        self.assertEqual(
            trip.first_command_difference(["a", "x"], ["a", "y"]), (1, "x", "y")
        )
        self.assertEqual(
            trip.first_command_difference(["a"], ["a", "b"]), (1, "<end>", "b")
        )


class PreambleTest(unittest.TestCase):
    def test_magnification_reads_the_preamble_field(self):
        data = bytearray(20)
        data[0] = 247
        data[10:14] = (2000).to_bytes(4, "big")
        self.assertEqual(trip.dvi_magnification(bytes(data)), 2000)
        self.assertIsNone(trip.dvi_magnification(b"\x00"))
        self.assertIsNone(trip.dvi_magnification(b"\xf7" + b"\x00" * 5))


class FloorTest(unittest.TestCase):
    def test_floor_reads_ledger_or_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.assertEqual(trip.read_floor(root / "missing", 72), 72)
            ledger = root / "floor.txt"
            ledger.write_text("# comment\nfrontier 81\n", encoding="utf-8")
            self.assertEqual(trip.read_floor(ledger, 72), 81)
            ledger.write_text("frontier nope\n", encoding="utf-8")
            self.assertEqual(trip.read_floor(ledger, 72), 72)


class MissingFixtureTest(unittest.TestCase):
    def test_dvi_mode_skips_visibly_without_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            with mock.patch.object(trip, "TRIP", root), mock.patch.object(
                trip, "TRIP_FONTS", root
            ):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = trip.run_trip_dvi(
                        SimpleNamespace(
                            cli=None, work=str(root / "work"), timeout=1.0
                        )
                    )
            self.assertEqual(code, 0)
            self.assertTrue(stream.getvalue().startswith("SKIP "))
            self.assertIn("trip.tex", stream.getvalue())

    def test_prepare_side_copies_inputs_and_cleans_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            source = root / "trip.tex"
            source.write_text("trip\n", encoding="utf-8")
            tfm = root / "trip.tfm"
            tfm.write_bytes(b"tfm")
            target = root / "side"
            target.mkdir()
            (target / "old.txt").write_text("old\n", encoding="utf-8")
            trip.prepare_side(target, source, tfm)
            self.assertEqual((target / "trip.tex").read_text(encoding="utf-8"), "trip\n")
            self.assertEqual((target / "trip.tfm").read_bytes(), b"tfm")
            self.assertFalse((target / "old.txt").exists())


if __name__ == "__main__":
    unittest.main()
