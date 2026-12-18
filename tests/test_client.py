"""The client: its command line, the user outside of a namespace, and the plain program it falls back to."""

import contextlib
import io
import os
import unittest
from unittest import mock

from tests.support import SRC, TempDir, client, write_config

OWN = str(SRC / "confined-run")


class Parse(unittest.TestCase):
    def test_link_name_is_the_program_and_all_arguments_are_its(self):
        self.assertEqual(client.parse(["/usr/local/bin/firefox", "--help"]), ("run", "firefox", ["--help"]))
        self.assertEqual(client.parse(["firefox", "--version", "--", "-x"]),
                         ("run", "firefox", ["--version", "--", "-x"]))
        self.assertEqual(client.parse(["code-oss"]), ("run", "code-oss", []))

    def test_own_options(self):
        self.assertEqual(client.parse(["confined-run", "--help"]), ("help", None, []))
        self.assertEqual(client.parse(["/usr/bin/confined-run", "-h"]), ("help", None, []))
        self.assertEqual(client.parse(["confined-run", "--version"]), ("version", None, []))

    def test_program_first(self):
        self.assertEqual(client.parse(["confined-run", "firefox", "--help"]), ("run", "firefox", ["--help"]))
        self.assertEqual(client.parse(["/usr/bin/confined-run", "firefox"]), ("run", "firefox", []))

    def test_double_dash(self):
        self.assertEqual(client.parse(["confined-run", "--", "firefox", "--version"]),
                         ("run", "firefox", ["--version"]))
        self.assertEqual(client.parse(["confined-run", "--", "-x"]), ("run", "-x", []))

    def test_usage_errors(self):
        for argv in (["confined-run"], ["confined-run", "--"], ["confined-run", "--verbose", "firefox"],
                     ["confined-run", "/usr/bin/firefox"], ["confined-run", "--", ""], ["confined-run", ".."],
                     ["confined-run", "--", "a/b"]):
            with self.subTest(argv=argv), self.assertRaises(client.UsageError):
                client.parse(argv)

    def test_no_argv(self):
        with self.assertRaises(client.UsageError):
            client.parse([])


