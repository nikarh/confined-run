confined-run(1) "confined-run @VERSION@"

# NAME

confined-run - start programs in their own AppArmor profile, through a launcher outside of the desktop session

# SYNOPSIS

_program_ [_argument_...]

*confined-run* [*--*] _program_ [_argument_...]

*confined-run* *--help*|*--version*

*/usr/lib/confined-run/server* *--session* _command_ [_argument_...]

*/usr/lib/confined-run/server* *--check* [_file_]

*/usr/lib/confined-run/server* *--help*|*--version*

# DESCRIPTION

*confined-run* keeps the private data of some programs (browsers, a password manager, messengers, editors, the lock
screen) to those programs: each runs in an AppArmor profile of its own that may read its data, and the rest of the
desktop session runs in a profile that may not.

An AppArmor profile attaches to a program by the path it runs from. Any unprivileged program can make a mount namespace
(*unshare*(1), *bwrap*(1), a container, or running a file through _/proc/<pid>/root_) in which a path leads to a file of
its own. A rule in the session's profile that leads into a program's profile by path would therefore hand that profile
to whatever file the session puts at the path. So the session's profile has no such rule.

Instead, a launcher, the *server*, runs in the AppArmor profile *confined-run*, the only profile with rules that lead
into the programs' profiles. The display manager starts it at login, before anything of the session runs, and it never
enters a namespace that the session made, so its paths are the real ones. A link named after a program points to the
client, *confined-run*, which asks the server over a socket. The server checks the request against
_/etc/confined-run/programs.toml_ (see *confined-run.toml*(5)) and starts the program.

# THE CLIENT

Called through a link, the link's name is the program, and all arguments are the program's: with
_/usr/local/bin/firefox_ -> _/usr/bin/confined-run_, *firefox --help* shows Firefox's help. Called as *confined-run*,
the first argument is the program's name, and the options below are the client's own.

The client runs in the profile of whoever started it and has no say in what the program gets. It connects to the
abstract socket _@confined-run/<uid>_, with the user ID outside of any user namespace it runs in (read from
_/proc/self/uid_map_), and talks only to a peer whose AppArmor label (*SO_PEERSEC*) is *confined-run*. It sends the
name, the arguments, its environment, its current folder and its standard input, output and error. The program gets
the standard input, output and error, the folder (or home, when that folder can't be entered there), and of the
environment what the config allows. Its arguments the server writes itself, from what the caller's mean, as the
config's *[program.*_name_*.arguments]* allows: see *ARGUMENTS* in *confined-run.toml*(5).

The client then waits for the program and ends as it ends: with its exit code, or killed by the same signal. *SIGTERM*,
*SIGINT*, *SIGHUP* and *SIGQUIT* sent to the client are passed on to the program, so a service manager or a terminal can
stop it through the client.

When the server refuses the request (the program isn't in the config, an argument isn't allowed, a variable of its
command can't be found), or there is no launcher, the client says why on standard error and executes the plain
program instead, in its own profile: the *plain* key of the program's table, by default _/usr/bin/<name>_. The plain
program works as usual, without access to the private data. The client never executes itself: when the plain program is
the client, through a link or under another name, it fails with exit status 126. A plain program that is a script which
starts the link again is not detected; *plain* has to name the real program.

When the server accepts the request but can't start the program (an error in the config, the secret store stays locked,
the D-Bus filter or the compositor fails), the client prints the error and fails, without starting the plain program.

# THE SERVER

*server --session* _command_ [_argument_...] starts _command_ as the session, through *bash -c '. /etc/profile; exec "$@"'*,
so that it gets the environment of a login, and serves requests until the session ends. The session keeps the process
that the display manager started; the server runs in a child process and ends with it.

The server has to run in the AppArmor profile *confined-run*. When it doesn't, or the address is already taken (by the
launcher of an earlier session that is still running), or anything else goes wrong before it listens, it logs why and
starts the session without the launcher: a login never fails because of it. The client then starts the plain programs.

The server accepts requests from the same user only. For each request it reads the config again, so a change applies to
the next start. A start runs in a process of its own (in a new session, see *setsid*(2)) that becomes the program, with
the command and the environment of the config. For a program with *session-bus* in the config it also:

- waits, with *needs-unlocked-secrets*, until the default collection of the Secret Service (*org.freedesktop.secrets*)
  is unlocked, unless that program is running already. The service, whatever implements it, asks for its password. When
  it stays locked, the program doesn't start, and a notification says so.
- makes the folder _/run/user/<uid>/confined-run/<name>-<pid>/_ and starts *xdg-dbus-proxy*(1) with the sockets _bus_
  and _system-bus_ in it, which pass only what the config allows. The program gets them as its session and system
  bus.
- asks the Wayland compositor for a socket _wayland_ in that folder, whose clients the compositor treats as sandboxed
  (the *security-context-v1* protocol, with sandbox engine *confined-run*, the program's name as app_id and the process
  ID as instance_id), unless *security-context* is false. The program gets it as *WAYLAND_DISPLAY*.

