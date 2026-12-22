import contextlib
import importlib.util
import io
import pathlib
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("lua_replay", TOOLS / "lua-replay.py")
lr = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lr
spec.loader.exec_module(lr)


class LuaReplayTest(unittest.TestCase):
    def test_cli_path_resolves_relative_paths(self):
        relative = pathlib.Path("tools") / "missing-prelum"
        self.assertEqual(
            lr.cli(str(relative)), (pathlib.Path.cwd() / relative).resolve()
        )

    def test_missing_lua_reason_detects_feature_message(self):
        reason = lr.missing_lua_reason(
            "prelum: --lua needs a build with the `lua` feature",
            pathlib.Path("/tmp/prelum"),
        )
        self.assertIsNotNone(reason)
        self.assertIn("lua", reason)
        self.assertIn("--features lua", reason)
        self.assertIsNone(lr.missing_lua_reason("ok\n", pathlib.Path("/tmp/prelum")))

    def test_document_covers_machine_reads(self):
        for probe in (
            "os.clock()",
            "os.time()",
            'os.date("!*t")',
            'os.getenv("PRELUML_REPLAY_PROBE")',
        ):
            self.assertIn(probe, lr.DOCUMENT)

    def test_main_skips_visibly_when_cli_lacks_lua(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake = root / "fake-prelum"
            fake.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "print('prelum: --lua needs a build with the `lua` feature')\n"
                "sys.exit(3)\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            stream = io.StringIO()
            argv = sys.argv
            sys.argv = [
                "lua-replay.py",
                "--cli",
                str(fake),
                "--work",
                str(root / "work"),
            ]
            try:
                with contextlib.redirect_stdout(stream):
                    code = lr.main()
            finally:
                sys.argv = argv
            self.assertEqual(code, 0)
            self.assertTrue(stream.getvalue().startswith("SKIP "))
            self.assertIn("lua", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
