# confined-run

[![CI](https://github.com/nikarh/confined-run/actions/workflows/ci.yml/badge.svg)](https://github.com/nikarh/confined-run/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE-MIT)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE-APACHE)

confined-run keeps the private data of some desktop programs (a browser's profile, a password manager's database, a
messenger's login, an editor's tokens) to those programs, with AppArmor. Each of them runs in a profile of its own that
may read its data, and the rest of the session runs in a profile that may not. What makes that hold is how a program
gets into its profile: through a launcher that starts at login outside of the session, not by the path the session
runs it from.

## Why

An AppArmor profile attaches to a program by the path of its executable. A rule like

```
/usr/lib/firefox/firefox Px -> firefox,
```

in the session's profile trusts that whatever runs from `/usr/lib/firefox/firefox` is Firefox. On a desktop that trust
doesn't hold: any unprivileged program can make a mount namespace (`unshare -Urm`, `bwrap`, a rootless container) in
which that path leads to a file of its own, or run a file through `/proc/<pid>/root/...` of such a namespace. AppArmor
sees the path, applies the rule, and the file gets Firefox's profile and with it Firefox's data. Taking namespaces away
from the session breaks Flatpak, browsers' own sandboxes, rootless containers and systemd's sandboxing of user
services.

So the session's profile has no rule that leads into the programs' profiles. Only one profile has those rules:
`confined-run`, the profile of a launcher that the display manager starts before the session, and which never enters a
namespace the session made. Its paths are the real ones.

## How it works

```
 greetd (profile greetd)
   │ the session's command: /usr/lib/confined-run/server --session sway
   ├─ Px ─► server (profile confined-run) ───────────────┐ listens on @confined-run/<uid>
   │          └─ fork, exec bash ─ Px ─► sway (user-session)
   │                                       └─ ... ─► firefox ─► /usr/local/bin/firefox
   │                                                            = /usr/bin/confined-run (client, user-session)
   │                                                               │ request: name, arguments, environment,
   │                                                               │ folder, stdin/stdout/stderr
   │          ┌────────────────────────────────────────────────────┘
   │          ▼
   │        server: checks /etc/confined-run/programs.toml, forks
   │          ├─ xdg-dbus-proxy (filtered D-Bus) and a Wayland socket marked as sandboxed
   │          └─ exec /usr/lib/firefox/firefox ─ px ─► confined-run.firefox
   │                                                    exit code and signals go back to the client
   └─ everything else ─ px ─► user-session
```

1. greetd runs in its own profile, which hands `/usr/lib/confined-run/server` to the profile `confined-run` and
   everything else to `user-session`. The session's command starts the server, which forks: one process becomes the
   session, in `user-session`; the other stays in `confined-run` and listens on the abstract socket
   `@confined-run/<uid>`.
2. A program is started through a link named after it, `/usr/local/bin/firefox` → `/usr/bin/confined-run`, earlier in
   `PATH` than the real one. The client runs in the caller's profile. It connects to the server, checks that the peer
   is in the profile `confined-run` (`SO_PEERSEC`), and sends the name, the arguments, the environment, the folder and
   its standard input, output and error.
3. The server reads `/etc/confined-run/programs.toml`. The program has to be there, its arguments have to parse
   with the program's declared options (see [How arguments are checked](#how-arguments-are-checked)), and only the
   listed variables pass. It then starts the program, whose path has a `px` rule into the
   program's profile in `confined-run`. Optionally the program gets a D-Bus of its own through `xdg-dbus-proxy`, which
   passes only what the config lists, and a Wayland socket that the compositor treats as sandboxed
   (`security-context-v1`, as for Flatpak).
4. The client waits, passes `SIGTERM`, `SIGINT`, `SIGHUP` and `SIGQUIT` on, and ends with the program's exit code or
   signal. When the server refuses (an argument that isn't allowed, a program that isn't in the config) or there's no
   launcher, the client starts the plain program instead, in the caller's profile: it works, without the private data.

## The confinement model and its limits

What confined-run provides: a program of the session can't get a process into a program's profile, and can't make
the launcher start something the config doesn't allow. The data itself is kept from the session by the profiles you
write. confined-run is one part of a configuration that has to be right as a whole:

- **The profiles are yours.** The package installs no profile and loads nothing. The examples in
  [`examples/apparmor.d`](examples/apparmor.d) are a starting point. Everything private has to be named in the
  session's deny rules, also through hard links, mounts and renamed folders above it, and the session must have no
  rule that leads into an app's profile (no `Px`/`px` to them, no `change_profile`).
- **The config decides what a caller can make a program do.** Allow no argument that loads other code or reads the data
  from elsewhere (`--load-extension`, `--remote-debugging-port`, another profile folder), no variable that does
  (`LD_PRELOAD`, `NODE_OPTIONS`, another `HOME`). A program with its own command channel (a running instance that
  accepts commands over a socket or D-Bus) needs its profile and its D-Bus filter to keep that channel from the session.
- **The same user's other channels are outside of it.** The session and the programs run as the same uid. What they
  share beyond files is not covered by confined-run: the X server (X11 programs can read each other's input; keep the
  programs on Wayland and deny `@/tmp/.X11-unix/*` in their profiles, as the example does), the accessibility bus
  (`at-spi`), the real session D-Bus when a program has no `session-bus` filter, a shared SSH or GPG agent, the
  clipboard, and files the program itself writes outside its folders (downloads).
- **ptrace and signals.** The example session profile denies tracing the launcher and the programs (`ptrace trace`, so
  also `/proc/<pid>/mem`) and signalling the launcher. Reading `/proc/<pid>/cmdline` or `environ` of a program is not
  denied there.
- **The kernel and root.** AppArmor has to be enabled (`lsm=...,apparmor`). Root, or `sudo` in the session, stays in
  the session's profile only as long as the profile says so (`ix`); root can always load other profiles.
- **Start-up order.** The server has to start before anything of the session and outside of it. A session started
  some other way (a TTY login, `systemd-run`, another display manager) has no launcher, and the client starts the
  plain programs.
- **The compositor.** `security-context-v1` keeps a sandboxed client from the compositor's privileged protocols
  (screen capture, input injection, locking) only as far as the compositor implements it.

## Requirements

- Linux with AppArmor enabled. The example profiles need AppArmor 5.0 (`abi <abi/5.0>`): with an older ABI the
  kernel doesn't apply their rules for unix sockets, which keep the session from the launcher's address, and
  `priority=` needs 4.1.
- Python 3.11 or later, `xdg-dbus-proxy`, PyGObject (`python-gobject`; for `needs-unlocked-secrets` and `xdg-open`).
- greetd, or another display manager whose profile can hand `/usr/lib/confined-run/server` to the profile
  `confined-run` before the session starts.
- Optional: a Wayland compositor with `security-context-v1` (sway, Hyprland, KWin, ...). Without it, set
  `security-context = false` for the programs with `session-bus`.

## Install

**Arch Linux**: add the `confined-run` pacman repository, so that `pacman -Syu` keeps it up to date. Trust the
release signing key, which signs the packages and the repository:

```sh
curl -fL https://raw.githubusercontent.com/nikarh/confined-run/main/docs/signing-key.asc | sudo pacman-key --add -
sudo pacman-key --lsign-key EC129CD6B65C736865D6F16BE3D462A9706E1AAB
```

Add it to `/etc/pacman.conf`, then install:

```ini
[confined-run]
Server = https://github.com/nikarh/confined-run/releases/download/pacman-$arch
```

```sh
sudo pacman -Syu confined-run
```

The repository has the newest version; older ones stay in it and install with `sudo pacman -U
https://github.com/nikarh/confined-run/releases/download/pacman-x86_64/confined-run-0.1.0-1-any.pkg.tar.zst`. Without
the repository, take `confined-run.pkg.tar.zst` from a [release](https://github.com/nikarh/confined-run/releases) and
`sudo pacman -U` it.

**Builds of main**: the [`latest`](https://github.com/nikarh/confined-run/releases/tag/latest) pre-release has the
same files, built and signed from the newest commit of `main`. `confined-run --version` prints something like
`0.1.0-dev.205+abc1234`: the number of commits on `main` up to it, and the commit. Its package is versioned by that
number, older than the release `0.1.0` before that is out and newer after (`0.1.0dev205.abc1234`,
`0.1.0.dev205.abc1234`), so pacman upgrades from one to the next. It has a repository of its own:
`Server = https://github.com/nikarh/confined-run/releases/download/pacman-latest-$arch`. The repositories of releases
keep every release; those of `main` keep its last 100 builds.

**From source**: `make` needs `scdoc` for the man pages.

```sh
make
make check                 # unit tests
sudo make install          # PREFIX=/usr; DESTDIR=... for packaging
```

It installs `/usr/bin/confined-run`, `/usr/lib/confined-run/server`, `/usr/lib/confined-run/bin/xdg-open`, the man
pages `confined-run(1)` and `confined-run.toml(5)`, and the examples in `/usr/share/doc/confined-run/examples/`.

## Setting it up

Each step has an example in `/usr/share/doc/confined-run/examples/` (here: [`examples/`](examples)). Adapt them; the
order matters only in that the profiles have to be loaded before the next login.

### 1. The config

```sh
sudo install -Dm644 /usr/share/doc/confined-run/examples/programs.toml /etc/confined-run/programs.toml
sudoedit /etc/confined-run/programs.toml
/usr/lib/confined-run/server --check
```

For each program a link earlier in `PATH` than the real program, and desktop entries or D-Bus service files that
start it by its full path pointed at the link:

```sh
sudo ln -s /usr/bin/confined-run /usr/local/bin/firefox
```

### 2. The AppArmor profiles

```sh
cd /usr/share/doc/confined-run/examples/apparmor.d
sudo install -m644 tunables/confined-run /etc/apparmor.d/tunables/
sudo install -m644 confined-run greetd user-session confined-run.firefox /etc/apparmor.d/
sudo apparmor_parser -Q -K /etc/apparmor.d/{confined-run,greetd,user-session,confined-run.firefox}  # parse only
sudo apparmor_parser -r /etc/apparmor.d/{confined-run,greetd,user-session,confined-run.firefox}
```

- `tunables/confined-run`: the private folders, one variable per program, and the folders above them.
- `confined-run`: the launcher. One `px` rule for the first word of each program's `start`, to its profile.
- `confined-run.firefox`: one app's profile, without an attachment path, so it is only reached through the launcher.
  Its name doesn't clash with a distribution's `firefox` profile.
- `user-session`: everything, except the programs' data (also through hard links, mounts and renamed parents), tracing
  the launcher and the programs, signalling the launcher, and binding `@confined-run/**`.
- `greetd`: hands the server to `confined-run`, everything else to `user-session`.

The example session profile denies the new mount calls (`open_tree`/`move_mount` don't say what they mount), so
`mount(8)` needs `LIBMOUNT_FORCE_MOUNT2=always` (e.g. in `/etc/environment`), and container runtimes that use those
calls (crun) don't work; runc does.

### 3. greetd and the session

```sh
cd /usr/share/doc/confined-run/examples
sudo install -Dm644 systemd/greetd.service.d/confined-run.conf /etc/systemd/system/greetd.service.d/confined-run.conf
sudo install -Dm644 systemd/user@.service.d/confined-run.conf /etc/systemd/system/user@.service.d/confined-run.conf
sudo install -Dm644 wayland-sessions/sway-confined-run.desktop /usr/share/wayland-sessions/sway-confined-run.desktop
sudo systemctl daemon-reload
```

The drop-ins put greetd into the profile `greetd` and the user's systemd into `user-session`. The session file's
command is `/usr/lib/confined-run/server --session /usr/bin/sway`: choose it in the greeter, or name it in
`/etc/greetd/config.toml`. Log out and in again: `journalctl -b -g 'confined-run: ready'` should find the server's
message (it logs to its standard error, which greetd passes to the journal).

## The config

`/etc/confined-run/programs.toml`, read again at each start. The full reference is
[`confined-run.toml(5)`](man/confined-run.toml.5.scd).

```toml
[lists]
pages-and-files = ['(https?|file):.*', '/.*', '[^-:][^:]*']

[env.desktop]                       # variables that may pass from the caller, and their values
WAYLAND_DISPLAY = 'wayland-\d+'
'LC_[A-Z]+' = '.*'

[defaults]
pass-env = ["desktop"]
[defaults.set-env]
HOME = "{home}"
PATH = "/usr/local/bin:/usr/bin"

[program.firefox]                   # the name of the link
start = ["/usr/lib/firefox/firefox"]   # needs a px rule in the profile confined-run
session-bus = ["--talk=org.freedesktop.Notifications"]   # its own D-Bus, through xdg-dbus-proxy
[program.firefox.set-env]
PATH = "{lib}/bin:/usr/bin"         # xdg-open through the desktop portal
[program.firefox.arguments]         # what a caller may pass
parser = "mozilla"                  # how Firefox reads its command line
flags = ["-new-window", "-private-window"]
options = { "-P" = '[\w .-]+' }     # options that take a value, and what the value may be
open = ["@pages-and-files"]         # the things to open
```

| Key | |
| --- | --- |
| `start` | The command; its first word needs a `px` rule in `confined-run`. |
| `arguments` | A table: `parser`, `flags`, `options` and `open`, below. None: no arguments. |
| `pass-env`, `set-env` | Groups of `[env]` that pass from the caller; variables set in any case. |
| `session-bus`, `system-bus` | A D-Bus of its own with these `xdg-dbus-proxy` rules, and a Wayland socket marked as sandboxed. |
| `security-context` | `false`: keep the caller's Wayland socket (compositors without `security-context-v1`). |
| `needs-unlocked-secrets` | Start only once the Secret Service's default collection is unlocked. |
| `aliases`, `plain` | Other link names; what starts when the launcher doesn't (default `/usr/bin/<name>`). |

Strings can use `{home}`, `{user}`, `{uid}`, `{runtime}`, `{lib}` and variables read from files (`[vars]`); lists
can use `@name` for an entry of `[lists]`. Patterns are Python regular expressions that have to match the whole value,
with `.` matching newlines, and without what Rust's `regex` crate lacks (lookaround, backreferences): `--check` reports
those.

### How arguments are checked

The server doesn't check the caller's arguments one by one: it parses them, as the program would, then writes the
program's command line itself. The program never gets the caller's words.

```toml
[program.code.arguments]
parser  = "gnu"                                        # how the program reads its command line
flags   = ["-n", "--new-window", "-w", "--wait"]       # options on their own
options = { "--goto" = '.+', "--profile" = '[\w .-]+' } # options that take a value, and what it may be
open    = ['(https?|file|vscode):.*', '/.*', '[^-].*', '-']   # the files, folders and links to open
```

- `parser` is one of `gnu` (getopt_long: `-nw`, `-pvalue`, `--opt=value` or `--opt value`, `--`), `chromium`
  (`--switch=value`), `mozilla` (`-opt` or `--opt` in any case, values as the next word, no separator) and `exact`
  (each option one word as declared, its value the next word).
- Every option has to be declared, its value has to match its pattern, and everything else has to match one of
  `open`. Anything else refuses the start, and the client starts the plain program.
- The program gets `start`, then the flags and options, each value in one form it can't read another way
  (`--profile=work`), then `--` and the things to open. A relative path gets `./`, so that no word becomes a
  command: VS Code reads `code -- tunnel` as its command `tunnel`, but `code -- ./tunnel` opens the file.

So `code -nw --profile work tunnel` starts `code -n -w --profile=work -- ./tunnel`, and `code --extensions-dir /x`
starts the plain `code`. What each parser does exactly, and which programs it fits, is in `confined-run.toml(5)`
under ARGUMENTS; how the real programs read that form is in [`docs/arguments.md`](docs/arguments.md).

## Examples

```sh
firefox https://example.org                  # through the link: all arguments are Firefox's
confined-run firefox https://example.org     # without a link
confined-run -- firefox --new-window
/usr/lib/confined-run/server --check         # after editing the config
```

```
$ confined-run --help
Usage: <program> [<argument>...]   (through a link named after the program)
       confined-run [--] <program> [<argument>...]
       confined-run --help | --version

Asks the launcher of the session to start <program> in its own AppArmor profile, with what
/etc/confined-run/programs.toml allows it. When the launcher refuses or isn't there, the plain program starts
instead. See confined-run(1).

$ /usr/lib/confined-run/server --help
Usage: server --session <command> [<argument>...]
       server --check [<file>]
       server --help | --version

--session runs <command> as the desktop session, and serves the requests of the confined-run client until the
session ends. The server has to run in the AppArmor profile confined-run. When it doesn't, or another server already
listens for this user, the session starts without it, and the client starts the plain programs.

--check checks a config, by default /etc/confined-run/programs.toml, without starting anything: exit status 0 if it is
valid, 1 with the errors on standard error if not.

Programs and what they may get: /etc/confined-run/programs.toml. See confined-run(1) and confined-run.toml(5).
```

## Troubleshooting

- **`confined-run: no launcher (...), so the plain firefox starts, without its private files`**: the server isn't
  running for this user. Look for its messages from the login (`journalctl -b -g confined-run`):
  - `in the AppArmor profile unconfined, not confined-run: the session starts without the launcher`: the display
    manager's profile didn't hand the server to `confined-run`. Is the profile `greetd` loaded, and greetd started in
    it (`cat /proc/$(pgrep -xo greetd)/attr/current`)?
  - `[Errno 98] Address already in use`: the launcher of an earlier session still runs; it serves this session too.
- **`... the option '--foo' isn't allowed, so the plain firefox starts`** (or `the value ... of ...`, `... isn't
  allowed to open`): add it to the program's `flags`, `options` or `open`, if it can't load code or make the program
  read data from elsewhere. `... needs a value`, `... takes no value`: the option is in the wrong one of `flags` and
  `options`, or the caller wrote it in a form that the program's `parser` doesn't read.
- **`... firefox is not in /etc/confined-run/programs.toml`**: the link's name has no table, or no alias.
- **`confined-run: firefox: ...`** and exit status 1: the server accepted the start and failed. The message says why:
  an error in the config (run `server --check`), the secret store stayed locked, the D-Bus filter or the compositor.
- **`the plain firefox, /usr/bin/firefox, is confined-run itself`**: `plain` (or `/usr/bin/<name>`) leads back to the
  client. Set `plain` to the real program.
- **The program starts, but something doesn't work**: what the profile refused is in the kernel's log:
  `journalctl -k -g 'apparmor="DENIED"'`. What its D-Bus filter refused, `xdg-dbus-proxy` doesn't log; try the call
  with `busctl --user` from the session.
- **Exit status 127** with `confined-run: firefox: /usr/lib/...: Permission denied`: the profile `confined-run` has
  no `px` rule for that path.

## Verify downloads

Each release has `confined-run.tar.gz` (the source, which `make install` builds), its SBOM
`confined-run.tar.gz.spdx.json`, `confined-run.pkg.tar.zst` (the Arch Linux package, built from it), `SHA256SUMS` and
its GPG signature `SHA256SUMS.asc`, signed by "confined-run releases" (`EC129CD6B65C736865D6F16BE3D462A9706E1AAB`,
ed25519). The public key is [`docs/signing-key.asc`](docs/signing-key.asc).

```sh
base=https://github.com/nikarh/confined-run/releases/latest/download
curl -fLO "$base/confined-run.tar.gz" -fLO "$base/SHA256SUMS" -fLO "$base/SHA256SUMS.asc"
curl -fsSL https://raw.githubusercontent.com/nikarh/confined-run/main/docs/signing-key.asc | gpg --import
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum --check --ignore-missing SHA256SUMS
```

The archive and the package also have attestations signed with GitHub's Sigstore identity of the Publish workflow,
which say which commit and which run built them (and, for the archive, its SBOM):

```sh
gh attestation verify confined-run.tar.gz -R nikarh/confined-run
gh attestation verify confined-run.tar.gz -R nikarh/confined-run --predicate-type https://spdx.dev/Document/v2.3
```

## Development

`make check` runs the unit tests on the host; nothing there needs AppArmor or a session. [`tests/vm`](tests/vm)
boots a VM with the package installed, the example profiles loaded and a greetd login, and checks the confinement
end to end. [`docs/releasing.md`](docs/releasing.md) describes releases.

## License

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE))
- MIT license ([LICENSE-MIT](LICENSE-MIT))

at your option.
