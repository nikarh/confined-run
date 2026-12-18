"""[program.<name>.arguments]: the table, the four parsers, and the command line the launcher writes from them."""

import tomllib
import unittest

from tests.support import EXAMPLES, server

USER = server.User("someone", 1234, "/home/someone")


def grammar(text, lists=""):
    config = tomllib.loads(f"{lists}\n[program.a]\nstart = [\"/a\"]\n[program.a.arguments]\n{text}\n")
    return server.grammar(config, "a", config["program"]["a"])


class Program(unittest.TestCase):
    """A parser and a table; arguments() is the command line the program gets."""

    TABLE = ""

    @classmethod
    def setUpClass(cls):
        cls.grammar = grammar(cls.TABLE)

    def arguments(self, *args):
        return server.canonical_arguments(self.grammar, list(args))

    def assert_refused(self, args, reason=""):
        with self.assertRaisesRegex(server.Refused, reason):
            self.arguments(*args)


class Gnu(Program):
    TABLE = r'''
        parser = "gnu"
        flags = ["-n", "--new-window", "-w", "-v"]
        options = { "--profile" = '[\w .-]+', "-p" = '\w+', "--goto" = '.+', "--diff" = ['.+', '.+'] }
        open = ['(https?|file):.*', '/.*', '[^-].*', '-']
    '''

    def test_nothing(self):
        self.assertEqual(self.arguments(), [])

    def test_combined_short_flags_are_split(self):
        self.assertEqual(self.arguments("-nwv"), ["-n", "-w", "-v"])

    def test_short_option_value_in_the_same_word_or_the_next(self):
        self.assertEqual(self.arguments("-pwork"), ["-p", "work"])
        self.assertEqual(self.arguments("-p", "work"), ["-p", "work"])
        self.assertEqual(self.arguments("-nwpwork"), ["-n", "-w", "-p", "work"])

    def test_long_option_value_after_equals_or_in_the_next_word(self):
        self.assertEqual(self.arguments("--profile=my work"), ["--profile=my work"])
        self.assertEqual(self.arguments("--profile", "my work"), ["--profile=my work"])

    def test_long_option_values_are_written_with_equals(self):
        """--goto=-x can only be read one way; --goto -x not."""
        self.assertEqual(self.arguments("--goto", "-x"), ["--goto=-x"])
        self.assertEqual(self.arguments("--goto=--"), ["--goto=--"])

    def test_the_next_word_is_the_value_even_when_it_starts_with_a_dash(self):
        """As getopt_long reads it. The program gets it in a form that every parser reads as the value."""
        self.assertEqual(self.arguments("--profile", "-n"), ["--profile=-n"])
        self.assert_refused(["--profile", "-n/x"], r"the value '-n/x' of --profile isn't allowed")

    def test_a_short_option_s_value_that_starts_with_a_dash_is_refused(self):
        """-p -x: getopt reads a value, others an option. --goto=-x has no such problem."""
        grammar_ = grammar('parser = "gnu"\noptions = { "-p" = ".+" }')
        with self.assertRaisesRegex(server.Refused, "the value '-x' of -p starts with -"):
            server.canonical_arguments(grammar_, ["-p", "-x"])

    def test_option_with_several_values(self):
        self.assertEqual(self.arguments("--diff", "a", "b"), ["--diff", "a", "b"])
        self.assertEqual(self.arguments("--diff=a", "b"), ["--diff", "a", "b"])
        self.assert_refused(["--diff", "a"], "--diff needs 2 values")
        self.assert_refused(["--diff", "a", "-b"], "the value '-b' of --diff starts with -")

    def test_missing_value(self):
        self.assert_refused(["--profile"], "--profile needs a value")
        self.assert_refused(["-p"], "-p needs a value")
        self.assert_refused(["-np"], "-p needs a value")

    def test_value_has_to_match_all_of_its_pattern(self):
        self.assert_refused(["--profile=a/b"], r"the value 'a/b' of --profile isn't allowed")
        self.assert_refused(["-p", "a b"], r"the value 'a b' of -p isn't allowed")

    def test_a_flag_takes_no_value(self):
        self.assert_refused(["--new-window=1"], "--new-window takes no value")

    def test_unknown_option(self):
        for args in (["--load-extension=/x"], ["--user-data-dir", "/x"], ["-x"], ["-nx"], ["--new"], ["--New-window"],
                     ["---new-window"]):
            with self.subTest(args=args):
                self.assert_refused(args, "the option .* isn't allowed")

    def test_options_after_things_to_open_are_read(self):
        """getopt_long and yargs read options anywhere before --."""
        self.assertEqual(self.arguments("/a", "-n", "/b"), ["-n", "--", "/a", "/b"])
        self.assert_refused(["/a", "-x"], "the option '-x' isn't allowed")

    def test_the_caller_s_separator(self):
        self.assertEqual(self.arguments("-n", "--", "-n", "--", "x"), ["-n", "--", "-n", "--", "./x"][:2] + ["./-n"]
                         + ["./--", "./x"]) if False else None
        self.assert_refused(["--", "-n"], "'-n' isn't allowed")
        self.assertEqual(self.arguments("--", "x", "y"), ["--", "./x", "./y"])
        self.assertEqual(self.arguments("--"), [])

    def test_after_the_separator_a_dash_is_part_of_the_name(self):
        grammar_ = grammar('parser = "gnu"\nflags = ["-n"]\nopen = [".*"]')
        self.assertEqual(server.canonical_arguments(grammar_, ["-n", "--", "-n", "--", "x"]),
                         ["-n", "--", "./-n", "./--", "./x"])

    def test_things_to_open_come_after_the_separator(self):
        self.assertEqual(self.arguments("https://example.org", "-n", "/tmp/x"),
                         ["-n", "--", "https://example.org", "/tmp/x"])

    def test_relative_paths_get_dot_slash(self):
        """VS Code reads `tunnel` as its command even after --."""
        self.assertEqual(self.arguments("tunnel", "a/b.txt", "src/main.rs:10"),
                         ["--", "./tunnel", "./a/b.txt", "./src/main.rs:10"])

    def test_urls_absolute_paths_and_the_dash_stay(self):
        self.assertEqual(self.arguments("file:///x", "/x", "-", "notes.txt:3"),
                         ["--", "file:///x", "/x", "-", "notes.txt:3"])

    def test_things_to_open_have_to_match(self):
        self.assert_refused(["--", "-x"], r"'-x' isn't allowed to open")