class Main(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                client.main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_help(self):
        code, out, _ = self.run_main(["confined-run", "--help"])
        self.assertEqual(code, 0)
        self.assertIn("confined-run [--] <program>", out)

    def test_version(self):
        self.assertEqual(self.run_main(["confined-run", "--version"]), (0, f"confined-run {client.VERSION}\n", ""))

    def test_usage_error(self):
        code, out, err = self.run_main(["confined-run"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no program given", err)
        self.assertIn("Usage:", err)

    def test_through_a_link_help_is_the_program_s(self):
        with mock.patch.object(client, "run") as run:
            self.run_main(["/usr/local/bin/firefox", "--help"])
        run.assert_called_once_with("firefox", ["--help"], OWN)


class OutsideUid(unittest.TestCase):
    def test_no_namespace(self):
        self.assertEqual(client.outside_uid(1000, "         0          0 4294967295\n"), 1000)

    def test_root_in_a_namespace(self):
        self.assertEqual(client.outside_uid(0, "         0       1000          1\n"), 1000)

    def test_ranges(self):
        uid_map = "0 1000 1\n1 100000 65536\n"
        self.assertEqual(client.outside_uid(0, uid_map), 1000)
        self.assertEqual(client.outside_uid(1, uid_map), 100000)
        self.assertEqual(client.outside_uid(1000, uid_map), 100999)
        self.assertEqual(client.outside_uid(65536, uid_map), 165535)

    def test_not_mapped_or_unreadable(self):
        self.assertEqual(client.outside_uid(70000, "0 1000 1\n"), 70000)
        self.assertEqual(client.outside_uid(5, ""), 5)
        self.assertEqual(client.outside_uid(0, "garbage\n0 1000 1\n"), 1000)

    def test_this_process(self):
        with open("/proc/self/uid_map", encoding="utf-8") as f:
            self.assertEqual(client.user(), client.outside_uid(os.getuid(), f.read()))


class PlainPath(TempDir, unittest.TestCase):
    def test_default(self):
        self.assertEqual(client.plain_path("firefox", os.path.join(self.tmp, "nothing.toml")), "/usr/bin/firefox")

    def test_from_the_config(self):
        path = write_config(self.tmp, '''
            [program.code]
            aliases = ["code-oss"]
            start = ["/x"]
            plain = "/usr/bin/code"

            [program.other]
            aliases = ["code-oss"]
            start = ["/y"]
            plain = "/usr/bin/other"

            [program.firefox]
            start = ["/usr/lib/firefox/firefox"]
        ''')
        self.assertEqual(client.plain_path("code", path), "/usr/bin/code")
        self.assertEqual(client.plain_path("code-oss", path), "/usr/bin/code")
        self.assertEqual(client.plain_path("firefox", path), "/usr/bin/firefox")
        self.assertEqual(client.plain_path("other", path), "/usr/bin/other")

    def test_broken_config(self):
        path = write_config(self.tmp, "[program.code\n")
        self.assertEqual(client.plain_path("code", path), "/usr/bin/code")
        path = write_config(self.tmp, "program = 1\n")
        self.assertEqual(client.plain_path("code", path), "/usr/bin/code")


class Plain(TempDir, unittest.TestCase):
    """What starts when the launcher doesn't start the program."""

    def plain(self, name, config_text, args=()):
        config = write_config(self.tmp, config_text)
        err = io.StringIO()
        with mock.patch.object(client.os, "execv", side_effect=OSError(99, "not executed")) as execv, \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            client.plain(name, list(args), "no launcher", OWN, config)
        return execv, stop.exception.code, err.getvalue()

    def test_starts_the_plain_program(self):
        execv, _, err = self.plain("app", '[program.app]\nstart = ["/x"]\nplain = "/opt/app/bin/app"\n', ["-a", "b"])
        execv.assert_called_once_with("/opt/app/bin/app", ["/opt/app/bin/app", "-a", "b"])
        self.assertIn("no launcher, so the plain app starts", err)

    def test_default_is_usr_bin(self):
        execv, _, _ = self.plain("app", "")
        execv.assert_called_once_with("/usr/bin/app", ["/usr/bin/app"])

    def test_a_link_to_the_client_is_never_started(self):
        link = os.path.join(self.tmp, "app")
        os.symlink(OWN, link)
        execv, code, err = self.plain("app", f'[program.app]\nstart = ["/x"]\nplain = "{link}"\n')
        execv.assert_not_called()
        self.assertEqual(code, 126)
        self.assertIn("is confined-run itself", err)

    def test_a_hard_link_to_the_client_is_never_started(self):
        own = os.path.join(self.tmp, "confined-run")
        with open(own, "w", encoding="utf-8"):
            pass
        link = os.path.join(self.tmp, "app")
        os.link(own, link)
        config = write_config(self.tmp, f'[program.app]\nstart = ["/x"]\nplain = "{link}"\n')
        with mock.patch.object(client.os, "execv") as execv, contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as stop:
            client.plain("app", [], "refused", own, config)
        execv.assert_not_called()
        self.assertEqual(stop.exception.code, 126)

    def test_relative_plain_is_not_started(self):
        execv, code, err = self.plain("app", '[program.app]\nstart = ["/x"]\nplain = "bin/app"\n')
        execv.assert_not_called()
        self.assertEqual(code, 126)
        self.assertIn("absolute path", err)

    def test_missing_program(self):
        config = write_config(self.tmp, f'[program.app]\nstart = ["/x"]\nplain = "{self.tmp}/nothing"\n')
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as stop:
            client.plain("app", [], "refused", OWN, config)
        self.assertEqual(stop.exception.code, 127)
        self.assertIn("No such file", err.getvalue())

    def test_leads_here(self):
        self.assertTrue(client.leads_here(OWN, OWN))
        self.assertFalse(client.leads_here("/usr/bin/env", OWN))
        self.assertFalse(client.leads_here(f"{self.tmp}/nothing", OWN))


if __name__ == "__main__":
    unittest.main()
