# How real programs read the command line the launcher writes

The launcher writes each program's command line itself (see ARGUMENTS in `confined-run.toml(5)`). That only works if the
program reads that form the way the launcher means it. `tests/programs/run.sh` checks this with the real programs,
installed in an Arch Linux container, as a user, without a window: from their logs, from what a second instance sends
to the first (strace), or from their errors. It isn't part of CI, so run it again when a program changes how it reads
its command line.

Last run on 2026-12-18 with code 1.138.0, chromium 159.0.8154.112, firefox 162.0.1, zed 1.33.0,
telegram-desktop 7.5.3, keepassxc 2.8.0 and hyprlock 0.9.8: all 34 checks passed.

| Program | Parser | What it did |
| --- | --- | --- |
| VS Code (`code`, cli.js, minimist) | `gnu` | `--`: everything after it lands in the files to open (`_`), but **`code -- tunnel` and `code -- chat` still run those commands**: VS Code looks for a command name among all words. `code -- ./tunnel` and `./chat` open the files. `-g -- ./f.txt:3` opens line 3. `--goto=./f.txt:3` loses the file (`--goto` is a flag, minimist reads `=...` as true), so `--goto` and `--diff` are flags and their files are things to open. `--diff -- ./a ./b` diffs them. `-- -` reads standard input. `--profile=p1 -- ./f.txt` works. |
| Chromium | `chromium` | `-- ./page.html` opens the page. `-- --user-data-dir=...` is a page, not a switch (without `--` it is the switch). `--app=file://.../page.html` opens that page as the app. |
| Firefox | `mozilla` | `-P cr-p1`, `--P cr-p1`, `-p cr-p1` take the profile. `-new-window ./page.html` opens it. **`--` is no separator**: `-P cr-main -- ./page.html` doesn't open the page, and `-- -profile /x` uses `/x` as the profile. So the launcher emits no `--`, and nothing to open starts with `-`. |
| Zed (`zeditor`, clap) | `gnu` | `-- ./a` opens it. `-- --user-data-dir=...` is a file. `--diff ./a ./b` diffs them, but `--diff -- ./a ./b` is an error: `--diff` takes its two files as values (`options = { "--diff" = [..., ...] }`). `-- -` reads standard input. |
| Telegram | `exact` | `-- tg://resolve?domain=x` opens the link. `-startintray` is read. After `--` nothing is an option: `-- -workdir /x` doesn't use `/x`, `-workdir /x` does. Its options are exact words: `-startintray`, not `--startintray`. |
| KeePassXC (QCommandLineParser) | `gnu` | `-- ./db.dat` and `--minimized -- ./db.dat` open the file. `-- --lock` opens a file named `--lock` instead of locking. |
| hyprlock | `exact` | `--grace 5` and `-g 5` are read. `--grace=5`, `-qv` and `--` are each "Invalid argument". It opens nothing, so it never gets `--`. |
| Slack (Electron) | `chromium` | Not checked: not in Arch's repositories. It only gets `-- slack:...` links. |
| DBeaver | (none) | No arguments. |

The `./` in front of relative paths is for VS Code: no word of a path can be one of its commands then. Every program
above opens `./name` as it opens `name`.
