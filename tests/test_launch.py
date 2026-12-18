"""The client and the server together, on a socket of the test's own, without AppArmor and without a session.

The server runs in a child process with a config of the test. The client is told to connect to it instead of to the
launcher of the session, and skips the check of the launcher's AppArmor label, which needs AppArmor.
"""

import contextlib
import io
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.support import ROOT, client, server, write_config

CONFIG = '''
[env.test]
FOO = 'ok.*'

[defaults]
pass-env = ["test"]

[defaults.set-env]
OUT = "{out}"
HOME = "{home}"

[program.report]
start = ["/bin/sh", "-c", 'printf "%s\\n" "$PWD" "$FOO" "${BAR-unset}" "$HOME" "$@" > "$OUT"', "sh"]
arguments = { parser = "gnu", flags = ["-v"], open = ['[a-z ]+'] }

[program.status]
start = ["/bin/sh", "-c", 'exit 7']

[program.killed]
start = ["/bin/sh", "-c", 'kill -TERM $$']

[program.sleeper]
start = ["/bin/sh", "-c", 'touch "$OUT"; exec sleep 30']

[program.pipe]
start = ["/bin/sh", "-c", 'grep SigIgn /proc/self/status > "$OUT"']

[program.missing]
start = ["/nothing/here"]

[program.broken]
start = ["/bin/true"]
pass-env = ["nothing"]
'''

# Runs the client in a process of its own, for the signals
CLIENT = '''
import socket, sys
sys.path.insert(0, sys.argv[1])
from tests.support import client

def connect():
    launcher = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
    launcher.connect("\\0" + sys.argv[2][1:])
    return launcher

client.connect = connect
client.run(sys.argv[3], sys.argv[4:], client.__file__)
'''


