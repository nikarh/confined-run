# Security

confined-run's promise is that a program of the desktop session can't get a process into the profile of a program
that the launcher starts, and can't make the launcher start a program in a way its config doesn't allow. Any way
around that is a security issue:

- a process of the session (in the session's profile, also as root or in a namespace of its own) running in the
  profile `confined-run` or in a program's profile, other than through the launcher;
- the launcher starting a program that isn't in the config, with an argument or a variable the config doesn't allow,
  or for another user;
- the client talking to something other than the launcher, or starting something other than the plain program;
- a D-Bus filter passing more than its rules, or a program getting the compositor's unsandboxed socket while
  `security-context` is on;
- the example profiles in `examples/` letting the session read the example program's data, or reach the launcher's
  address, its memory or its signals.

Gaps of your own profiles or config are not, unless the documentation led to them.

Please report them privately, through
[GitHub's vulnerability reporting](https://github.com/nikarh/confined-run/security/advisories/new), not in a public
issue.
