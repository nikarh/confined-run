"""Stands in for a Secret Service (org.freedesktop.secrets) with an unlocked default collection."""

from gi.repository import Gio, GLib

XML = """<node><interface name="org.freedesktop.Secret.Service">
  <method name="ReadAlias"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  <method name="Unlock">
    <arg type="ao" direction="in"/><arg type="ao" direction="out"/><arg type="o" direction="out"/>
  </method>
</interface></node>"""


def method(_connection, _sender, _path, _interface, name, parameters, invocation):
    if name == "ReadAlias":
        invocation.return_value(GLib.Variant("(o)", ("/org/freedesktop/secrets/collection/login",)))
    else:
        invocation.return_value(GLib.Variant("(aoo)", (parameters.unpack()[0], "/")))


def connected(connection, _name):
    connection.register_object("/org/freedesktop/secrets", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], method,
                               None, None)


Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.secrets", Gio.BusNameOwnerFlags.NONE, connected, None, None)
GLib.MainLoop().run()
