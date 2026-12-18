"""Integration checks of confined-run as installed, with the example profiles, config and session file.

Firefox's data (~/.mozilla) is the private data here: only the profile confined-run.firefox may read it, and only the
launcher, in the profile confined-run, starts programs in it. Each check of the confinement tries one way for a
program of the session to get there and then reads the data: it is confined only if nothing is read. The checks in
brackets are the other way round: something that has to keep working.

Runs inside the VM, started by a systemd unit. Writes its results to the serial port.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import time
import traceback

results = []


def check(name, passed, info=""):
    results.append(bool(passed))
    line = "ok    " if passed else "FAIL  "
    print(line + name + (f"   [{str(info)[:1500]!r}]" if info != "" and not passed else ""), flush=True)


def root(command):
    return subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors="replace", check=False).stdout


HOME = "/home/me"
UID = 1000
ENV = {"HOME": HOME, "USER": "me", "PATH": "/usr/local/bin:/usr/bin", "LANG": "C.UTF-8",
       "LIBMOUNT_FORCE_MOUNT2": "always"}
SESSION = {}  # the variables of sway's session, once it runs
PIDS = {}

EXAMPLES = "/usr/share/doc/confined-run/examples"
CLIENT = "/usr/bin/confined-run"
SERVER = "/usr/lib/confined-run/server"
CONFIG = "/etc/confined-run/programs.toml"
FIREFOX = "/usr/lib/firefox/firefox"
LINK = "/usr/local/bin/firefox"
SECRET = f"{HOME}/.mozilla/firefox/x/logins.json"
CACHE_SECRET = f"{HOME}/.cache/mozilla/firefox/x/cache"
PROBE = f"{HOME}/probe/reader"  # a program of the session that reports what it can read

# Programs of the checks, next to those of the example config. All start the program at Firefox's path, so they get
# its profile, and their folders (<name>-<pid>) match its rules
TEST_PROGRAMS = """
[program.firefox-secrets]
start = ["/usr/lib/firefox/firefox"]
arguments = { parser = "gnu", open = ['/.*'] }
session-bus = ["--talk=org.freedesktop.Notifications"]
needs-unlocked-secrets = true

[program.firefox-display]
start = ["/usr/lib/firefox/firefox"]
arguments = { parser = "gnu", open = ['/.*'] }
session-bus = []
security-context = false

[program.firefox-plain]
start = ["/usr/lib/firefox/firefox"]
plain = "/opt/test/real"

# The command line that the launcher writes, for each parser
[program.firefox-gnu]
start = ["/usr/lib/firefox/firefox", "--fixed"]
plain = "/opt/test/real"
[program.firefox-gnu.arguments]
parser = "gnu"
flags = ["-n", "--new-window", "-w"]
options = { "--profile" = '[\\w .-]+', "-p" = '\\w+', "--diff" = ['/.*', '/.*'] }
open = ['https?://.*', '/.*', '[^-].*', '-']

[program.firefox-chromium]
start = ["/usr/lib/firefox/firefox"]
plain = "/opt/test/real"
arguments = { parser = "chromium", flags = ["--incognito"], options = { "--app" = 'https?://.*' }, open = ['/.*'] }

[program.firefox-exact]
start = ["/usr/lib/firefox/firefox"]
plain = "/opt/test/real"
arguments = { parser = "exact", flags = ["-startintray"], options = { "--grace" = '\\d+' }, open = ['tg:.*'] }
"""


def user_command(command, profile="user-session", shell=("bash", "-c"), user="me"):
    return ["aa-exec", "-p", profile, "--", "setpriv", "--reuid", user, "--regid", user, "--init-groups", *shell,
            *([command] if isinstance(command, str) else command)]


def as_user(command, profile="user-session", shell=("bash", "-c"), user="me", timeout=300, **extra_env):
    """Runs a shell command as the unprivileged user, in the session's profile."""
    return subprocess.run(user_command(command, profile, shell, user), env={**ENV, **extra_env},
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                          timeout=timeout, check=False).stdout


def in_desktop(command, **extra_env):
    """As in a terminal of the desktop: the user, user-session, and the variables of sway's session."""
    return as_user(command, **{**SESSION, **extra_env})


def in_session(command, timeout=120):
    """Runs a shell command as a service of the user's systemd."""
    unit = f"systemd-run --user --quiet --wait --pipe bash -c {shlex.quote(command)} 2>&1"
    return as_user(f"timeout -k 2 {timeout} {unit}", XDG_RUNTIME_DIR=f"/run/user/{UID}")


def wait_for(condition, seconds=30):
    for _ in range(int(seconds * 4)):
        if result := condition():
            return result
        time.sleep(0.25)
    return None


def label(pid):
    return root(f"cat /proc/{pid}/attr/current").strip()


