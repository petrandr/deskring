import os
import sys
import time
import unittest
from unittest import mock

from gi.repository import Gio, GLib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.audio.players import PATH, PLAYER, PREFIX, Players  # noqa: E402

XML = f"""<node><interface name='{PLAYER}'><method name='Play'/><method name='Pause'/>
<property name='PlaybackStatus' type='s' access='read'/>
<property name='CanPause' type='b' access='read'/></interface></node>"""


class FakePlayer:
    def __init__(self, address, name, status, can_pause=True):
        self.status, self.can_pause, self.log = status, can_pause, []
        self.bus = connect(address)
        self.bus.register_object(
            PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], self._method,
            lambda _b, _s, _p, _i, key: GLib.Variant("s", self.status)
            if key == "PlaybackStatus" else GLib.Variant("b", self.can_pause), None)
        Gio.bus_own_name_on_connection(self.bus, PREFIX + name, Gio.BusNameOwnerFlags.NONE,
                                       None, None)

    def _method(self, _b, _s, _p, _i, method, _args, invocation):
        self.log.append(method)
        self.status = "Playing" if method == "Play" else "Paused"
        invocation.return_value(None)


def connect(address):
    bus = Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
    bus.set_exit_on_close(False)
    return bus


class PlayersTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch("deskring.audio.players.RESUME_AFTER", 150)
        patch.start()
        self.addCleanup(patch.stop)
        test_bus = Gio.TestDBus()
        test_bus.up()
        self.addCleanup(test_bus.stop)
        self.address = test_bus.get_bus_address()
        self.music = FakePlayer(self.address, "spotify", "Playing")
        self.video = FakePlayer(self.address, "firefox.instance1", "Paused")
        self.radio = FakePlayer(self.address, "radio", "Playing", can_pause=False)
        self.phone = FakePlayer(self.address, "kdeconnect.mpris_1", "Playing")
        self.players = Players(connect(self.address))
        self.spin(0.1)

    def spin(self, seconds=0.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    def test_only_what_was_playing(self):
        self.players.pause()
        self.players.pause()  # as the call changes
        self.spin()
        self.assertEqual(self.music.log, ["Pause"])
        self.players.resume()
        self.players.resume()
        self.spin(0.05)
        self.assertEqual(self.music.log, ["Pause"])  # not at once
        self.spin()
        self.assertEqual(self.music.log, ["Pause", "Play"])
        self.assertEqual(self.video.log + self.radio.log + self.phone.log, [])

    def test_used_during_the_call(self):
        self.players.pause()
        self.spin()
        self.music.status, self.video.status = "Stopped", "Playing"
        self.players.pause()
        self.players.resume()
        self.spin()
        self.assertEqual((self.music.log, self.video.log), (["Pause"], []))

    def test_another_call_right_after(self):
        self.players.pause()
        self.spin()
        self.players.resume()
        self.players.pause()
        self.spin()
        self.assertEqual(self.music.log, ["Pause"])
        self.players.resume()
        self.spin()
        self.assertEqual(self.music.log, ["Pause", "Play"])

    def test_a_call_that_ends_at_once(self):
        self.players.pause()
        self.players.resume()
        self.spin()
        self.assertEqual((self.music.status, self.players.paused), ("Playing", []))

    def test_quitting_right_after_a_call(self):
        self.players.pause()
        self.spin()
        self.players.resume()
        self.players.resume(at_once=True)
        self.spin(0.08)  # before it would have continued by itself
        self.assertEqual(self.music.log, ["Pause", "Play"])

    def test_quitting_during_a_call(self):
        self.players.pause()
        self.spin()
        self.players.resume(at_once=True)
        self.spin()
        self.assertEqual(self.music.log, ["Pause", "Play"])


if __name__ == "__main__":
    unittest.main()
