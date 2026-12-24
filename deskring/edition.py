"""Deskring, or Deskring Dev: the yellow one, which runs from a copy of the source.

Both can be installed, each with its own settings, but only one runs at a time: two would
announce every call twice and fight over its sound. Opening one closes the other, and when
Dev is closed, the one it took over from comes back."""
import os
import shutil
import subprocess
import sys
import time

from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def is_dev():
    """Packages have no install.sh. The demo and its screenshots show the ordinary one."""
    said = os.environ.get("DESKRING_DEV")
    if said:
        return said == "1"
    return (os.environ.get("DESKRING_TEST") != "1"
            and os.path.exists(os.path.join(HERE, "install.sh")))


DEV = is_dev()
STABLE_ID = "io.github.petrandr.Deskring"
DEV_ID = STABLE_ID + ".Devel"
APP_ID, OTHER_ID = (DEV_ID, STABLE_ID) if DEV else (STABLE_ID, DEV_ID)
NAME, OTHER_NAME = ("Deskring Dev", "Deskring") if DEV else ("Deskring", "Deskring Dev")
FOLDER = "deskring-dev" if DEV else "deskring"  # of the settings, and of the data
ICON = os.path.join(HERE, "data", "icon-dev.svg" if DEV else "icon.svg")
LAUNCHER = os.path.join(HERE, "deskring.sh")
STARTING = 5  # seconds in which the other one is taken to have been started before


def running(bus, app_id):
    return bus.call_sync(
        "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
        "NameHasOwner", GLib.Variant("(s)", (app_id,)), None, 0, 2000, None).unpack()[0]


def ask_to_quit(bus, app_id):
    # "step-aside": without bringing back the one that is asking. Only Dev has it.
    action = "step-aside" if app_id == DEV_ID else "quit"
    bus.call(app_id, "/" + app_id.replace(".", "/"), "org.freedesktop.Application",
             "ActivateAction", GLib.Variant("(sava{sv})", (action, [], {})), None,
             Gio.DBusCallFlags.NO_AUTO_START, 5000, None, None)


def in_call(service):
    """Whether there is a call now. service: a Telephony, asked before the app runs."""
    loop, found, waiting = GLib.MainLoop(), [], [True]

    def answered(_gateways, calls):
        found.extend(calls)
        loop.quit()

    def too_late():
        waiting.clear()
        loop.quit()
        return GLib.SOURCE_REMOVE
    timer = GLib.timeout_add(3000, too_late)
    service._read(answered)
    loop.run()
    if waiting:
        GLib.source_remove(timer)
    return bool(found)


def _notify(bus, title, text):
    """Not as an app: it is not running."""
    print(f"{title}. {text}", file=sys.stderr)
    try:
        bus.call_sync(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications", "Notify", GLib.Variant("(susssasa{sv}i)", (
                NAME, 0, ICON, title, text, [], {}, -1)), None, 0, 2000, None)
    except GLib.Error:
        pass


def take_over(bus, service, patience=6):
    """Closes the other one. Returns whether it was running, or None to not start now.
    service() gives a Telephony."""
    try:
        if running(bus, APP_ID) or not running(bus, OTHER_ID):
            return False
        if in_call(service()):
            _notify(bus, f"{NAME} was not opened",
                    f"End the call first: {OTHER_NAME} is handling it.")
            return None
        ask_to_quit(bus, OTHER_ID)
        until = time.monotonic() + patience
        while running(bus, OTHER_ID):
            if time.monotonic() > until:
                _notify(bus, f"{NAME} was not opened", f"Close {OTHER_NAME} first.")
                return None
            time.sleep(0.05)
        return True
    except GLib.Error as error:
        print("Could not look for the other Deskring:", error.message, file=sys.stderr)
        return False


def bring_back():
    """Starts the installed one, in the background."""
    command = shutil.which("deskring")
    if command:
        env = {k: v for k, v in os.environ.items() if k != "DESKRING_DEV"}
        subprocess.Popen([command, "--background"], env=env, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