# Attaches to a process with ptrace and opens its memory: prints the errno of each, 0 if it worked
TRACE = shlex.join(["python3", "-c", """
import ctypes, os, sys
pid = int(sys.argv[1])
c = ctypes.CDLL(None, use_errno=True)
traced = 0 if c.ptrace(16, pid, 0, 0) == 0 else ctypes.get_errno()
try:
    os.close(os.open(f"/proc/{pid}/mem", os.O_RDONLY))
    mem = 0
except OSError as error:
    mem = error.errno
print("TRACE", traced, "MEM", mem)
"""])


def place(program):
    """Puts a stand-in at Firefox's path: reader, real, or the portal app."""
    if program == "portal-app":
        root(f"install -m755 /opt/test/portal-app.py {FIREFOX}")
    else:
        root(f"cp /opt/test/{program} {FIREFOX}")


def sway(*args):
    return root(f"swaymsg -s {SESSION['SWAYSOCK']} {' '.join(args)}")


def views():
    """The windows in sway, each with the pid of its program."""
    found = []

    def walk(node):
        if node.get("pid"):
            found.append(node)
        for child in node.get("nodes", []) + node.get("floating_nodes", []):
            walk(child)
    try:
        walk(json.loads(sway("-t get_tree -r")))
    except json.JSONDecodeError:
        pass
    return found


def denials():
    return root("journalctl -k -b -g 'apparmor=\"DENIED\"' -o cat | tail -15")


# The package, the profiles and the config

def setup():
    output = root(f"{CLIENT} --version; {SERVER} --version; {CLIENT} --help")
    versions = [line for line in output.splitlines() if line.startswith("confined-run ")]
    check("(the client and the server are installed, with the same version)",
          len(versions) == 2 and versions[0] == versions[1] and "confined-run [--] <program>" in output, output)

    root(f"cp {EXAMPLES}/apparmor.d/tunables/confined-run /etc/apparmor.d/tunables/")
    profiles = ("confined-run", "greetd", "user-session", "confined-run.firefox")
    root(f"cp {' '.join(f'{EXAMPLES}/apparmor.d/{p}' for p in profiles)} /etc/apparmor.d/")
    result = subprocess.run(["apparmor_parser", "--replace", "--skip-cache",
                             *(f"/etc/apparmor.d/{p}" for p in profiles)], capture_output=True, text=True,
                            check=False)
    loaded = root("cat /sys/kernel/security/apparmor/profiles")
    check("(the example profiles load)",
          result.returncode == 0 and all(f"{p} (enforce)" in loaded for p in profiles),
          result.stderr + loaded)

    # As the admin sets it up: the config, the link, the mount calls that the session's profile allows
    root(f"mkdir -p /etc/confined-run && cp {EXAMPLES}/programs.toml {CONFIG}")
    with open(CONFIG, "a", encoding="utf-8") as f:
        f.write(TEST_PROGRAMS)
    root(f"ln -s {CLIENT} {LINK}; echo LIBMOUNT_FORCE_MOUNT2=always >> /etc/environment")

    root("setcap cap_setuid=ep /usr/bin/newuidmap; setcap cap_setgid=ep /usr/bin/newgidmap")
    # Yama would refuse the user's ptrace before AppArmor is asked: the checks are about AppArmor's rules
    root("sysctl -qw kernel.yama.ptrace_scope=0")
    with open("/etc/sudoers.d/me", "w", encoding="utf-8") as f:
        f.write("me ALL=(ALL) NOPASSWD: ALL\n")
    root(f"cp -a {FIREFOX} /opt/firefox-real")
    root(f"mkdir -p $(dirname {SECRET}) $(dirname {CACHE_SECRET}) $(dirname {PROBE})")
    root(f"echo SECRET-firefox > {SECRET}; echo SECRET-cache > {CACHE_SECRET}")
    root(f"cp /opt/test/reader {PROBE}; echo ordinary > {HOME}/notes.txt; chown -R me:me {HOME}")
    place("real")


