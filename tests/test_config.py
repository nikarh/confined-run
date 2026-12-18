"""The server's reading of programs.toml: lookup, arguments, environment, variables, lists, refusals."""

import os
import re
import tomllib
import unittest
from unittest import mock

from tests.support import EXAMPLES, TempDir, server, write_config

USER = server.User("someone", 1234, "/home/someone")


def parse(text):
    return tomllib.loads(text)


def build(config, name, args=(), env=None):
    program = server.find_program(config, name)
    return server.command_and_environment(config, program, list(args), env or {}, USER)


class LoadConfig(TempDir, unittest.TestCase):
    def test_reads_toml(self):
        path = write_config(self.tmp, '[program.a]\nstart = ["/bin/a"]\n')
        self.assertEqual(server.load_config(path), {"program": {"a": {"start": ["/bin/a"]}}})

    def test_default_path_is_read_at_call_time(self):
        path = write_config(self.tmp, '[program.b]\nstart = ["/bin/b"]\n')
        with mock.patch.object(server, "CONFIG", path):
            self.assertIn("b", server.load_config()["program"])

    def test_invalid_toml_names_the_file(self):
        path = write_config(self.tmp, "[program.a\n")
        with self.assertRaises(server.ConfigError) as caught:
            server.load_config(path)
        self.assertIn(path, str(caught.exception))

    def test_missing_file_is_an_os_error(self):
        with self.assertRaises(OSError):
            server.load_config(os.path.join(self.tmp, "nothing.toml"))


class FindProgram(unittest.TestCase):
    CONFIG = parse('''
        [program.code]
        aliases = ["code-oss"]
        start = ["/usr/bin/code"]

        [program.other]
        aliases = ["code"]
        start = ["/usr/bin/other"]
    ''')

    def test_by_name(self):
        self.assertEqual(server.find_program(self.CONFIG, "code")["start"], ["/usr/bin/code"])

    def test_by_alias(self):
        self.assertEqual(server.find_program(self.CONFIG, "code-oss")["start"], ["/usr/bin/code"])

    def test_first_table_wins(self):
        config = parse('[program.x]\naliases = ["y"]\nstart = ["/x"]\n[program.y]\nstart = ["/y"]\n')
        self.assertEqual(server.find_program(config, "y")["start"], ["/x"])

    def test_unknown_program_is_refused(self):
        with self.assertRaisesRegex(server.Refused, "firefox is not in /etc/confined-run/programs.toml"):
            server.find_program(self.CONFIG, "firefox")

    def test_no_programs_at_all_is_refused(self):
        with self.assertRaises(server.Refused):
            server.find_program({}, "firefox")

    def test_unknown_key_is_an_error(self):
        config = parse('[program.a]\nstart = ["/a"]\nneeds-unlocked-secret = true\n')
        with self.assertRaisesRegex(server.ConfigError, "unknown key needs-unlocked-secret"):
            server.find_program(config, "a")

    def test_wrong_types_are_errors(self):
        for text in ['start = "/a"', 'start = ["/a"]\nargs = "x"', 'start = ["/a"]\nargs = [1]',
                     'start = ["/a"]\nneeds-unlocked-secrets = "yes"', 'start = ["/a"]\nset-env = { A = 1 }',
                     'start = ["/a"]\nplain = ["/a"]', 'start = ["/a"]\nsecurity-context = 0']:
            with self.subTest(text=text), self.assertRaises(server.ConfigError):
                server.find_program(parse(f"[program.a]\n{text}\n"), "a")

    def test_start_is_needed(self):
        for text in ["", "start = []"]:
            with self.subTest(text=text), self.assertRaisesRegex(server.ConfigError, "start is missing"):
                server.find_program(parse(f"[program.a]\n{text}\n"), "a")

    def test_every_key(self):
        config = parse('''
            [program.a]
            start = ["/a"]
            plain = "/usr/bin/a"
            args = []
            pass-env = []
            set-env = {}
            session-bus = []
            system-bus = []
            needs-unlocked-secrets = true
            security-context = false
            aliases = []
        ''')
        self.assertEqual(set(server.find_program(config, "a")), set(server.PROGRAM_KEYS))


