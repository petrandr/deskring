"""Pauses this computer's music and videos during calls, through MPRIS: the media controls
that players and browsers offer to the desktop."""
from gi.repository import Gio, GLib

PREFIX = "org.mpris.MediaPlayer2."
PLAYER = "org.mpris.MediaPlayer2.Player"
PATH = "/org/mpris/MediaPlayer2"
# Stand for other players: those on the phone, and those that are listed themselves.
SKIPPED = ("kdeconnect", "playerctld")
RESUME_AFTER = 1500  # ms: the call's sound ends first, and another call may follow


class Players:
    def __init__(self, bus):
        self.bus = bus
        self.paused = []  # the ones to continue
        self._in_call = False
        self._timer = 0

    def pause(self):
        """Once, when the first call begins: what is started later is wanted."""
        if self._timer:  # still paused from the last call
            GLib.source_remove(self._timer)
            self._timer = 0
            self._in_call = True
        if self._in_call:
            return
        self._in_call = True

        def listed(names):
            for name in names or ():
                if name.startswith(PREFIX) and not name[len(PREFIX):].startswith(SKIPPED):
                    self._properties(name, lambda found, n=name: self._pause(n, found))
        self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                   "ListNames", None, listed)

    def _pause(self, name, found):
        if (self._in_call and found.get("PlaybackStatus") == "Playing"
                and found.get("CanPause", True)):
            self.paused.append(name)
            self._call(name, PATH, PLAYER, "Pause")

    def resume(self, at_once=False):
        """After the last call. A player that was closed or used meanwhile is left alone."""
        if self._timer and at_once:  # about to continue anyway
            GLib.source_remove(self._timer)
            self._timer = 0
        elif not self._in_call:
            return
        self._in_call = False

        def go():
            self._timer = 0
            paused, self.paused = self.paused, []
            for name in paused:
                self._properties(name, lambda found, n=name: found.get(
                    "PlaybackStatus") == "Paused" and self._call(n, PATH, PLAYER, "Play"))
            return GLib.SOURCE_REMOVE
        if at_once:  # Deskring is quitting: no time to ask
            for name in self.paused:
                self._call(name, PATH, PLAYER, "Play")
            self.paused = []
            self.bus.flush_sync(None)
        else:
            self._timer = GLib.timeout_add(RESUME_AFTER, go)

    def _properties(self, name, on_found):
        self._call(name, PATH, "org.freedesktop.DBus.Properties", "GetAll",
                   GLib.Variant("(s)", (PLAYER,)), lambda found: on_found(found or {}))

    def _call(self, name, path, interface, method, args=None, on_done=None):
        def done(bus, result):
            try:
                answer = bus.call_finish(result).unpack()
            except GLib.Error:
                answer = None  # a player that does not answer is no reason to complain
            if on_done:
                on_done(answer[0] if answer else None)
        self.bus.call(name, path, interface, method, args, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 3000, None, done)