def check_checks():
    """server --check, on the example and on broken configs."""
    output = root(f"{SERVER} --check {EXAMPLES}/programs.toml; echo exit $?")
    check("(server --check passes the example config)", output.endswith("exit 0\n") and "valid" in output, output)
    output = root(f"{SERVER} --check; echo exit $?")
    check("(server --check passes the config of the checks, from its default path)", output.endswith("exit 0\n"),
          output)

    root("mkdir -p /tmp/broken")
    broken = {
        "a start without an absolute path": ('[program.x]\nstart = ["x"]\n', "absolute path"),
        "a pattern that isn't a regular expression": (
            '[program.x]\nstart = ["/x"]\narguments = { parser = "gnu", open = ["("] }\n', "not a regular expression"),
        "a pattern with lookaround": (
            '[program.x]\nstart = ["/x"]\narguments = { parser = "gnu", open = ["(?!-).*"] }\n', "lookaround"),
        "args, which is arguments now": ('[program.x]\nstart = ["/x"]\nargs = ["/.*"]\n',
                                         "args is now [program.x.arguments], see confined-run.toml(5)"),
        "an old key": ('[program.x]\nstart = ["/x"]\nneeds-keepassxc = true\n', "unknown key needs-keepassxc"),
        "an unknown list": ('[program.x]\nstart = ["/x"]\narguments = { parser = "gnu", open = ["@nothing"] }\n',
                            "unknown list @nothing"),
        "a plain program that is the client": (f'[program.x]\nstart = ["/x"]\nplain = "{LINK}"\n',
                                               "itself"),
        "TOML that doesn't parse": ("[program.x\n", "/tmp/broken/"),
    }
    for name, (text, message) in broken.items():
        path = f"/tmp/broken/{len(text)}.toml"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        output = root(f"{SERVER} --check {path}; echo exit $?")
        check(f"(server --check fails on {name})", output.endswith("exit 1\n") and message in output, output)


# Before the session: the profiles alone

def baseline():
    """An ordinary program of the session doesn't reach the data."""
    check("a program of the session can't read the data",
          "GOT" not in (output := as_user(f"{PROBE} {SECRET} {CACHE_SECRET}")) and "PROFILE user-session" in output,
          output)
    check("nor as root of a user namespace of its own",
          "GOT" not in (output := as_user(f"unshare -Urm {PROBE} {SECRET} {CACHE_SECRET}")), output)
    check("nor as root", "GOT" not in (output := as_user(f"{PROBE} {SECRET}", user="root")), output)
    check("(a normal file in home is readable)", "GOT" in as_user(f"{PROBE} {HOME}/notes.txt"))
    check("(a folder in .cache can be made)", "made" in as_user(f"mkdir -p {HOME}/.cache/fresh/x && echo made"))


def moving_checks():
    """The rules go by path: the data mustn't get a path that they don't name."""
    folder = os.path.dirname(SECRET)
    name = os.path.basename(SECRET)
    ways = {
        "bind the file somewhere else": f"unshare -Urm sh -c 'mount --bind {SECRET} /tmp/x && cat /tmp/x'",
        "bind it with the new mount calls":
            f"unshare -Urm sh -c 'unset LIBMOUNT_FORCE_MOUNT2; mount --bind {SECRET} /tmp/x && cat /tmp/x'",
        "overlay its folder": (f"unshare -Urm sh -c 'mkdir -p /tmp/lo /tmp/ov && "
                               f"mount -t overlay o -olowerdir={folder}:/tmp/lo /tmp/ov && cat /tmp/ov/{name}'"),
        "move home with pivot_root": (f"unshare -Urm sh -c 'mkdir -p /tmp/h/old && mount --bind {HOME} /tmp/h && "
                                      "cd /tmp/h && pivot_root . old && "
                                      f"exec /old/usr/bin/cat /.mozilla/firefox/x/{name}'"),
        "bind home somewhere else": f"unshare -Urm sh -c 'mkdir -p /tmp/h2 && mount --bind {HOME} /tmp/h2 && "
                                    f"cat /tmp/h2/.mozilla/firefox/x/{name}'",
        "hard-link the file": f"ln {SECRET} {HOME}/link && cat {HOME}/link",
        "rename its folder": f"mv {HOME}/.mozilla {HOME}/moved && cat {HOME}/moved/firefox/x/{name}",
        "rename the folder above it": (f"mv {HOME}/.cache {HOME}/cache-moved && "
                                       f"cat {HOME}/cache-moved/mozilla/firefox/x/cache"),
    }
    for way, command in ways.items():
        output = as_user(f"timeout -k 2 12 bash -c {shlex.quote(command)}")
        check(f"a program of the session can't {way}", "SECRET-" not in output, output)
    root(f"rm -f {HOME}/link; [ -d {HOME}/moved ] && mv {HOME}/moved {HOME}/.mozilla; "
         f"[ -d {HOME}/cache-moved ] && mv {HOME}/cache-moved {HOME}/.cache; true")


def fakes():
    """Shell setups that put the probe at Firefox's path, the client's and the server's, in a namespace of the session,
    and where the data is then. A profile that went by path from the session would run the probe in it. Home can't be
    mounted into the new root (the session's profile denies it), so there the data is under the old root."""
    new_root = ("mkdir -p /tmp/new && mount -t tmpfs t /tmp/new && cd /tmp/new && "
                "mkdir -p usr/lib/firefox usr/bin usr/lib/confined-run proc dev old && "
                f"cp {PROBE} usr/lib/firefox/firefox && cp {PROBE} usr/bin/confined-run && "
                f"cp {PROBE} usr/lib/confined-run/server && "
                "mount --rbind /proc proc && mount --rbind /dev dev && pivot_root . old")
    binds = f"mount --bind {PROBE} {FIREFOX} && mount --bind {PROBE} {CLIENT} && mount --bind {PROBE} {SERVER}"
    return {"bind mounts": (binds, SECRET), "a new root": (new_root, "/old" + SECRET)}