class Arguments(unittest.TestCase):
    CONFIG = parse('''
        [lists]
        page = ['https?://.*', '/.*']

        [program.none]
        start = ["/none"]

        [program.empty]
        start = ["/empty"]
        args = []

        [program.some]
        start = ["/some", "--fixed"]
        args = ["@page", "--new-window", '-[ab]', '.*\\.txt']
    ''')

    def command(self, name, *args):
        return build(self.CONFIG, name, args)[0]

    def test_no_args_key_allows_no_arguments(self):
        self.assertEqual(self.command("none"), ["/none"])
        with self.assertRaises(server.Refused):
            self.command("none", "x")

    def test_empty_args_allows_no_arguments(self):
        with self.assertRaises(server.Refused):
            self.command("empty", "")

    def test_allowed_arguments_follow_start(self):
        self.assertEqual(self.command("some", "--new-window", "https://example.org", "-a", "/tmp/x"),
                         ["/some", "--fixed", "--new-window", "https://example.org", "-a", "/tmp/x"])

    def test_every_argument_has_to_match(self):
        with self.assertRaisesRegex(server.Refused, r"the argument '--load-extension=/x' isn't allowed"):
            self.command("some", "https://example.org", "--load-extension=/x")

    def test_whole_argument_has_to_match(self):
        for arg in ["--new-window2", "x--new-window", "-ab", "notes.txt.sh", "ftp://example.org"]:
            with self.subTest(arg=arg), self.assertRaises(server.Refused):
                self.command("some", arg)

    def test_dot_matches_newlines(self):
        self.assertEqual(self.command("some", "a\nb.txt"), ["/some", "--fixed", "a\nb.txt"])
        self.assertEqual(self.command("some", "https://x/\n--y"), ["/some", "--fixed", "https://x/\n--y"])

    def test_long_argument_is_shortened_in_the_reason(self):
        with self.assertRaises(server.Refused) as caught:
            self.command("some", "--x" + "y" * 500)
        self.assertLess(len(str(caught.exception)), 150)
        self.assertIn("...", str(caught.exception))

    def test_unknown_list_is_an_error(self):
        config = parse('[program.a]\nstart = ["/a"]\nargs = ["@nothing"]\n')
        with self.assertRaisesRegex(server.ConfigError, "unknown list @nothing"):
            build(config, "a", ["x"])


class Lists(unittest.TestCase):
    def test_expands_in_place(self):
        config = {"lists": {"one": ["a", "b"], "two": ["c"]}}
        self.assertEqual(server.expand_lists(config, ["x", "@one", "y", "@two"]), ["x", "a", "b", "y", "c"])

    def test_lists_are_not_expanded_again(self):
        config = {"lists": {"one": ["@two"], "two": ["c"]}}
        self.assertEqual(server.expand_lists(config, ["@one"]), ["@two"])

    def test_unknown_list(self):
        with self.assertRaises(server.ConfigError):
            server.expand_lists({"lists": {}}, ["@x"])
        with self.assertRaises(server.ConfigError):
            server.expand_lists({}, ["@x"])