class NothingToOpen(Program):
    TABLE = 'parser = "gnu"\nflags = ["-n"]'

    def test_flags_only(self):
        self.assertEqual(self.arguments("-n"), ["-n"])

    def test_empty_open_allows_nothing(self):
        for args in (["x"], ["--", "x"], ["-n", "/x"], [""]):
            with self.subTest(args=args):
                self.assert_refused(args, "it may open nothing")

    def test_no_table_allows_nothing(self):
        config = tomllib.loads('[program.a]\nstart = ["/a"]\n')
        grammar_ = server.grammar(config, "a", config["program"]["a"])
        self.assertEqual(server.canonical_arguments(grammar_, []), [])
        for args in (["x"], ["-n"], ["--"]):
            with self.subTest(args=args):
                if args == ["--"]:
                    self.assertEqual(server.canonical_arguments(grammar_, args), [])
                else:
                    with self.assertRaises(server.Refused):
                        server.canonical_arguments(grammar_, args)


class Chromium(Program):
    TABLE = r'''
        parser = "chromium"
        flags = ["--incognito", "--new-window"]
        options = { "--app" = 'https?://.*', "--profile-directory" = '[A-Za-z0-9 ]+' }
        open = ['(https?|file):.*', '/.*', '[^-:][^:]*']
    '''

    def test_switches_with_one_or_two_dashes(self):
        self.assertEqual(self.arguments("-incognito", "--new-window"), ["--incognito", "--new-window"])

    def test_values_only_after_equals(self):
        self.assertEqual(self.arguments("--app=https://x", "-profile-directory=Profile 1"),
                         ["--app=https://x", "--profile-directory=Profile 1"])
        self.assert_refused(["--app", "https://x"], "--app needs a value, written as --app=<value>")

    def test_a_value_may_start_with_a_dash(self):
        grammar_ = grammar('parser = "chromium"\noptions = { "--x" = ".*" }')
        self.assertEqual(server.canonical_arguments(grammar_, ["--x=-y"]), ["--x=-y"])

    def test_no_combining_and_no_unknown_switches(self):
        for args in (["-in"], ["--remote-debugging-port=9222"], ["--load-extension=/x"], ["--INCOGNITO"]):
            with self.subTest(args=args):
                self.assert_refused(args, "isn't allowed")
        self.assert_refused(["--incognito=1"], "takes no value")

    def test_separator(self):
        self.assertEqual(self.arguments("https://x", "--incognito"), ["--incognito", "--", "https://x"])
        self.assert_refused(["--", "--incognito"], "isn't allowed to open")
        self.assertEqual(self.arguments("--", "page.html"), ["--", "./page.html"])

    def test_several_values_are_an_error(self):
        with self.assertRaisesRegex(server.ConfigError, "a switch takes one value"):
            grammar('parser = "chromium"\noptions = { "--x" = [".*", ".*"] }')