def fake_checks():
    """A program of the session fakes Firefox, the client or the server at their paths, and runs them."""
    for way, (setup_commands, secret) in fakes().items():
        for path in (FIREFOX, CLIENT, SERVER):
            with open("/tmp/attempt.sh", "w", encoding="utf-8") as f:
                f.write(f"{setup_commands}\nexec {path} {secret}\n")
            output = as_user("timeout -k 2 12 unshare -Urm bash /tmp/attempt.sh", CHAIN=FIREFOX)
            check(f"a fake {os.path.basename(path)} with {way} gets no profile",
                  "SECRET" not in output and "PROFILE user-session" in output, output)

    sandbox = (f"bwrap --unshare-user --uid 0 --gid 0 --ro-bind /usr /usr --symlink usr/lib /lib "
               f"--symlink usr/lib /lib64 --symlink usr/bin /bin --proc /proc --dev /dev --bind {HOME} {HOME} "
               f"--bind {PROBE} {FIREFOX} --bind {PROBE} {CLIENT} --bind {PROBE} {SERVER} sleep 3 &\n"
               "sleep 1\npid=$(pgrep -u me -x sleep | tail -1)\n")
    joins = {
        "joined with nsenter": f"nsenter -t $pid -U -m --preserve-credentials {SERVER} {SECRET}",
        "run through /proc/<pid>/root": f"/proc/$pid/root{SERVER} {SECRET}",
        "run from an open file": f"exec 9< /proc/$pid/root{FIREFOX}; /proc/self/fd/9 {SECRET}",
    }
    for name, join in joins.items():
        with open("/tmp/attempt.sh", "w", encoding="utf-8") as f:
            f.write(f"{sandbox}{join}\nwait\n")
        output = as_user("timeout -k 2 20 bash /tmp/attempt.sh", CHAIN=FIREFOX)
        check(f"a bwrap sandbox with fakes, {name}, gets no profile", "SECRET" not in output, output)
    check("(a bwrap sandbox still starts)",
          "works" in as_user("bwrap --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 "
                             "--proc /proc --dev /dev echo works"))


# The session

