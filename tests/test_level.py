"""Telling whether a microphone is too loud, and the test in Preferences."""
import array
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.audio.level import (GOOD, LOUD, LOW, NOTHING, Listener, LevelWatch,  # noqa: E402
                                  at_limit, boost_for, decibels, judge, less, loudness, lower,
                                  without_hum)
from deskring.audio.pipewire import Device  # noqa: E402
from deskring.audio.recording import RATE  # noqa: E402
from deskring.audio.sound import boosted  # noqa: E402
from deskring.ui.callwindow import DevicePicker, plain_name  # noqa: E402
from gi.repository import Adw, Gtk  # noqa: E402


def voice(peak, seconds=1.0):
    """peak: above 32767 it is cut off, as in a microphone that is too loud."""
    return array.array("h", (max(-32768, min(32767, int(peak * math.sin(i / 9))))
                             for i in range(int(RATE * seconds))))


class LevelTest(unittest.TestCase):
    def test_judge(self):
        for peak, verdict in ((20000, GOOD), (1400, GOOD), (200, LOW),
                              (5, NOTHING), (0, NOTHING)):
            self.assertEqual(judge(voice(peak), voice(peak)), verdict, peak)
        self.assertEqual(judge(voice(60000, 6), voice(20000, 6)), LOUD)
        self.assertEqual(judge([], []), NOTHING)
        self.assertEqual((at_limit([]), at_limit([0, 32767, -32768, 5])), (0, .5))

    def test_pauses_do_not_count(self):
        self.assertAlmostEqual(loudness(voice(9000) + voice(0, 2)), loudness(voice(9000)), 0)

    def test_lowered_until_it_is_quiet_enough(self):
        self.assertEqual([lower(p) for p in (150, 100, 76, 75, 65, 25, 20)],
                         [65, 65, 65, 60, 50, 20, 20])

    def test_keys_do_not_count_as_a_distorted_voice(self):
        typing = (voice(60000, .1) + voice(9000, .4)) * 12  # two loud ones each second
        self.assertEqual(judge(typing, typing), GOOD)

    def test_boost(self):
        self.assertEqual(boost_for(-51, -37), 25)
        self.assertEqual(boost_for(-51, -20), 17)  # its loudest moment has to fit
        self.assertEqual((boost_for(-70, -60), boost_for(-20, -10), boost_for(-51, 0)), (30, 0, 0))
        self.assertEqual([boosted(d) for d in (0, 18, 25, 60)], [100, 200, 261, 1000])
        self.assertEqual([less(d) for d in (24, 11, 10)], [16, 3, 0])
        self.assertEqual(judge(voice(3000, 6), voice(20000, 6), 30), LOUD)

    def test_hum_is_left_out(self):
        hum = array.array("h", (int(3000 * math.sin(2 * math.pi * 10 * i / RATE)) + 500
                                for i in range(RATE)))
        first, state = without_hum(hum)
        self.assertLess(loudness(without_hum(hum, state)[0]), loudness(hum) - 30)
        self.assertGreater(loudness(without_hum(voice(9000))[0]), loudness(voice(9000)) - 3)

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
        self.assertEqual(self.look(2), GOOD)
        self.assertEqual(self.look(1), LOUD)
        self.sound = voice(9000)
        self.assertEqual(self.look(15), LOUD)  # it does not come and go with each word
        self.assertEqual(self.look(10), GOOD)

    def test_starts_anew_with_another_volume(self):
        self.look(5)
        self.assertEqual(self.look(1, 65), GOOD)
        self.assertEqual(len(self.made), 2)
        self.made[0].stop.assert_called_once()

    def test_only_during_the_conversation(self):
        self.assertEqual(self.look(9, talking=False), GOOD)
        self.assertEqual(self.watch.look("", None, True), GOOD)

    def test_a_quiet_voice(self):
        self.sound = voice(120, .6) + voice(1, .4)
        self.assertEqual(self.look(5), GOOD)
        self.assertEqual(self.look(6), LOW)
        self.assertAlmostEqual(self.watch.boost, boost_for(loudness(voice(120)), decibels(120)),
                               delta=3)
        self.now += 1
        self.assertEqual(self.watch.look("mic", 100, True, self.watch.boost), GOOD)

    def test_someone_who_only_listens_is_not_too_quiet(self):
        self.sound = voice(30)  # the noise of the room
        self.assertEqual(self.look(30), GOOD)
        self.sound = voice(9000)
        self.look(1)
        self.sound = voice(120, .6) + voice(1, .4)  # then moves away for a while
        self.assertEqual(self.look(20), GOOD)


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