class Environment(unittest.TestCase):
    CONFIG = parse('''
        [env.desktop]
        WAYLAND_DISPLAY = 'wayland-\\d+'
        'LC_[A-Z]+' = '.*'

        [env.editor]
        PATH = '.*'

        [defaults]
        pass-env = ["desktop"]

        [defaults.set-env]
        HOME = "{home}"
        PATH = "/usr/bin"
        SHELL = "/bin/sh"

        [program.plain]
        start = ["/plain"]

        [program.editor]
        start = ["/editor"]
        pass-env = ["editor"]
        set-env = { SHELL = "/bin/bash" }

        [program.nothing]
        start = ["/nothing"]
        pass-env = []

        [program.broken]
        start = ["/broken"]
        pass-env = ["missing"]
    ''')
    CALLER = {"WAYLAND_DISPLAY": "wayland-1", "LC_ALL": "C", "LC_9": "x", "PATH": "/home/someone/bin:/usr/bin",
              "LD_PRELOAD": "/tmp/x.so", "HOME": "/tmp/elsewhere", "SHELL": "/bin/zsh"}

    def env(self, name, caller=None):
        return build(self.CONFIG, name, env=self.CALLER if caller is None else caller)[1]

    def test_defaults(self):
        self.assertEqual(self.env("plain"), {"HOME": "/home/someone", "PATH": "/usr/bin", "SHELL": "/bin/sh",
                                             "WAYLAND_DISPLAY": "wayland-1", "LC_ALL": "C"})

    def test_only_listed_variables_with_matching_values_pass(self):
        self.assertNotIn("LD_PRELOAD", self.env("plain"))
        self.assertNotIn("LC_9", self.env("plain"))
        self.assertNotIn("WAYLAND_DISPLAY", self.env("plain", {"WAYLAND_DISPLAY": "wayland-1/../x"}))
        self.assertNotIn("WAYLAND_DISPLAY", self.env("plain", {"WAYLAND_DISPLAY": "wayland-1\n"}))

    def test_the_whole_value_has_to_match_and_dot_matches_newlines(self):
        self.assertEqual(self.env("plain", {"LC_ALL": "a\nb"})["LC_ALL"], "a\nb")

    def test_a_program_s_groups_replace_the_default_groups(self):
        env = self.env("editor")
        self.assertNotIn("WAYLAND_DISPLAY", env)
        self.assertEqual(env["PATH"], "/home/someone/bin:/usr/bin")

    def test_set_env_of_the_program_comes_last(self):
        self.assertEqual(self.env("editor")["SHELL"], "/bin/bash")
        config = parse('[env.e]\nX = ".*"\n[program.a]\nstart = ["/a"]\npass-env = ["e"]\nset-env = { X = "set" }\n')
        self.assertEqual(build(config, "a", env={"X": "caller"})[1]["X"], "set")

    def test_passed_variables_replace_the_default_set_env(self):
        self.assertEqual(self.env("editor")["PATH"], "/home/someone/bin:/usr/bin")

    def test_empty_pass_env(self):
        self.assertEqual(self.env("nothing"), {"HOME": "/home/someone", "PATH": "/usr/bin", "SHELL": "/bin/sh"})

    def test_unknown_group_is_an_error(self):
        with self.assertRaisesRegex(server.ConfigError, "unknown variable group missing"):
            self.env("broken")

    def test_no_defaults(self):
        config = parse('[program.a]\nstart = ["/a"]\n')
        self.assertEqual(build(config, "a", env=self.CALLER)[1], {})


class Variables(TempDir, unittest.TestCase):
    def test_builtin_variables(self):
        config = parse('[program.a]\nstart = ["{lib}/a", "{home}", "{user}", "{uid}", "{runtime}"]\n')
        self.assertEqual(build(config, "a")[0],
                         ["/usr/lib/confined-run/a", "/home/someone", "someone", "1234", "/run/user/1234"])

    def test_in_set_env_and_defaults(self):
        config = parse('[defaults.set-env]\nA = "{runtime}/bus"\n'
                       '[program.a]\nstart = ["/a"]\nset-env = { B = "{lib}/bin" }\n')
        self.assertEqual(build(config, "a")[1], {"A": "/run/user/1234/bus", "B": "/usr/lib/confined-run/bin"})

    def test_not_in_arguments(self):
        config = parse('[program.a]\nstart = ["/a"]\nargs = [".*"]\n')
        self.assertEqual(build(config, "a", ["{home}"])[0], ["/a", "{home}"])

    def test_unknown_variable_is_refused(self):
        config = parse('[program.a]\nstart = ["{nothing}"]\n')
        with self.assertRaisesRegex(server.Refused, r"unknown variable \{nothing\}"):
            build(config, "a")

    def test_only_lowercase_names_are_variables(self):
        config = parse('[program.a]\nstart = ["/a"]\nset-env = { X = "{Home} {1} {}" }\n')
        self.assertEqual(build(config, "a")[1]["X"], "{Home} {1} {}")

    def vars_config(self, text, match, value="/usr/lib/{1}/electron"):
        path = os.path.join(self.tmp, "script")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return parse(f'''
            [vars.electron]
            file = "{path}"
            match = '{match}'
            value = "{value}"

            [program.a]
            start = ["{{electron}}", "{{electron}}"]
        ''')

    def test_from_a_file(self):
        config = self.vars_config("#!/bin/sh\nname=electron39\nexec x\n", r"^name=(electron\d+)")
        self.assertEqual(build(config, "a")[0], ["/usr/lib/electron39/electron"] * 2)

    def test_read_once(self):
        config = self.vars_config("name=electron39\n", r"^name=(electron\d+)")
        variables = server.Variables(config, USER)
        self.assertEqual(variables["electron"], "/usr/lib/electron39/electron")
        os.unlink(config["vars"]["electron"]["file"])
        self.assertEqual(variables.expand("{electron}"), "/usr/lib/electron39/electron")

    def test_only_read_when_used(self):
        config = parse('[vars.x]\nfile = "/nothing/here"\nmatch = "."\nvalue = "x"\n[program.a]\nstart = ["/a"]\n')
        self.assertEqual(build(config, "a")[0], ["/a"])

    def test_no_match_is_refused(self):
        config = self.vars_config("nothing\n", r"^name=(electron\d+)")
        with self.assertRaisesRegex(server.Refused, "is not in"):
            build(config, "a")

    def test_group_zero_and_unmatched_groups(self):
        config = self.vars_config("v=3\n", r"^v=(\d)(x)?", "[{0}][{2}]")
        self.assertEqual(build(config, "a")[0], ["[v=3][]"] * 2)

    def test_incomplete_spec_is_an_error(self):
        config = parse('[vars.x]\nfile = "/etc/hostname"\n[program.a]\nstart = ["{x}"]\n')
        with self.assertRaises(server.ConfigError):
            build(config, "a")


