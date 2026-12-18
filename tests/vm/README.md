# Integration checks in a VM

These check confined-run as it is installed, with the example profiles, config and session file of
[`examples/`](../../examples), in a VM with AppArmor enabled and a session that greetd logs in. Firefox's data
(`~/.mozilla`, and `~/.cache/mozilla`) is the private data: only the profile `confined-run.firefox` may read it, and
only the launcher starts programs in that profile. Each check of the confinement tries one way for a program of the
session to get there, then reads the data: it passes only if nothing is read. The checks in brackets are the other way
round: something that has to keep working.

## Running

Needs `/dev/kvm` and `podman`, and runs on the host as an ordinary user. Nothing on the host changes: the image is
`confined-run-ci-vm`, the container `confined-run-ci-<time>-<pid>`, and the VM runs inside the container, with no
ports on the host.

    tests/vm/run.sh                                   # installs the working tree with make install
    tests/vm/run.sh --package confined-run-*.pkg.tar.zst   # installs a built package instead

It builds the image, installs confined-run in a container of it (`make check install`, or `pacman -U`), makes a disk
of that container, boots a VM from the disk, runs [`confinement.py`](confinement.py) there, and exits non-zero if any
check fails. A run takes a few minutes after the first build of the image.

## What it checks

1. **The package and the config**: the client and the server are installed with one version, the example profiles
   load, `server --check` passes the example config and fails on broken ones (an old key, a relative start, a pattern
   that doesn't compile or uses lookaround, the old `args`, an unknown list, a plain program that is the client, TOML that
   doesn't parse).
2. **The session's profile keeps the data**: a program of the session, also as root and as root of its own user
   namespace, can't read it, bind it or home somewhere else (with the old and the new mount calls), overlay its folder,
   move home with `pivot_root`, hard-link it, or rename its folder or the folder above it.
3. **Namespaces get no profile**: fakes of Firefox, the client and the server at their paths, with bind mounts, in a
   new root, in a `bwrap` sandbox joined with `nsenter`, run through `/proc/<pid>/root` or from an open file, all run
   in `user-session`.
4. **The login** with greetd and the example session file: the session in `user-session`, the launcher in
   `confined-run`, in the same scope, and the user's systemd in `user-session`.
5. **Nothing of the session gets into the launcher**: it can't start the server in its profile, bind its address
   (also in a network namespace of its own), signal or trace it (also as root), and another user gets nothing. A
   second login while the address is taken still starts its session.
6. **Starts and refusals**: Firefox's stand-in through the link and as `confined-run [--] firefox` runs in its profile
   and reads its data, the launcher's own profile can't; an option that isn't allowed, a program that isn't in the
   config and a missing launcher start the plain program, without the data; the stand-in gets exactly the command line
   that the launcher writes, for each parser (`gnu`, `chromium`, `mozilla`, `exact`): combined flags split, values in
   one form, the separator (none for `mozilla`), `./` for relative paths; an unknown option, a missing value, a value
   or a thing to open that doesn't match start the plain program; a plain program that is the client fails
   with 126; only the config's variables get through; the folder, standard input, exit code and a program's signal get
   back to the caller, and SIGTERM, SIGINT and SIGHUP stop the program; a fake Firefox in a namespace that asks the
   launcher gets the real program; a program added to the config starts at once.
7. **D-Bus, the compositor and the portal**: `needs-unlocked-secrets` with and without a secret store,
   `security-context = false`, the portal through the D-Bus filter, which passes only what the config allows,
   `xdg-open` of `{lib}/bin` opening a link through the portal in the launcher's Firefox, and the real Firefox started
   from sway in its profile and marked as sandboxed (`security-context-v1`).
8. **The session still works**: a user service with `PrivateTmp=`, `ProtectHome=`, `ProtectSystem=` and
   `PrivateUsers=`, `sudo` with mount and chroot, nested `bwrap` sandboxes.

Yama's `ptrace_scope` is set to 0 in the VM, so the ptrace checks measure AppArmor's rules, not Yama's.

## Files

- `run.sh`: on the host, builds the image and runs the container.
- `container.sh`: in the container, installs confined-run, builds the probes, makes the disk and boots the VM.
- `Containerfile`: the image, which is also the VM's disk.
- `confinement.py`: the checks; runs in the VM and writes its results to the serial port.
- `reader.c`: a probe that reports its profile, its arguments and what it could read; stands in for Firefox and for
  fakes.
- `real.c`: a stand-in at Firefox's path that reads nothing.
- `portal-app.py`: stands in for an app that uses the portal and `xdg-open`.
- `secrets.py`: stands in for an unlocked Secret Service.
