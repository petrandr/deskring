"""Telling whether a microphone is too loud, and the test in Preferences."""
import array
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.audio.level import (GOOD, LOUD, LOW, NOTHING, Listener, LevelWatch,  # noqa: E402
                                  at_limit, judge, loudness, lower)
from deskring.audio.pipewire import Device  # noqa: E402
from deskring.audio.recording import RATE  # noqa: E402
from deskring.ui.callwindow import DevicePicker, plain_name  # noqa: E402
from gi.repository import Adw, Gtk  # noqa: E402


def voice(peak, seconds=1.0):
    """peak: above 32767 it is cut off, as in a microphone that is too loud."""
    return array.array("h", (max(-32768, min(32767, int(peak * math.sin(i / 9))))
                             for i in range(int(RATE * seconds))))


class LevelTest(unittest.TestCase):
    def test_judge(self):
        for peak, verdict in ((60000, LOUD), (20000, GOOD), (1400, GOOD), (200, LOW),
                              (5, NOTHING), (0, NOTHING)):
            self.assertEqual(judge(voice(peak), voice(peak)), verdict, peak)
        self.assertEqual(judge([], []), NOTHING)
        self.assertEqual((at_limit([]), at_limit([0, 32767, -32768, 5])), (0, .5))

    def test_pauses_do_not_count(self):
        self.assertAlmostEqual(loudness(voice(9000) + voice(0, 2)), loudness(voice(9000)), 0)

    def test_lowered_until_it_is_quiet_enough(self):
        self.assertEqual([lower(p) for p in (150, 100, 76, 75, 65, 25, 20)],
                         [65, 65, 65, 60, 50, 20, 20])

    def test_reads_whole_samples(self):
        listener = Listener("mic", lambda *_a, **_k: ["printf", "abc"])
        got = array.array("h")
        while listener._process.poll() is None or not got:
            got.extend(listener.read())
        self.assertEqual(got.tobytes(), b"ab")
        listener.stop()
        listener.stop()
        self.assertFalse(Listener("mic", lambda *_a, **_k: ["/nowhere"]).read())


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.now, self.sound, self.made = 0, voice(60000), []

        def listener(name):
            self.made.append(mock.Mock(read=lambda: self.sound))
            return self.made[-1]
        self.watch = LevelWatch(listener, lambda: self.now)

    def look(self, seconds, percent=100, talking=True):
        for _ in range(seconds):
            self.now += 1
            told = self.watch.look("mic", percent, talking)
        return told

    def test_says_so_only_after_some_seconds_and_for_a_while(self):
        self.assertFalse(self.look(2))
        self.assertTrue(self.look(1))
        self.sound = voice(9000)
        self.assertTrue(self.look(15))  # it does not come and go with each word
        self.assertFalse(self.look(10))

    def test_starts_anew_with_another_volume(self):
        self.look(5)
        self.assertFalse(self.look(1, 65))
        self.assertEqual(len(self.made), 2)
        self.made[0].stop.assert_called_once()

    def test_only_during_the_conversation(self):
        self.assertFalse(self.look(9, talking=False))
        self.assertFalse(self.watch.look("", None, True))


@unittest.skipUnless(Gtk.init_check(), "needs a display")
class PickerTest(unittest.TestCase):
    def test_names_what_is_used(self):
        Adw.init()
        app = mock.Mock(config={"speaker": ""})
        picker = DevicePicker(app, "speaker", "x")
        devices = [Device("a", "Built-in Audio"), Device("usb", "Desk speaker")]
        self.assertEqual(plain_name(devices[0]), "This computer")

        def shown(*args):
            picker.show_devices(devices, *args)
            return picker.name.get_label()
        self.assertEqual(shown("a"), "This computer")
        self.assertEqual(shown("usb"), "Desk speaker")
        self.assertEqual(shown("", True), "Your phone")
        app.config["speaker"] = "usb"
        self.assertEqual(shown("a"), "Desk speaker")


if __name__ == "__main__":
    unittest.main()