class Launch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        cls.tmp = cls._tmp.name
        cls.out = os.path.join(cls.tmp, "out")
        cls.config = write_config(cls.tmp, CONFIG.replace("{out}", cls.out))
        cls.address = f"\0confined-run-test/{os.getpid()}/{secrets.token_hex(8)}"
        cls.log = os.path.join(cls.tmp, "server.log")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
        listener.bind(cls.address)
        listener.listen(8)
        cls.server = os.fork()
        if cls.server == 0:
            try:
                log = os.open(cls.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                os.dup2(log, 2)
                server.CONFIG = cls.config
                server.Server(listener, server.User.current()).run()
            finally:
                os._exit(1)
        listener.close()

    @classmethod
    def tearDownClass(cls):
        os.kill(cls.server, signal.SIGKILL)
        os.waitpid(cls.server, 0)
        cls._tmp.cleanup()

    def setUp(self):
        if os.path.exists(self.out):
            os.unlink(self.out)

    def connect(self):
        launcher = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_CLOEXEC)
        launcher.connect(self.address)
        return launcher

    def run_client(self, name, args, **env):
        """Runs the client in this process. Returns its exit code."""
        handlers = {number: signal.getsignal(number) for number in client.FORWARDED}
        try:
            with mock.patch.object(client, "connect", self.connect), mock.patch.dict(os.environ, env), \
                    contextlib.redirect_stderr(io.StringIO()):
                client.run(name, args, client.__file__)
        except SystemExit as stop:
            return stop.code
        finally:
            for number, handler in handlers.items():
                signal.signal(number, handler)
        self.fail("the client returned")

    def spawn_client(self, name, *args):
        return subprocess.Popen([sys.executable, "-I", "-B", "-c", CLIENT, str(ROOT), "@" + self.address[1:], name,
                                 *args],
                                stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def test_folder_environment_and_arguments(self):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            code = self.run_client("report", ["one two", "-v", "three"], FOO="ok fine", BAR="not passed")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0)
        with open(self.out, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.realpath(self.tmp), "ok fine", "unset", server.User.current().home,
                              "-v", "--", "./one two", "./three"])

    def test_variable_with_a_value_that_isn_t_allowed(self):
        self.assertEqual(self.run_client("report", [], FOO="not ok"), 0)
        with open(self.out, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines()[1], "")

    def test_exit_code(self):
        self.assertEqual(self.run_client("status", []), 7)

    def test_refused_argument_starts_the_plain_program(self):
        with mock.patch.object(client.os, "execv", side_effect=SystemExit(42)) as execv, \
                mock.patch.object(client, "plain_path", return_value="/usr/bin/plain-report"):
            self.assertEqual(self.run_client("report", ["--load-extension=/x"]), 42)
        execv.assert_called_once_with("/usr/bin/plain-report", ["/usr/bin/plain-report", "--load-extension=/x"])
        self.assertFalse(os.path.exists(self.out))

    def test_unknown_program_starts_the_plain_program(self):
        with mock.patch.object(client.os, "execv", side_effect=SystemExit(42)) as execv, \
                mock.patch.object(client, "plain_path", return_value="/usr/bin/unknown"):
            self.assertEqual(self.run_client("unknown", ["x"]), 42)
        execv.assert_called_once_with("/usr/bin/unknown", ["/usr/bin/unknown", "x"])

    def test_no_launcher_starts_the_plain_program(self):
        def refuse():
            raise ConnectionRefusedError("no")

        with mock.patch.object(client, "connect", refuse), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(client.os, "execv", side_effect=SystemExit(42)) as execv, \
                mock.patch.object(client, "plain_path", return_value="/usr/bin/report"):
            with self.assertRaises(SystemExit):
                client.run("report", ["x"], client.__file__)
        execv.assert_called_once_with("/usr/bin/report", ["/usr/bin/report", "x"])

    def test_a_closed_connection_starts_the_plain_program(self):
        def closed():
            ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            theirs.close()
            return ours

        with mock.patch.object(client, "connect", closed), contextlib.redirect_stderr(io.StringIO()) as err, \
                mock.patch.object(client.os, "execv", side_effect=SystemExit(42)) as execv, \
                mock.patch.object(client, "plain_path", return_value="/usr/bin/report"):
            with self.assertRaises(SystemExit):
                client.run("report", ["x"], client.__file__)
        execv.assert_called_once_with("/usr/bin/report", ["/usr/bin/report", "x"])
        self.assertIn("the launcher didn't take the request", err.getvalue())

    def test_config_error_fails_without_the_plain_program(self):
        with mock.patch.object(client.os, "execv") as execv:
            code = self.run_client("broken", [])
        execv.assert_not_called()
        self.assertIn("unknown variable group nothing", code)

    def test_sigpipe_and_sigxfsz_are_not_ignored(self):
        self.assertEqual(self.run_client("pipe", []), 0)
        with open(self.out, encoding="utf-8") as f:
            ignored = int(f.read().split()[1], 16)
        self.assertFalse(ignored & (1 << (signal.SIGPIPE - 1)))
        self.assertFalse(ignored & (1 << (signal.SIGXFSZ - 1)))

    def test_program_that_can_t_start(self):
        self.assertEqual(self.run_client("missing", []), 127)

    def test_signal_of_the_program(self):
        process = self.spawn_client("killed")
        process.communicate(timeout=10)
        self.assertEqual(process.returncode, -signal.SIGTERM)

    def test_signals_to_stop_pass_on(self):
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number):
                if os.path.exists(self.out):
                    os.unlink(self.out)
                process = self.spawn_client("sleeper")
                deadline = time.monotonic() + 10
                while not os.path.exists(self.out) and time.monotonic() < deadline:
                    time.sleep(0.05)
                process.send_signal(number)
                process.communicate(timeout=10)
                self.assertEqual(process.returncode, -number)

    def test_started_goes_to_the_server_s_log(self):
        self.assertEqual(self.run_client("status", []), 7)
        with open(self.log, encoding="utf-8") as f:
            self.assertIn("confined-run: status started", f.read())

    def test_request_without_fds(self):
        launcher = self.connect()
        launcher.send(b'{"program": "status"}')
        messages = []
        while True:
            data = launcher.recv(4096)
            if not data:
                break
            messages.append(data)
        launcher.close()
        self.assertEqual(messages[-1], b'{"exit": 7}')


if __name__ == "__main__":
    unittest.main()
