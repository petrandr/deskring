"""Deskring was called PhoneDesk before version 1.2.0. What that kept moves over once."""
import os
import time

from gi.repository import Gio, GLib

NAME, APP_ID = "phonedesk", "local.phonedesk.PhoneDesk"
RULES = ("wireplumber/wireplumber.conf.d/51-{}.conf", "wireplumber/bluetooth.lua.d/51-{}.lua")


def _quit_it(bus):
    """The two must not run side by side: both would announce every call."""
    def running():
        return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                             "org.freedesktop.DBus", "NameHasOwner",
                             GLib.Variant("(s)", (APP_ID,)), None, 0, 1000, None).unpack()[0]
    try:
        if not running():
            return
        bus.call_sync(APP_ID, "/" + APP_ID.replace(".", "/"), "org.freedesktop.Application",
                      "ActivateAction", GLib.Variant("(sava{sv})", ("quit", [], {})),
                      None, 0, 2000, None)
        until = time.monotonic() + 3
        while running() and time.monotonic() < until:
            time.sleep(0.05)
    except GLib.Error:
        pass


def move_over(name, config_dir, data_dir, bus=None):
    """Returns whether PhoneDesk started at login, for Deskring to do so instead."""
    old, new = (os.path.join(config_dir, n) for n in (NAME, name))
    if not os.path.isdir(old) or os.path.exists(new):
        return False
    try:
        _quit_it(bus or Gio.bus_get_sync(Gio.BusType.SESSION))
    except GLib.Error:
        pass
    # The settings go last: as long as they are there, this is tried again.
    for source, target in (
            *((os.path.join(config_dir, r.format(NAME)), os.path.join(config_dir, r.format(name)))
              for r in RULES),
            (os.path.join(data_dir, NAME), os.path.join(data_dir, name)), (old, new)):
        if os.path.exists(source) and not os.path.exists(target):
            os.rename(source, target)
    try:
        os.unlink(os.path.join(config_dir, "autostart", APP_ID + ".desktop"))
    except FileNotFoundError:
        return False
    return True