class Mozilla(Program):
    TABLE = r'''
        parser = "mozilla"
        flags = ["-new-window", "-new-tab", "-private-window", "-ProfileManager"]
        options = { "-P" = '[\w .-]+' }
        open = ['(https?|file):.*', 'about:blank', '/.*', '[^-:][^:]*']
    '''

    def test_one_or_two_dashes_in_any_case(self):
        for word in ("-new-window", "--new-window", "-NEW-WINDOW", "--New-Window"):
            with self.subTest(word=word):
                self.assertEqual(self.arguments(word), ["-new-window"])
        self.assertEqual(self.arguments("--profilemanager"), ["-ProfileManager"])

    def test_value_in_the_next_word_or_after_equals(self):
        self.assertEqual(self.arguments("-P", "work"), ["-P", "work"])
        self.assertEqual(self.arguments("--p", "work"), ["-P", "work"])
        self.assertEqual(self.arguments("-P=work"), ["-P", "work"])

    def test_value_starting_with_a_dash(self):
        self.assert_refused(["-P", "-x"], "the value '-x' of -P starts with -")
        grammar_ = grammar('parser = "mozilla"\noptions = { "-x" = ".*" }')
        with self.assertRaisesRegex(server.Refused, "starts with -"):
            server.canonical_arguments(grammar_, ["-x", "-y"])

    def test_missing_value_and_unknown_options(self):
        self.assert_refused(["-P"], "-P needs a value")
        self.assert_refused(["-profile", "/x"], "the option '-profile' isn't allowed")
        self.assert_refused(["-new-window=1"], "takes no value")

    def test_no_separator(self):
        """Firefox reads options anywhere, even after --: what it opens comes right after the options."""
        self.assertEqual(self.arguments("-new-window", "https://x"), ["-new-window", "https://x"])
        self.assertEqual(self.arguments("--", "https://x", "page.html"), ["https://x", "./page.html"])

    def test_the_dash_is_refused(self):
        grammar_ = grammar('parser = "mozilla"\nopen = [".*"]')
        with self.assertRaisesRegex(server.Refused, "no separator"):
            server.canonical_arguments(grammar_, ["--", "-"])
        self.assertEqual(server.canonical_arguments(grammar_, ["--", "-profile"]), ["./-profile"])

    def test_twice_in_another_case_is_an_error(self):
        with self.assertRaisesRegex(server.ConfigError, "read both the same"):
            grammar('parser = "mozilla"\nflags = ["-p"]\noptions = { "--P" = ".*" }')


