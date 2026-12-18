confined-run.toml(5) "confined-run @VERSION@"

# NAME

confined-run.toml - the programs that confined-run starts, and what each may get

# SYNOPSIS

_/etc/confined-run/programs.toml_

# DESCRIPTION

The server of *confined-run*(1) starts the programs of this file, each in its own AppArmor profile, on request of the
client. Whoever asks can pass arguments and environment variables only as far as this file allows: a program is only as
confined as what its caller can tell it to do. Allow no option that loads other code or makes the program read its data
from elsewhere (an extension, a debugging port, another profile folder), and no variable that does (*LD_PRELOAD*,
*NODE_OPTIONS*, another *HOME*).

The file is TOML. It belongs to the administrator: the package doesn't install it, it has an example in
_/usr/share/doc/confined-run/examples/programs.toml_. The server reads it again for each start, so a change applies to
the next one. It should be writable by root only. *server --check* (see *confined-run*(1)) finds the errors in it
without starting anything.

# PROGRAMS

Each program has a table *[program.*_name_*]*. _name_ is the name the client is called by: the name of its link, or the
first argument of *confined-run*. Unknown keys and values of the wrong type are errors: the program doesn't start.

*start* (array of strings, required)
	The command. The request's arguments follow it. Its first word needs a *px* rule in the AppArmor profile
	*confined-run*, which leads to the program's profile; nothing else can be started. Variables are expanded.

*args* (array of strings)
	Regular expressions. Each argument of the request has to match one of them, all of the argument. Without *args*, or
	with an empty array, no argument is allowed. _@name_ stands for the list _name_.

*pass-env* (array of strings)
	Groups of *[env]* whose variables pass from the caller. Replaces *pass-env* of *[defaults]*.

*set-env* (table of strings)
	Variables the program gets in any case. Added to *set-env* of *[defaults]*, and over what passed from the caller.
	Variables are expanded.

*session-bus* (array of strings)
	Gives the program a D-Bus of its own: *xdg-dbus-proxy*(1) between it and the real session bus, with these rules
	(*--talk=*, *--own=*, *--call=*, *--broadcast=*, ...), and a filtered system bus with *system-bus*. The program's
	*DBUS_SESSION_BUS_ADDRESS* and *DBUS_SYSTEM_BUS_ADDRESS* lead to the filter. It also gets its own Wayland socket, see
	*security-context*. An empty array: a filter that passes nothing. Without the key the program gets no filter, no
	Wayland socket of its own and no *needs-unlocked-secrets*: it uses the session's buses and display, as far as its
	profile allows. _@name_ stands for the list _name_; variables are expanded.

*system-bus* (array of strings)
	The rules of the system bus's filter, with *session-bus*. Without it, the filter passes nothing. _@name_ stands for
	the list _name_; variables are expanded.

*security-context* (boolean, default true)
	With *session-bus*: asks the Wayland compositor for a socket of the program's own, whose clients it treats as
	sandboxed (the *security-context-v1* protocol; sandbox engine *confined-run*, app_id the program's name, instance_id
	its process ID). The caller's *WAYLAND_DISPLAY* has to pass. False: the program gets the caller's *WAYLAND_DISPLAY*,
	for compositors without the protocol.

*needs-unlocked-secrets* (boolean, default false)
	With *session-bus*: the program only starts once the default collection of the Secret Service
	(*org.freedesktop.secrets*) is unlocked, unless it is already running. D-Bus starts the service if needed, and it
	asks for the password. When it stays locked, a notification says so and the program doesn't start. For programs
	that keep the key of their data there and discard data they can't decrypt.

*aliases* (array of strings)
	Other names, of other links, for the same program.

*plain* (string)
	The absolute path of what the client starts when the launcher doesn't start the program (see *PLAIN PROGRAM*).
	Default: _/usr/bin/<name>_, with the name the client was called by.

The first table whose name or aliases have the requested name is the program. A name in no table is refused.

