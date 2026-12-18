"""The server's command line, and the session it starts when it can't be the launcher."""

import contextlib
import io
import signal
import subprocess
import sys
import unittest

from tests.support import SRC, server


class Main(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                server.main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_help(self):
        code, out, _ = self.run_main(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("server --session <command>", out)

    def test_version(self):
        self.assertEqual(self.run_main(["--version"]), (0, f"confined-run {server.VERSION}\n", ""))

    def test_usage_errors(self):
        for argv in ([], ["--session"], ["sway"], ["--help", "x"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("Usage:", err)


@unittest.skipIf(server.current_label() == server.PROFILE, "would start a launcher")
class SessionWithoutTheLauncher(unittest.TestCase):
    """Outside of the profile confined-run the server starts the session at once, without listening."""

    def test_session_starts(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(SRC / "server"), "--session", "/bin/sh", "-c",
             'echo "$0 $1"; grep SigIgn /proc/self/status', "one", "two"],
            capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the session starts without the launcher", result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "one two")
        ignored = int(lines[-1].split()[1], 16)
        self.assertFalse(ignored & (1 << (signal.SIGPIPE - 1)))
        self.assertFalse(ignored & (1 << (signal.SIGXFSZ - 1)))

    def test_exit_status_is_the_session_s(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(SRC / "server"), "--session", "/bin/sh", "-c",
                                 "exit 5"], capture_output=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 5)


if __name__ == "__main__":
    unittest.main()
