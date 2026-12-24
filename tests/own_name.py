"""For the stand-ins of services that are always there."""
from gi.repository import GLib


def own_name(bus, name):
    """Returns once the bus knows the name. Gio.bus_own_name_on_connection does not wait, so a
    test's first question could come too early, and nobody would ever answer it."""
    answer, = bus.call_sync(
        "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
        GLib.Variant("(su)", (name, 4)), None, 0, 5000, None).unpack()  # 4: do not queue
    assert answer == 1, f"{name} is taken"