The filter and the compositor's socket stop when the program ends. The server's messages go to its standard error.

*server --check* [_file_] checks a config, by default _/etc/confined-run/programs.toml_, without starting anything:
that it is TOML, every key of every program and its type, that the lists, the environment groups and the variables
used exist, every *arguments* table, that each *start* begins with an absolute path, that every regular expression
compiles and uses nothing that Rust's *regex* crate lacks (such as lookaround), and that no plain program is the client
itself. It reads the files of *[vars]*; one that can't be read or matched there is a warning,
since the package it comes from may not be installed yet. Warnings go to standard error and don't fail the check. Run
it after each change: the server reads the config at each start, so an error shows only when a program is started.

# OPTIONS

*--help*
	Print the usage and exit. Only as *confined-run --help*: through a link, it is the program's argument.

*--version*
	Print the version and exit. Only as *confined-run --version*.

*--*
	Ends the client's options: the next argument is the program's name, even if it starts with *-*.

*--session* _command_ [_argument_...]
	The server: start _command_ as the session and serve until it ends.

*--check* [_file_]
	The server: check a config and exit, see *THE SERVER*.

# SETTING IT UP

Examples of every file below are in _/usr/share/doc/confined-run/examples/_. confined-run loads no AppArmor profile and
changes no configuration itself.

. Profiles for the programs, without an attachment path, so that they are only reached through *confined-run*. They
  should not have the name of a profile of the distribution with an attachment path.
. The profile *confined-run*: a *px* rule for the first word of each program's *start*, to its profile; *Px* for
  _/usr/bin/bash_ to the session's profile, and for _/usr/bin/xdg-dbus-proxy_.
. A profile for the session that allows what the session needs, except: the programs' data (also through mounts and
  hard links, and the folders above it being renamed or mounted elsewhere), tracing the launcher and the programs,
  sending signals to the launcher, and binding the address _@confined-run/\*\*_. It must not have a rule that leads into
  the programs' profiles.
. The display manager in a profile (through its systemd unit, *AppArmorProfile=*) that starts
  _/usr/lib/confined-run/server_ with *Px* in the profile *confined-run*, and everything else in the session's profile.
  The user's systemd (*user@.service*) in the session's profile.
. The session's desktop file runs *server --session* followed by the compositor.
. _/etc/confined-run/programs.toml_, and for each program a link _/usr/local/bin/<name>_ -> _/usr/bin/confined-run_,
  earlier in *PATH* than the real program. Desktop entries and D-Bus service files that start a program by its full path
  go past the launcher: point them at the link.

Programs that open links or files for other programs should do it through the desktop portal, which runs outside of
their profile: put _/usr/lib/confined-run/bin_ first in their *PATH*, where an *xdg-open* asks the portal, and let their
D-Bus filter talk to *org.freedesktop.portal.OpenURI*.

# EXIT STATUS

The client ends with the program's exit status, or kills itself with the signal that ended the program. When it
executes the plain program, that program's status is the client's. Otherwise:

*1*
	The launcher couldn't start the program (an error in the config, the secret store stays locked, the D-Bus filter or
	the compositor failed), or it went away.

*2*
	A usage error of *confined-run*.

*126*
	The plain program is the client itself, isn't an absolute path, or can't be executed.

*127*
	The plain program doesn't exist, or the first word of the program's *start* couldn't be executed.

*server --help* and *--version* exit with 0, and with a usage error with 2. *server --check* exits with 0 for a valid
config (warnings or not), and with 1 for an invalid one or one that can't be read. *server --session* becomes the session, so
its status is the session's.

# FILES

_/usr/bin/confined-run_
	The client.

_/usr/lib/confined-run/server_
	The server.

_/usr/lib/confined-run/bin/xdg-open_
	*xdg-open* for the programs: opens a link, file or folder through the desktop portal.

_/etc/confined-run/programs.toml_
	The programs and what they get, see *confined-run.toml*(5). Not installed by the package.

_@confined-run/<uid>_
	The server's abstract *SOCK_SEQPACKET* socket.

_/run/user/<uid>/confined-run/<name>-<pid>/_
	The sockets of one start: _bus_, _system-bus_ and _wayland_.

_/usr/share/doc/confined-run/examples/_
	A config, AppArmor profiles, systemd drop-ins and a session file.

# EXAMPLES

Start Firefox with its profile, through its link:

	firefox https://example.org

The same without a link:

	confined-run firefox https://example.org

Make *keepassxc* start through the launcher, once it has a table in the config:

	ln -s /usr/bin/confined-run /usr/local/bin/keepassxc

A greetd session that starts sway with the launcher (_/usr/share/wayland-sessions/_):

	Exec=/usr/lib/confined-run/server --session /usr/bin/sway

Check the config after a change:

	/usr/lib/confined-run/server --check

What the profiles refused:

	journalctl -k -g 'apparmor="DENIED"'

# SEE ALSO

*confined-run.toml*(5), *apparmor*(7), *apparmor.d*(5), *xdg-dbus-proxy*(1), *greetd*(1)
