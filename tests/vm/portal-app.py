#!/usr/bin/python3 -I
"""Stands in for an app that confined-run starts with a D-Bus of its own (session-bus): uses the desktop portal through
its filter, and xdg-open. Each argument is one thing to try: the launcher writes the words as ./settings."""

import os
import subprocess
import sys

from gi.repository import Gio, GLib

with open("/proc/self/attr/current", encoding="utf-8") as f:
    print("PROFILE", f.read().strip())
print("ARGS", " ".join(sys.argv[1:]))
print("BUS", os.environ.get("DBUS_SESSION_BUS_ADDRESS"), flush=True)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop")


def call(interface, method, args, to=PORTAL):
    return bus.call_sync(*to, interface, method, args, None, Gio.DBusCallFlags.NONE, 30000, None).unpack()


for what in (word.removeprefix("./") for word in sys.argv[1:]):
    try:
        if what == "settings":
            print("SETTINGS", call("org.freedesktop.portal.Settings", "ReadOne",
                                   GLib.Variant("(ss)", ("org.freedesktop.appearance", "color-scheme"))))
        elif what == "background":
            call("org.freedesktop.portal.Background", "RequestBackground", GLib.Variant("(sa{sv})", ("", {})))
            print("BACKGROUND allowed")
        elif what == "names":
            names, = call("org.freedesktop.DBus", "ListNames", None, ("org.freedesktop.DBus", "/org/freedesktop/DBus"))
            print("NAMES", " ".join(sorted(n for n in names if not n.startswith(":"))))
        elif what == "xdg-open":
            # The one in {lib}/bin, from PATH as the config sets it
            result = subprocess.run(["xdg-open", "https://example.org/from-portal"], capture_output=True, text=True,
                                    check=False)
            print("XDGOPEN", result.returncode, result.stderr.strip())
    except GLib.Error as error:
        print(what.upper(), "refused:", error.message)
    sys.stdout.flush()
