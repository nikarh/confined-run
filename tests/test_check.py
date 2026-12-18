"""server --check: what it reports for a config, and its exit status."""

import contextlib
import io
import os
import tomllib
import unittest

from tests.support import EXAMPLES, TempDir, server, write_config

USER = server.User("someone", 1234, "/home/someone")


def check(text, client="/nonexistent/confined-run"):
    return server.check_config(tomllib.loads(text), USER, client)


class CheckConfig(TempDir, unittest.TestCase):
    def assert_error(self, text, fragment):
        errors, _ = check(text)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def assert_warning(self, text, fragment):
        errors, warnings = check(text)
        self.assertEqual(errors, [])
        self.assertTrue(any(fragment in w for w in warnings), warnings)

    def test_example_is_valid(self):
        with open(EXAMPLES / "programs.toml", "rb") as f:
            config = tomllib.load(f)
        config["vars"]["electron"]["file"] = write_config(self.tmp, "name=electron39\n")
        self.assertEqual(server.check_config(config, USER, "/nonexistent"), ([], []))

    def test_a_small_valid_config(self):
        self.assertEqual(check('[program.a]\nstart = ["/usr/bin/a"]\n'), ([], []))

    def test_unknown_top_level_key(self):
        self.assert_error('programs = 1\n[program.a]\nstart = ["/a"]\n', "unknown key programs")

    def test_program_keys_and_types(self):
        self.assert_error('[program.a]\nstart = ["/a"]\nneeds-keepassxc = true\n', "unknown key needs-keepassxc")
        self.assert_error('[program.a]\nstart = "/a"\n', "start must be a list")
        self.assert_error('[program.a]\narguments = {}\n', "start is missing")
        self.assert_error('[program.a]\nstart = ["/a"]\nargs = []\n', "args is now [program.a.arguments]")
        self.assert_error('[program.a]\nstart = ["/a"]\narguments = { flags = ["-n"] }\n', "parser has to be")

    def test_start_has_to_be_absolute(self):
        self.assert_error('[program.a]\nstart = ["a"]\n', "absolute path, not 'a'")
        self.assert_error('[program.a]\nstart = ["{user}/a"]\n', "absolute path, not 'someone/a'")
        self.assertEqual(check('[program.a]\nstart = ["{home}/a"]\n'), ([], []))

    def test_regular_expressions_compile(self):
        self.assert_error('[program.a]\nstart = ["/a"]\narguments = { parser = "gnu", open = ["(x"] }\n',
                          "is not a regular expression")
        self.assert_error('[lists]\nl = ["[x"]\n[program.a]\nstart = ["/a"]\narguments = { parser = "gnu", '
                          'open = ["@l"] }\n', "not a regular")
        self.assert_error('[program.a]\nstart = ["/a"]\narguments = { parser = "gnu", options = { "-x" = "(" } }\n',
                          "is not a regular expression")
        self.assert_error('[env.e]\n"(" = ".*"\n', "not a regular expression")
        self.assert_error('[env.e]\nX = "*"\n', "not a regular expression")
        self.assert_error('[vars.v]\nfile = "/f"\nmatch = "("\nvalue = "x"\n', "not a regular expression")

    def test_lists(self):
        self.assert_error('[program.a]\nstart = ["/a"]\narguments = { parser = "gnu", open = ["@none"] }\n',
                          "unknown list @none")
        self.assert_error('[program.a]\nstart = ["/a"]\nsession-bus = ["@none"]\n', "unknown list @none")
        self.assert_error('[lists]\nl = "x"\n', "[lists] l must be a list")
        self.assert_warning('[lists]\nl = ["@m"]\nm = ["x"]\n[program.a]\nstart = ["/a"]\n', "other lists")

    def test_env_groups(self):
        self.assert_error('[program.a]\nstart = ["/a"]\npass-env = ["none"]\n', "unknown variable group none")
        self.assert_error('[defaults]\npass-env = ["none"]\n[program.a]\nstart = ["/a"]\n', "unknown variable group")
        self.assert_error('[env.e]\nX = 1\n', "may only have strings")

    def test_defaults(self):
        self.assert_error('[defaults]\nset_env = {}\n', "[defaults]: unknown key set_env")
        self.assert_error('[defaults]\npass-env = "e"\n', "pass-env must be a list")
        self.assert_error('[defaults.set-env]\nX = "{nothing}"\n', "unknown variable {nothing}")

    def test_variables(self):
        self.assert_error('[program.a]\nstart = ["/a"]\nset-env = { X = "{nothing}" }\n', "unknown variable {nothing}")
        self.assert_error('[program.a]\nstart = ["/a"]\nsession-bus = ["--own={x}"]\n', "unknown variable {x}")
        self.assert_error('[vars.v]\nfile = "/f"\n', "needs file, match and value")
        self.assert_error('[vars.home]\nfile = "/f"\nmatch = "x"\nvalue = "x"\n', "built in")
        self.assert_error('[vars.Big]\nfile = "/f"\nmatch = "x"\nvalue = "x"\n', "lowercase")

    def test_a_variable_from_a_file(self):
        path = write_config(self.tmp, "name=electron39\n")
        text = f'[vars.e]\nfile = "{path}"\nmatch = "^name=(.*)"\nvalue = "/usr/lib/{{1}}/electron"\n' \
               '[program.a]\nstart = ["{e}"]\n'
        self.assertEqual(check(text), ([], []))
        relative = text.replace("/usr/lib/{1}", "{1}")
        self.assert_error(relative, "absolute path, not 'electron39/electron'")

    def test_a_variable_that_cant_be_read_here_is_a_warning(self):
        text = '[vars.e]\nfile = "/nothing/here"\nmatch = "x"\nvalue = "/x"\n[program.a]\nstart = ["{e}"]\n'
        self.assert_warning(text, "can't be expanded here (No such file or directory)")
        path = write_config(self.tmp, "nothing\n")
        self.assert_warning(text.replace("/nothing/here", path), "can't be expanded here")

    def test_names(self):
        self.assert_error('[program.a]\nstart = ["/a"]\naliases = ["b/c"]\n', "can't be the name of a link")
        self.assert_warning('[program.a]\nstart = ["/a"]\naliases = ["b"]\n[program.b]\nstart = ["/b"]\n',
                            "already the name of [program.a]")

    def test_options_that_need_session_bus(self):
        for key in ("system-bus = []", "security-context = false", "needs-unlocked-secrets = true"):
            with self.subTest(key=key):
                self.assert_warning(f'[program.a]\nstart = ["/a"]\n{key}\n', "does nothing without session-bus")

    def test_no_programs(self):
        self.assert_warning("", "every start is refused")

    def test_plain(self):
        self.assert_error('[program.a]\nstart = ["/a"]\nplain = "bin/a"\n', "plain has to be an absolute path")
        client = os.path.join(self.tmp, "confined-run")
        with open(client, "w", encoding="utf-8"):
            pass
        link = os.path.join(self.tmp, "a")
        os.symlink(client, link)
        errors, _ = check(f'[program.a]\nstart = ["/a"]\nplain = "{link}"\n', client)
        self.assertTrue(any("is " + client + " itself" in e for e in errors), errors)
        errors, _ = check('[program.a]\nstart = ["/a"]\n', client)
        self.assertEqual(errors, [])