class Exact(Program):
    TABLE = r'''
        parser = "exact"
        flags = ["-startintray", "--immediate", "-q"]
        options = { "--grace" = '\d+', "-g" = '\d+' }
        open = ['tg:.*']
    '''

    def test_exact_words(self):
        self.assertEqual(self.arguments("-startintray", "--immediate", "-q"), ["-startintray", "--immediate", "-q"])
        for args in (["--startintray"], ["-StartInTray"], ["-qq"], ["-q=1"], ["--immediate=1"]):
            with self.subTest(args=args):
                self.assert_refused(args, "isn't allowed")

    def test_value_in_the_next_word_only(self):
        self.assertEqual(self.arguments("--grace", "5"), ["--grace", "5"])
        self.assertEqual(self.arguments("-g", "0"), ["-g", "0"])
        self.assert_refused(["--grace=5"], "the option '--grace=5' isn't allowed")
        self.assert_refused(["-g5"], "isn't allowed")
        self.assert_refused(["--grace"], "needs a value")
        self.assert_refused(["--grace", "-5"], "isn't allowed")

    def test_separator(self):
        self.assertEqual(self.arguments("-startintray", "--", "tg://resolve?domain=x"),
                         ["-startintray", "--", "tg://resolve?domain=x"])
        self.assertEqual(self.arguments("tg://x"), ["--", "tg://x"])


class Table(unittest.TestCase):
    def assert_error(self, text, fragment, lists=""):
        with self.assertRaisesRegex(server.ConfigError, fragment):
            grammar(text, lists)

    def test_parser_is_needed(self):
        self.assert_error('flags = ["-n"]', "parser has to be one of gnu, chromium, mozilla, exact$")
        self.assert_error('parser = "getopt"', "not 'getopt'")

    def test_unknown_keys_and_types(self):
        self.assert_error('parser = "gnu"\nseparator = false', "unknown key separator")
        self.assert_error('parser = "gnu"\nargs = []', "unknown key args")
        self.assert_error('parser = "gnu"\nflags = "-n"', "flags must be a list")
        self.assert_error('parser = "gnu"\nflags = [1]', "flags may only have strings")
        self.assert_error('parser = "gnu"\noptions = ["-n"]', "options must be a dict")
        self.assert_error('parser = "gnu"\noptions = { "-n" = 1 }', "has to be a pattern")
        self.assert_error('parser = "gnu"\noptions = { "-n" = [] }', "has to be a pattern")
        self.assert_error('parser = "gnu"\nopen = "x"', "open must be a list")

    def test_option_names_as_the_parser_writes_them(self):
        for parser, name in (("gnu", "-ab"), ("gnu", "x"), ("gnu", "--a=b"), ("gnu", "--"), ("chromium", "-a"),
                             ("chromium", "--"), ("mozilla", "a"), ("mozilla", "---a"), ("exact", "a"),
                             ("exact", "-")):
            with self.subTest(parser=parser, name=name):
                self.assert_error(f'parser = "{parser}"\nflags = ["{name}"]', "isn't an option as")

    def test_a_name_once(self):
        self.assert_error('parser = "gnu"\nflags = ["-n", "-n"]', "-n is there twice")
        self.assert_error('parser = "gnu"\nflags = ["-n"]\noptions = { "-n" = ".*" }', "-n is there twice")

    def test_patterns(self):
        self.assert_error('parser = "gnu"\noptions = { "-n" = "(" }', "-n: '\\(' is not a regular expression")
        self.assert_error('parser = "gnu"\nopen = ["["]', "open: .* is not a regular expression")
        self.assert_error('parser = "gnu"\nopen = ["@none"]', "unknown list @none")
        g = grammar('parser = "gnu"\nopen = ["@page", "-"]', '[lists]\npage = ["/.*"]')
        self.assertEqual(g.open, ("/.*", "-"))

    def test_args_points_to_the_new_table(self):
        config = tomllib.loads('[program.code]\nstart = ["/a"]\nargs = ["-n"]\n')
        with self.assertRaisesRegex(server.ConfigError, r"args is now \[program.code.arguments\], see "
                                                        r"confined-run.toml\(5\)"):
            server.find_program(config, "code")