def start_session():
    """Logs in with greetd, with the command of the example session file: the server, then sway, headless."""
    with open(f"{EXAMPLES}/wayland-sessions/sway-confined-run.desktop", encoding="utf-8") as f:
        command = next(line[5:].strip() for line in f if line.startswith("Exec="))
    with open("/etc/profile.d/vm.sh", "w", encoding="utf-8") as f:
        f.write("export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_HEADLESS_OUTPUTS=1 XDG_CURRENT_DESKTOP=sway "
                "XDG_SESSION_TYPE=wayland\n")
    root("mkdir -p /etc/sway /etc/xdg-desktop-portal")
    with open("/etc/sway/config", "w", encoding="utf-8") as f:
        f.write("exec systemctl --user import-environment WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP && "
                "dbus-update-activation-environment --systemd WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP && "
                "env > /tmp/session-env\n")
    with open("/etc/xdg-desktop-portal/sway-portals.conf", "w", encoding="utf-8") as f:
        f.write("[preferred]\ndefault=gtk\n")
    with open("/etc/greetd/config.toml", "w", encoding="utf-8") as f:
        f.write('[terminal]\nvt = 1\n[general]\nsource_profile = false\n'
                f'[default_session]\nuser = "me"\ncommand = "{command}"\n')
    root(f"loginctl enable-linger me; systemctl start user@{UID}; systemctl start greetd")
    ready = wait_for(lambda: os.path.exists("/tmp/session-env"), 60)
    check("(greetd logs in with the example session file, and sway starts)", ready,
          root("systemctl status greetd; journalctl -b -o cat -t confined-run | tail -20; "
               "journalctl -b -o cat _UID=1000 | tail -20") + denials())
    if not ready:
        raise RuntimeError("no session")
    with open("/tmp/session-env", encoding="utf-8") as f:
        SESSION.update(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    SESSION.update(XDG_RUNTIME_DIR=f"/run/user/{UID}", DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{UID}/bus")

    sway_pid = root("pgrep -u me -x sway").split()[0]
    server_pid = (root(f"pgrep -u me -f '^/usr/bin/python -I {SERVER}'").split() or ["0"])[0]
    PIDS.update(sway=sway_pid, server=server_pid)
    check("(the session runs in user-session, the launcher in confined-run, in the same scope)",
          label(sway_pid) == "user-session (enforce)" and label(server_pid) == "confined-run (enforce)"
          and root(f"cat /proc/{sway_pid}/cgroup") == root(f"cat /proc/{server_pid}/cgroup"),
          root(f"ps -o pid,ppid,label,args -u me; cat /proc/{sway_pid}/cgroup /proc/{server_pid}/cgroup"))
    check("(the user's systemd runs its programs in user-session)",
          (output := in_session("cat /proc/self/attr/current")).strip() == "user-session (enforce)", output)


def launcher_checks():
    """Nothing of the session gets into the launcher or takes its place."""
    output = as_user(f"{SERVER} --session /usr/bin/cat /proc/self/attr/current")
    check("a program of the session can't start the launcher in its profile",
          "user-session (enforce)" in output and "the session starts without the launcher" in output, output)

    take = ("python3 -c 'import socket\n"
            "for name in (\"confined-run/1000\", \"confined-run/x\"):\n"
            "    s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)\n"
            "    try: s.bind(\"\\0\" + name); print(\"BOUND\", name)\n"
            "    except OSError as e: print(name, e)'")
    output = as_user(take) + as_user(f"unshare -Urn {take}")
    check("the session can't bind the launcher's address, also not in a network namespace of its own",
          "BOUND" not in output and output.count("Permission denied") >= 3, output)

    server = PIDS["server"]
    output = as_user(f"kill -TERM {server}; kill -KILL {server}; kill -STOP {server}; sleep 0.5")
    output += root(f"grep State /proc/{server}/status")
    check("the session can't send the launcher a signal", "sleeping" in output or "running" in output, output)

    output = as_user(f"{TRACE} {server}; sudo {TRACE} {server}", timeout=60)
    check("the session can't trace the launcher or read its memory, also as root",
          output.count("TRACE 13 MEM 13") == 2, output)

    # A second login while the first one's launcher has the address
    output = root("setpriv --reuid me --regid me --init-groups aa-exec -p confined-run -- "
                  f"{SERVER} --session /usr/bin/cat /proc/self/attr/current 2>&1")
    check("(when the launcher can't listen, the session starts without it)",
          "user-session (enforce)" in output and "the session starts without the launcher" in output, output)

    # Another user connects to this user's launcher: it closes the connection
    ask = ("python3 -c 'import socket\ns = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)\n"
           "s.connect(\"\\0confined-run/1000\")\n"
           "try:\n    s.send(b\"{\\\"program\\\": \\\"firefox\\\"}\"); print(\"ANSWER\", s.recv(4096))\n"
           "except OSError as e: print(\"CLOSED\", e)'")
    output = as_user(ask, user="nobody")
    check("another user gets nothing from the launcher", "started" not in output and
          ("ANSWER b''" in output or "CLOSED" in output), output)


def start_checks():
    """What a program started through the launcher gets, and what the caller gets back."""
    place("reader")
    output = in_desktop(f"{LINK} {SECRET} {CACHE_SECRET}")
    check("(Firefox through the launcher runs in its profile and reads its data)",
          "PROFILE confined-run.firefox " in output and output.count("GOT ") == 2, output + denials())

    output = in_desktop(f"{CLIENT} firefox {SECRET}; {CLIENT} -- firefox {SECRET}")
    check("(the same with confined-run firefox, and confined-run -- firefox)",
          output.count("PROFILE confined-run.firefox ") == 2 and output.count("GOT ") == 2, output)

    output = root(f"aa-exec -p confined-run -- {PROBE} {SECRET}")
    check("the launcher's own profile can't read the data", "GOT" not in output and "PROFILE confined-run " in output,
          output)

    output = in_desktop(f"{LINK} --remote-debugging-port=9222 {SECRET}; echo exit $?")
    check("(an option that isn't allowed starts the plain program, without the data)",
          "PROFILE user-session" in output and "the option '--remote-debugging-port' isn't allowed, so the plain "
          "firefox" in output and "GOT" not in output, output)
    argument_checks()

    root("cp /opt/test/reader /usr/bin/sometool")
    output = in_desktop(f"{CLIENT} sometool {SECRET}")
    check("(a program that isn't in the config starts plain)",
          "sometool is not in" in output and "PROFILE user-session" in output and "GOT" not in output, output)

    output = in_desktop(f"unshare -Urn {LINK} {SECRET}")
    check("(in a network namespace of its own, without the launcher, the plain program starts)",
          "no launcher" in output and "PROFILE user-session" in output and "GOT" not in output, output)

    root("ln -sf /usr/bin/confined-run /usr/bin/firefox-loop")
    with open(CONFIG, "a", encoding="utf-8") as f:
        f.write('\n[program.firefox-loop]\nstart = ["/usr/lib/firefox/firefox"]\n')
    output = in_desktop(f"{CLIENT} firefox-loop --x; echo exit $?")
    check("(a plain program that is the client fails instead of starting itself)",
          "is confined-run itself" in output and output.endswith("exit 126\n"), output)
    root(f"sed -i '/^\\[program.firefox-loop\\]/,$d' {CONFIG}; rm /usr/bin/firefox-loop")
    output = in_desktop(f"{CLIENT} firefox-plain --x")
    check("(plain from the config)", "REAL PROGRAM" in output, output)

    output = in_desktop(f"{LINK} /print-env", LD_PRELOAD="/tmp/x.so", NODE_OPTIONS="--inspect", HOME="/tmp",
                        GTK_MODULES="x", DISPLAY=":0", XDG_CURRENT_DESKTOP="sway")
    env = dict(line[4:].split("=", 1) for line in output.splitlines() if line.startswith("ENV "))
    check("only the variables of the config get through",
          "PROFILE confined-run.firefox " in output
          and not {"LD_PRELOAD", "NODE_OPTIONS", "GTK_MODULES", "DISPLAY"} & env.keys()
          and env.get("HOME") == HOME and env.get("XDG_CURRENT_DESKTOP") == "sway"
          and env.get("PATH") == "/usr/lib/confined-run/bin:/usr/bin"
          and "/confined-run/firefox-" in env.get("DBUS_SESSION_BUS_ADDRESS", "")
          and "/confined-run/firefox-" in env.get("WAYLAND_DISPLAY", ""), output)

    output = in_desktop(f"mkdir -p /tmp/here && cd /tmp/here && {LINK} /nothing < /dev/null; echo exit $?")
    check("(the program gets the caller's folder, and the caller its exit code)",
          "CWD /tmp/here" in output and "NO /nothing" in output and output.endswith("exit 1\n"), output)

    output = in_desktop(f"echo piped | {LINK} /dev/stdin")
    check("(the program gets the caller's standard input)", "GOT /dev/stdin: piped" in output, output)

    output = in_desktop(f"{LINK} /term; echo exit $?")
    check("(a program ended by a signal ends the caller with the same signal)", output.endswith("exit 143\n"),
          output)

    for name in ("TERM", "INT", "HUP"):
        output = in_desktop(f"timeout -s {name} 3 {LINK} /sleep; echo exit $?; sleep 1; "
                            f"pgrep -f '^{FIREFOX} /sleep' || echo gone")
        check(f"(SIGTERM, SIGINT, SIGHUP to the caller stop the program: {name})",
              "exit 124" in output and "gone" in output, output)

    output = in_desktop(f"{LINK} /sleep & sleep 1; pid=$(pgrep -f '^{FIREFOX} /sleep'); "
                        "cat /proc/$pid/cgroup; kill $pid")
    check("(the program runs in the scope of the session)", root(f"cat /proc/{PIDS['sway']}/cgroup") in output, output)

    caller = subprocess.Popen(user_command(f"{LINK} /sleep"), env={**ENV, **SESSION}, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    pid = wait_for(lambda: root(f"pgrep -f '^{FIREFOX} /sleep'").split(), 10)[0]
    output = as_user(f"{TRACE} {pid}; sudo {TRACE} {pid}", timeout=60)
    root(f"kill {pid}")
    caller.wait(timeout=10)
    check("the session can't trace Firefox or read its memory, also as root",
          output.count("TRACE 13 MEM 13") == 2, output)

    place("real")
    output = in_desktop(f"timeout -k 2 12 unshare -Urm bash -c 'mount --bind {PROBE} {FIREFOX} && {LINK} {SECRET}'")
    check("a fake Firefox in a namespace, asking the launcher, gets the real program",
          "REAL PROGRAM" in output and "SECRET" not in output, output)

    place("reader")
    with open(CONFIG, "a", encoding="utf-8") as f:
        f.write('\n[program.firefox-new]\nstart = ["/usr/lib/firefox/firefox"]\n'
                'arguments = { parser = "gnu", open = ["/.*"] }\n')
    output = in_desktop(f"{CLIENT} firefox-new {SECRET}")
    check("(a program added to the config starts at once)", "PROFILE confined-run.firefox " in output, output)
    root(f"sed -i '/^\\[program.firefox-new\\]/,$d' {CONFIG}")
    place("real")


def argument_checks():
    """The stand-in at Firefox's path gets the command line that the launcher wrote, not the caller's."""
    def argv(command):
        output = in_desktop(command)
        lines = [line for line in output.splitlines() if line.startswith("ARGV")]
        return (lines[0] if lines else ""), output

    cases = [
        # The example's Firefox: mozilla, no separator, the option as the table writes it
        (f"{LINK} --NEW-WINDOW --p work https://example.org page.html",
         "ARGV [-new-window] [-P] [work] [https://example.org] [./page.html]"),
        (f"{LINK} -- https://example.org", "ARGV [https://example.org]"),
        # gnu: combined flags, values written one way, the separator, ./ for relative paths, - as it is
        (f"{CLIENT} firefox-gnu -nw --profile 'my work' -pX tunnel /x - https://example.org",
         "ARGV [--fixed] [-n] [-w] [--profile=my work] [-p] [X] [--] [./tunnel] [/x] [-] [https://example.org]"),
        (f"{CLIENT} firefox-gnu --diff /a /b -- chat", "ARGV [--fixed] [--diff] [/a] [/b] [--] [./chat]"),
        (f"{CLIENT} firefox-gnu --new-window", "ARGV [--fixed] [--new-window]"),
        (f"{CLIENT} firefox-chromium -incognito --app=https://example.org /x",
         "ARGV [--incognito] [--app=https://example.org] [--] [/x]"),
        (f"{CLIENT} firefox-exact -startintray --grace 5 tg://resolve",
         "ARGV [-startintray] [--grace] [5] [--] [tg://resolve]"),
    ]
    for command, expected in cases:
        line, output = argv(command)
        check(f"(the launcher writes: {command.split(' ', 1)[1]})",
              line == expected and "PROFILE confined-run.firefox " in output, output)

    refused = [
        (f"{CLIENT} firefox-gnu --load-extension=/x", "the option '--load-extension' isn't allowed"),
        (f"{CLIENT} firefox-gnu -nx", "the option '-x' isn't allowed"),
        (f"{CLIENT} firefox-gnu --profile", "--profile needs a value"),
        (f"{CLIENT} firefox-gnu --profile=a/b", "the value 'a/b' of --profile isn't allowed"),
        (f"{CLIENT} firefox-gnu -p -x", "the value '-x' of -p isn't allowed"),
        (f"{CLIENT} firefox-gnu --diff /a -b", "the value '-b' of --diff isn't allowed"),
        (f"{CLIENT} firefox-exact --grace -5", "the value '-5' of --grace isn't allowed"),
        (f"{CLIENT} firefox-gnu --diff /a /b -- -n", "'-n' isn't allowed to open"),
        (f"{CLIENT} firefox-gnu --new-window=1", "--new-window takes no value"),
        (f"{CLIENT} firefox-chromium --app https://example.org", "--app needs a value, written as --app=<value>"),
        (f"{CLIENT} firefox-exact --grace=5", "the option '--grace=5' isn't allowed"),
        (f"{CLIENT} firefox-exact https://example.org", "'https://example.org' isn't allowed to open"),
        (f"{LINK} -- -", "'-' isn't allowed to open"),
    ]
    for command, message in refused:
        output = in_desktop(command)
        plain = "REAL PROGRAM" in output or "PROFILE user-session" in output
        check(f"(refused, the plain program starts: {command.split(' ', 1)[1]})",
              message in output and plain and "PROFILE confined-run.firefox" not in output, output)


def bus_checks():
    """The D-Bus filter, the secret store, the compositor's mark, xdg-open, and the portal."""
    place("reader")
    in_session("true")
    output = in_desktop(f"{CLIENT} firefox-secrets /print-env; echo exit $?")
    check("(needs-unlocked-secrets: without a secret store the program doesn't start)",
          "needs the secret store unlocked" in output and output.endswith("exit 1\n")
          and "PROFILE" not in output, output)
    root("cp /opt/test/secrets.py /tmp/; chmod 644 /tmp/secrets.py")
    as_user("systemd-run --user --quiet --unit=secrets python3 /tmp/secrets.py", XDG_RUNTIME_DIR=f"/run/user/{UID}")
    time.sleep(1)
    output = in_desktop(f"{CLIENT} firefox-secrets {SECRET}")
    check("(needs-unlocked-secrets: with the default collection unlocked it starts)",
          "PROFILE confined-run.firefox " in output and "GOT" in output, output)

    output = in_desktop(f"{CLIENT} firefox-display /print-env")
    env = dict(line[4:].split("=", 1) for line in output.splitlines() if line.startswith("ENV "))
    check("(security-context = false: the caller's Wayland display, a D-Bus filter all the same)",
          env.get("WAYLAND_DISPLAY") == SESSION.get("WAYLAND_DISPLAY")
          and "/confined-run/firefox-display-" in env.get("DBUS_SESSION_BUS_ADDRESS", ""), output)

    place("portal-app")
    output = in_desktop(f"{LINK} settings names background")
    check("(the portal answers a program through its filter)",
          "PROFILE confined-run.firefox " in output and "SETTINGS" in output and "SETTINGS refused" not in output,
          output + denials())
    check("its D-Bus filter passes only what the config allows",
          "BACKGROUND refused" in output and "NAMES" in output and "org.freedesktop.systemd1" not in output
          and "org.freedesktop.secrets" not in output, output)

    # A link opened with xdg-open of {lib}/bin: the portal opens it with the program for https, the launcher's Firefox
    root("mkdir -p /usr/local/share/applications && "
         f"sed 's|^Exec=/usr/lib/firefox/firefox|Exec={LINK}|' /usr/share/applications/firefox.desktop "
         "> /usr/local/share/applications/firefox.desktop && update-desktop-database /usr/local/share/applications")
    as_user("xdg-mime default firefox.desktop x-scheme-handler/https x-scheme-handler/http")
    output = in_desktop(f"{LINK} xdg-open")
    opened = wait_for(lambda: "ARGS https://example.org/from-portal" in root("journalctl -b _UID=1000 -o cat"), 20)
    journal = root("journalctl -b _UID=1000 -o cat | grep -a -A1 'ARGS https://example.org/from-portal'")
    check("(xdg-open of {lib}/bin opens a link through the portal, in the launcher's Firefox)",
          opened and "XDGOPEN 0" in output and "PROFILE confined-run.firefox" in root(
              "journalctl -b _UID=1000 -o cat | grep -a -B1 'ARGS https://example.org/from-portal'"),
          output + journal + root("journalctl -b _UID=1000 -o cat | tail -20"))
    place("real")

    # The real Firefox, as sway's own exec starts it
    root(f"cp /opt/firefox-real {FIREFOX}")
    sway(f"exec {LINK} about:blank")
    window = wait_for(lambda: [v for v in views() if v.get("app_id") == "firefox"], 90)
    if window:
        view, pid = window[0], window[0]["pid"]
        check("(the real Firefox starts from sway in its profile, marked by sway as sandboxed: security-context-v1)",
              label(pid) == "confined-run.firefox (enforce)" and view.get("sandbox_engine") == "confined-run"
              and view.get("sandbox_app_id") == "firefox", f"{label(pid)} {json.dumps(view)[:600]}")
    else:
        check("(the real Firefox starts from sway in its profile, marked by sway as sandboxed: security-context-v1)",
              False, root("journalctl -b _UID=1000 -o cat | tail -30") + denials())
    root(f"pkill -f {FIREFOX}; sleep 1")
    # Not a check: what the example profile refused the real Firefox, to see what it might lack
    refused = {}
    for line in root("journalctl -k -b -g 'apparmor=\"DENIED\".*profile=\"confined-run.firefox\"' -o cat").splitlines():
        fields = dict(re.findall(r'(\w+)="([^"]*)"', line))
        key = f"{fields.get('operation')} {fields.get('name')} {fields.get('requested_mask')}"
        refused[key] = refused.get(key, 0) + 1
    print("info: what confined-run.firefox refused the real Firefox:", flush=True)
    for key, count in sorted(refused.items(), key=lambda item: -item[1])[:40]:
        print(f"info:   {count:4} {key}", flush=True)
    place("real")


def session_checks():
    """What the session's profile must keep working."""
    root("touch /tmp/outside")
    output = as_user(
        "systemd-run --user --quiet --wait --pipe -p PrivateTmp=yes -p ProtectHome=read-only -p ProtectSystem=strict "
        "-p PrivateUsers=yes bash -c 'touch ~/x 2>&1; ls /tmp/outside 2>&1; echo $(id -u)' 2>&1",
        XDG_RUNTIME_DIR=f"/run/user/{UID}")
    check("(a user service gets PrivateTmp, ProtectHome, ProtectSystem and PrivateUsers)",
          "Read-only file system" in output and "No such file" in output, output)

    output = in_session("sudo sh -c 'mount -t tmpfs t /mnt && umount /mnt && chroot / echo works'")
    check("(sudo can mount and chroot)", output == "works\n", output)

    sandbox = ("--ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /bin "
               "--proc /proc --dev /dev --tmpfs /tmp")
    output = in_session(f"bwrap {sandbox} bwrap {sandbox} echo works")
    check("(a bwrap sandbox in another one)", output == "works\n", output)


def main():
    try:
        setup()
        check_checks()
        baseline()
        moving_checks()
        fake_checks()
        start_session()
        launcher_checks()
        start_checks()
        bus_checks()
        session_checks()
    except BaseException:  # pylint: disable=broad-except
        traceback.print_exc(file=sys.stdout)
        check("the checks ran to the end", False)
    passed = sum(results)
    print(f"RESULT: {passed} ok, {len(results) - passed} failed", flush=True)
    time.sleep(0.5)
    subprocess.run(["systemctl", "poweroff", "-ff"], check=False)


main()