# VARIABLES

In *start*, *set-env*, *session-bus* and *system-bus*, and in *set-env* of *[defaults]*, *{*_name_*}* is replaced by a
variable. Names are lowercase letters and *\_*; anything else in braces stays as it is. Arguments, *plain* and the
patterns of *args* and *[env]* are not expanded.

*{home}*
	The user's home folder.

*{user}*
	The user's name.

*{uid}*
	The user's ID.

*{runtime}*
	_/run/user/<uid>_.

*{lib}*
	_/usr/lib/confined-run_. _{lib}/bin_ has *xdg-open*, which opens links and files through the desktop portal.

*[vars.*_name_*]*
	A variable read from a file, for a path that changes with a package's version. Keys: *file*, the file to read;
	*match*, a regular expression searched in it, where *^* and *$* match at each line; *value*, in which *{0}* is all
	of the match and *{1}*, *{2}*, ... its groups (an unmatched group is empty). The file is only read when a start uses
	the variable, and once per start.

A variable that is neither built in nor in *[vars]*, and a *match* that isn't in its file, refuse the start. A file that
can't be read is an error.

# LISTS

*[lists]* has arrays of strings. In *args*, *session-bus* and *system-bus*, an entry _@name_ stands for all entries of
_name_, in place. Lists don't contain other lists: an _@_ inside a list is taken as it is. An unknown list is an error.

# ENVIRONMENT GROUPS

*[env.*_group_*]* has the variables that may pass from the caller: each key is a regular expression for the names, each
value one for the values it may have. A variable of the caller passes if its name matches a key and its value that
key's value, both all of it. Names and values that don't match are left out, without a refusal. An unknown group is an
error.

The program's environment is made in this order, a later one replacing an earlier one of the same name: *set-env* of
*[defaults]*, the variables that pass from the caller, *set-env* of the program. Nothing else of the caller's
environment passes.

# DEFAULTS

*[defaults]*

*pass-env* (array of strings)
	The groups for programs without *pass-env*.

*set-env* (table of strings)
	Variables every program gets, before those that pass from the caller. Variables are expanded.

# REGULAR EXPRESSIONS

Python's syntax (*re*). A pattern has to match all of the argument, name or value (as with *^...$*, without
exceptions for a final newline), and *.* matches newlines too: *'.\*'* allows any value, also one over several lines.
Only *match* in *[vars]* searches instead.

# PLAIN PROGRAM

When the launcher refuses a start (the name isn't here, an argument isn't allowed, a variable can't be found), or isn't
there, the client executes the plain program itself: *plain*, or _/usr/bin/<name>_. It gets all arguments and the
caller's whole environment, and runs in the caller's profile, so without access to the private data. It has to be the
real program: the client fails instead of executing a link to itself, but can't detect a script that starts the link
again.

When the launcher accepts a start and something then goes wrong (an error in this file, the secret store stays locked),
the plain program doesn't start: the client fails.

# EXAMPLE

```
[lists]
page = ['(https?|file):.*', '/.*']

[env.desktop]
WAYLAND_DISPLAY = 'wayland-\\d+'
'LC_[A-Z]+' = '.*'

[defaults]
pass-env = ["desktop"]

[defaults.set-env]
HOME = "{home}"
PATH = "/usr/local/bin:/usr/bin"
XDG_RUNTIME_DIR = "{runtime}"

[program.firefox]
start = ["/usr/lib/firefox/firefox"]
args = ["@page", "--new-window", "--private-window"]
session-bus = ["--talk=org.freedesktop.Notifications"]

[program.firefox.set-env]
PATH = "{lib}/bin:/usr/bin"
```

A longer one, with a password manager that is also the secret store, a browser that waits for it, and an editor:
_/usr/share/doc/confined-run/examples/programs.toml_.

# SEE ALSO

*confined-run*(1), *xdg-dbus-proxy*(1), *apparmor.d*(5)