class CheckCommand(TempDir, unittest.TestCase):
    def run_check(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            server.main(["--check", *argv])
        return stop.exception.code, out.getvalue(), err.getvalue()

    def test_valid(self):
        path = write_config(self.tmp, '[program.a]\nstart = ["/a"]\n[program.b]\nstart = ["/b"]\n')
        self.assertEqual(self.run_check(path), (0, f"{path}: 2 programs, valid\n", ""))

    def test_invalid(self):
        path = write_config(self.tmp, '[program.a]\nstart = ["a"]\narguments = { parser = "gnu", open = ["("] }\n')
        code, out, err = self.run_check(path)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(f"confined-run: {path}: [program.a]: start has to begin with an absolute path", err)
        self.assertIn("is not a regular expression", err)

    def test_warnings_alone_are_valid(self):
        path = write_config(self.tmp, '[program.a]\nstart = ["/a"]\nsecurity-context = false\n')
        code, _, err = self.run_check(path)
        self.assertEqual(code, 0)
        self.assertIn("warning: [program.a]: security-context does nothing without session-bus", err)

    def test_toml_error(self):
        path = write_config(self.tmp, "[program.a\n")
        code, _, err = self.run_check(path)
        self.assertEqual(code, 1)
        self.assertIn(path, err)

    def test_missing_file(self):
        code, _, err = self.run_check(os.path.join(self.tmp, "none.toml"))
        self.assertEqual(code, 1)
        self.assertIn("No such file or directory", err)

    def test_default_path(self):
        path = write_config(self.tmp, '[program.a]\nstart = ["/a"]\n')
        old, server.CONFIG = server.CONFIG, path
        try:
            self.assertEqual(self.run_check()[0], 0)
        finally:
            server.CONFIG = old

    def test_usage(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            server.main(["--check", "a", "b"])
        self.assertEqual(stop.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
