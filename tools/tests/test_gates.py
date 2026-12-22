import pathlib
import subprocess
import sys
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent


class GatesListTest(unittest.TestCase):
    def test_listed_commands_use_the_running_python(self):
        done = subprocess.run(
            [sys.executable, str(TOOLS / "gates.py"), "--list"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(lines), 8)
        for line in lines:
            self.assertIn(sys.executable, line, line)

    def test_help_prints_doc_without_running_gates(self):
        done = subprocess.run(
            [sys.executable, str(TOOLS / "gates.py"), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Usage:", done.stdout)

    def test_only_runs_one_gate_and_rejects_unknown(self):
        done = subprocess.run(
            [sys.executable, str(TOOLS / "gates.py"), "--only", "layers"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("layers", done.stdout)
        self.assertNotIn("harness", done.stdout)

        bad = subprocess.run(
            [sys.executable, str(TOOLS / "gates.py"), "--only=bogus"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("unknown gate", bad.stderr)


if __name__ == "__main__":
    unittest.main()