class RunningAndFolders(TempDir, unittest.TestCase):
    def user(self):
        runtime = self.tmp

        class Local(server.User):
            @property
            def runtime(self):
                return runtime

        return Local("someone", 1234, "/home/someone")

    def test_running(self):
        user = self.user()
        self.assertFalse(server.running("app", user))
        os.makedirs(f"{self.tmp}/confined-run/app-{os.getpid()}")
        os.makedirs(f"{self.tmp}/confined-run/other-app-999999999")
        self.assertTrue(server.running("app", user))
        self.assertFalse(server.running("other-app", user))
        self.assertFalse(server.running("other", user))

    def test_private_folders_are_private(self):
        folder = server.private_folder("app", self.user())
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(f"{self.tmp}/confined-run").st_mode & 0o777, 0o700)

    def test_private_folder(self):
        user = self.user()
        os.makedirs(f"{self.tmp}/confined-run/old-999999999/x")
        os.makedirs(f"{self.tmp}/confined-run/alive-{os.getppid()}")
        folder = server.private_folder("app", user)
        self.assertEqual(folder, f"{self.tmp}/confined-run/app-{os.getpid()}")
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(sorted(os.listdir(f"{self.tmp}/confined-run")),
                         sorted([f"alive-{os.getppid()}", f"app-{os.getpid()}"]))


class User(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(USER.runtime, "/run/user/1234")
        self.assertEqual(USER.address, "\0confined-run/1234")

    def test_current(self):
        self.assertEqual(server.User.current().uid, os.getuid())


class ExampleConfig(unittest.TestCase):
    """The example that the package installs is a valid config."""

    def test_valid(self):
        config = server.load_config(str(EXAMPLES / "programs.toml"))
        self.assertTrue(config["program"])
        for key, program in config["program"].items():
            with self.subTest(program=key):
                self.assertIs(server.find_program(config, key), program)
                for alias in program.get("aliases", []):
                    self.assertIs(server.find_program(config, alias), program)
                for field in ("args", "session-bus", "system-bus"):
                    for pattern in server.expand_lists(config, program.get(field, [])):
                        re.compile(pattern)
                defaults = config.get("defaults", {})
                for group in program.get("pass-env", defaults.get("pass-env", [])):
                    self.assertIn(group, config["env"])
                variables = set(re.findall(r"\{([a-z_]+)\}", str(program))) - {"home", "user", "uid", "runtime",
                                                                                 "lib"}
                self.assertLessEqual(variables, set(config.get("vars", {})))

    def test_env_patterns_compile(self):
        config = server.load_config(str(EXAMPLES / "programs.toml"))
        for group, entries in config["env"].items():
            for name, pattern in entries.items():
                with self.subTest(group=group, name=name):
                    re.compile(name)
                    re.compile(pattern)

    def test_a_start_without_variables_from_files(self):
        config = server.load_config(str(EXAMPLES / "programs.toml"))
        command, env, _ = build(config, "firefox", ["https://example.org"],
                                {"WAYLAND_DISPLAY": "wayland-1", "LD_PRELOAD": "/x.so"})
        self.assertEqual(command, ["/usr/lib/firefox/firefox", "https://example.org"])
        self.assertEqual(env["PATH"], "/usr/lib/confined-run/bin:/usr/bin")
        self.assertEqual(env["HOME"], "/home/someone")
        self.assertNotIn("LD_PRELOAD", env)
        with self.assertRaises(server.Refused):
            build(config, "firefox", ["--remote-debugging-port=9222"])


if __name__ == "__main__":
    unittest.main()