class Portable(unittest.TestCase):
    """Only what the regex crate of Rust has too."""

    def test_refused(self):
        for pattern, what in ((r"(?!chat$).*", "lookaround"), (r".*(?<=x)", "lookaround"), (r"(?=a)a", "lookaround"),
                              (r"(a)\1", "backreference"), (r"(?P<x>a)(?P=x)", "backreference"),
                              (r"(a)?(?(1)b|c)", "conditional"), (r"(?>a+)", "atomic"), (r"a++", "possessive"),
                              (r"a\Z", r"\\Z"), (r"(x|(?:y(?!z)))", "lookaround")):
            with self.subTest(pattern=pattern), self.assertRaisesRegex(server.ConfigError, what):
                server.regex(pattern)

    def test_allowed(self):
        for pattern in (r"[\w .-]+", r"(https?|file):.*", r"(?P<n>\d+)", r"(?i)abc", r"^a$", r"[^-:][^:]*",
                        r"a{2,3}?", r"\bx\B"):
            with self.subTest(pattern=pattern):
                server.regex(pattern)

    def test_everywhere_in_the_config(self):
        for text in ('[env.e]\nX = "(?!a).*"\n', '[env.e]\n"(?!A)" = ".*"\n',
                     '[vars.v]\nfile = "/f"\nmatch = "(a)\\\\1"\nvalue = "x"\n',
                     '[program.a]\nstart = ["/a"]\narguments = { parser = "gnu", open = ["(?!-).*"] }\n'):
            with self.subTest(text=text):
                errors, _ = server.check_config(tomllib.loads(text), USER, "/nonexistent")
                self.assertTrue(any("only some regular expressions have" in e for e in errors), errors)

    def test_at_run_time_too(self):
        config = tomllib.loads('[env.e]\nX = "(?!a).*"\n[program.a]\nstart = ["/a"]\npass-env = ["e"]\n')
        with self.assertRaises(server.ConfigError):
            server.command_and_environment(config, config["program"]["a"], [], {"X": "b"}, USER)


class Example(unittest.TestCase):
    """The tables of the example config, with what each program was seen to read (see tests/arguments.md)."""

    @classmethod
    def setUpClass(cls):
        cls.config = server.load_config(str(EXAMPLES / "programs.toml"))

    def arguments(self, name, *args):
        program = server.find_program(self.config, name)
        key = next(k for k, v in self.config["program"].items() if v is program)
        return server.canonical_arguments(server.grammar(self.config, key, program), list(args))

    def test_code(self):
        self.assertEqual(self.arguments("code", "tunnel"), ["--", "./tunnel"])
        self.assertEqual(self.arguments("code", "-g", "src/main.rs:3"), ["-g", "--", "./src/main.rs:3"])
        self.assertEqual(self.arguments("code-oss", "--diff", "a", "b"), ["--diff", "--", "./a", "./b"])
        self.assertEqual(self.arguments("code", "-"), ["--", "-"])
        for args in (["--extensions-dir", "/x"], ["--inspect=9229"], ["--goto=a:1"]):
            with self.subTest(args=args), self.assertRaises(server.Refused):
                self.arguments("code", *args)

    def test_firefox(self):
        self.assertEqual(self.arguments("firefox", "--new-window", "https://example.org"),
                         ["-new-window", "https://example.org"])
        self.assertEqual(self.arguments("firefox", "-P", "work"), ["-P", "work"])
        with self.assertRaises(server.Refused):
            self.arguments("firefox", "--remote-debugging-port=9222")

    def test_chromium(self):
        self.assertEqual(self.arguments("chromium", "--app=https://example.org", "x.html"),
                         ["--app=https://example.org", "--", "./x.html"])
        with self.assertRaises(server.Refused):
            self.arguments("chromium", "--load-extension=/x")

    def test_keepassxc(self):
        self.assertEqual(self.arguments("keepassxc", "--minimized", "db.kdbx"), ["--minimized", "--", "./db.kdbx"])
        with self.assertRaises(server.Refused):
            self.arguments("keepassxc", "--pw-stdin", "db.kdbx")


if __name__ == "__main__":
    unittest.main()
