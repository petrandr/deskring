"""Recording, with made-up sound instead of PipeWire's."""
import array
from datetime import datetime
import math
import os
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib  # noqa: E402

# App reads its settings, and moves PhoneDesk's: never the real ones.
_home = tempfile.TemporaryDirectory()
os.environ.update(XDG_CONFIG_HOME=_home.name + "/config", XDG_DATA_HOME=_home.name + "/data")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.app import App  # noqa: E402
from deskring.audio.pipewire import recording_links  # noqa: E402
from deskring.audio.recording import RATE, Mixer, Recorder, Recordings, gst  # noqa: E402
from deskring.phone.tracker import Call  # noqa: E402

# Writes a tone as pw-record would, in real time.
TONE = """import array, math, sys, time
note, start, i = int(sys.argv[1]), time.monotonic(), 0
while True:
    s = [int(8000 * math.sin(2 * math.pi * note * (i + n) / 16000)) for n in range(1024)]
    sys.stdout.buffer.write(array.array("h", [v for v in s for _ in "lr"]).tobytes())
    sys.stdout.buffer.flush()
    i += 1024
    time.sleep(max(0, start + i / 16000 - time.monotonic()))
"""


def tone(side):
    return [sys.executable, "-c", TONE, "440" if side == "voice" else "1000"]


def strength(samples, note):
    turn = [2 * math.pi * note * i / RATE for i in range(len(samples))]
    return 2 / len(samples) * math.hypot(sum(s * math.cos(t) for s, t in zip(samples, turn)),
                                         sum(s * math.sin(t) for s, t in zip(samples, turn)))


def decode(path):
    Gst = gst()
    pipeline = Gst.parse_launch(
        "filesrc name=in ! oggdemux ! opusdec ! audioconvert ! audioresample ! "
        f"audio/x-raw,format=S16LE,rate={RATE},channels=1 ! filesink name=out")
    pipeline.get_by_name("in").set_property("location", path)
    pipeline.get_by_name("out").set_property("location", path + ".raw")
    pipeline.set_state(Gst.State.PLAYING)
    end = pipeline.get_bus().timed_pop_filtered(
        10 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipeline.set_state(Gst.State.NULL)
    assert end and end.type == Gst.MessageType.EOS, "not playable"
    with open(path + ".raw", "rb") as f:
        return array.array("h", f.read())


def run(seconds):
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


class MixerTest(unittest.TestCase):
    @staticmethod
    def sound(seconds, value):
        return array.array("h", [value]) * int(2 * RATE * seconds)

    def test_sides_stay_on_the_clock(self):
        mixer = Mixer(100)
        mixer.add("voice", self.sound(1, 1000), 101)
        mixer.add("microphone", self.sound(0.5, 30), 101)  # began half a second later
        out = mixer.take(101, 0)
        self.assertEqual((len(out), out[0], out[-1]), (RATE, 1000, 1030))
        # Nothing for a second, then the voice again.
        mixer.add("voice", self.sound(0.5, 7), 102.5)
        out = mixer.take(102.5, 0)
        self.assertEqual((len(out), out[RATE - 1], out[RATE]), (RATE * 3 // 2, 0, 7))

    def test_loud_sides_do_not_wrap_around(self):
        mixer = Mixer(0)
        for side in ("voice", "microphone"):
            mixer.add(side, self.sound(1, 30000), 1)
        self.assertEqual(set(mixer.take(1, 0)), {32767})

    def test_late_sound_is_waited_for_and_a_flood_is_cut(self):
        mixer = Mixer(0)
        self.assertEqual(len(mixer.take(1, 0.6)), int(RATE * 0.4))
        mixer.add("voice", self.sound(9, 5), 1)
        self.assertEqual(len(mixer.waiting["voice"]), RATE - int(RATE * 0.4))


class LinksTest(unittest.TestCase):
    def objects(self, *links):
        def item(i, kind, **info):
            return {"id": i, "type": "PipeWire:Interface:" + kind, "info": info}

        def node(i, name, media, **props):
            return item(i, "Node", props={"node.name": name, "media.class": media, **props})

        def port(i, owner, direction, **props):
            return item(i, "Port", direction=direction, props={"node.id": owner, **props})

        def phone(address):
            return {"api.bluez5.profile": "headset-audio-gateway",
                    "api.bluez5.address": address}
        return [node(1, "in", "Stream/Output/Audio", **phone("AA")), port(11, 1, "output"),
                node(2, "out", "Stream/Input/Audio", **phone("AA")), port(21, 2, "input"),
                port(22, 2, "output", **{"port.monitor": True}),
                node(3, "mic", "Audio/Source"), port(31, 3, "output"), port(32, 3, "output"),
                node(4, "v", "Stream/Input/Audio"), port(41, 4, "input"), port(42, 4, "input"),
                node(5, "m", "Stream/Input/Audio"), port(51, 5, "input"), port(52, 5, "input"),
                node(6, "other", "Stream/Output/Audio", **phone("BB")), port(5, 6, "output"),
                node(7, "music", "Stream/Output/Audio"), port(71, 7, "output"),
                port(35, 8, "output", **{"port.monitor": True}),  # a virtual microphone's
                *(item(i, "Link", **{"output-port-id": a, "input-port-id": b})
                  for i, a, b in links)]

    def links(self, *links, address="aa"):
        return recording_links(self.objects(*links), "v", "m", address)

    def test_both_sides_of_the_right_phone(self):
        self.assertEqual(self.links((90, 31, 21), (91, 32, 21)),
                         ([(11, 41), (11, 42), (31, 51), (32, 52)], []))
        self.assertEqual(self.links(address="BB")[0], [(5, 41), (5, 42)])

    def test_nothing_to_do_once_linked(self):
        self.assertEqual(self.links((90, 31, 21), (91, 11, 41), (92, 11, 42), (93, 31, 51),
                                    (94, 31, 52)), ([], []))

    def test_follows_the_microphone_of_the_call(self):
        self.assertEqual(self.links((90, 35, 21), (91, 11, 41), (92, 11, 42), (93, 31, 51),
                                    (94, 31, 52)), ([(35, 51), (35, 52)], [93, 94]))


class RecordingsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.join(folder.name, "recordings")
        self.all = Recordings(self.folder)

    def add(self, name, day, seconds=None):
        recording = self.all.new(name, "99123456", datetime(2026, 12, day, 10, 0, 0))
        with open(recording.path, "w"):
            pass
        os.utime(recording.path, (recording.when.timestamp() + 42,) * 2)
        if seconds is not None:
            self.all.finish(recording, seconds)
        return recording

    def test_list_delete_and_clear(self):
        self.assertEqual(self.all.all(), [])
        self.add("Anna", 20, 65)
        second = self.add("Όλγα", 22, 5)
        self.add("Same second", 22)  # and never completed: the length is the file's
        self.assertEqual([(r.name, r.seconds) for r in self.all.all()],
                         [("Όλγα", 5), ("Same second", 42), ("Anna", 65)])
        self.assertEqual(os.stat(self.folder).st_mode & 0o777, 0o700)
        for file in os.listdir(self.folder):
            if file.endswith(".json"):
                self.assertEqual(os.stat(os.path.join(self.folder, file)).st_mode & 0o777, 0o600)
        self.all.delete(second)
        self.assertEqual([r.name for r in self.all.all()], ["Same second", "Anna"])
        self.all.clear()
        self.assertFalse(os.path.exists(self.folder))
        self.all.clear()

    def test_a_file_without_its_notes_is_still_listed(self):
        os.unlink(self.add("Anna", 20, 65).notes)
        self.assertEqual([(r.name, r.seconds) for r in self.all.all()], [("Unknown", 42)])


class CallRecordingTest(unittest.TestCase):
    """The app's rules, without its windows."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = app = App()
        app.testing = True
        app.telephony = SimpleNamespace(calls=[], gateways={})
        app.book = mock.Mock(**{"name_for.return_value": "Anna"})
        app.window, app.call_window = mock.Mock(), mock.Mock()
        app.tell, app._show_status = mock.Mock(), mock.Mock()
        app.recordings = Recordings(folder.name)
        app.recorder = Recorder(tone)
        app.recorded = app.recorded_call = None
        app.config["recording"] = True
        self.addCleanup(app.recorder.stop)

    def calls(self, *calls, events=()):
        self.app.telephony.calls = [Call(p, "/ag1", "1", "", s) for p, s in calls]
        self.app._follow_recorded_call(events)

    def test_off_until_allowed(self):
        self.app.config["recording"] = False
        self.calls(("/ag1/call1", "active"))
        self.app.start_recording(self.app.telephony.calls[0])
        self.assertIsNone(self.app.recorded)

    def record(self):
        self.calls(("/ag1/call1", "active"))
        self.app.start_recording(self.app.telephony.calls[0])
        self.assertTrue(self.app.recorder.recording)

    def test_only_an_answered_call(self):
        self.app.start_recording(Call("/ag1/call1", "/ag1", "1", "", "alerting"))
        self.assertIsNone(self.app.recorded)
        self.assertEqual(os.listdir(self.app.recordings.folder), [])

    def test_hold_pauses_and_the_end_saves(self):
        self.record()
        self.calls(("/ag1/call1", "held"), ("/ag1/call2", "active"))
        self.assertTrue(self.app.recorder.paused)
        self.calls(("/ag1/call1", "active"))
        self.assertFalse(self.app.recorder.paused)
        run(1.2)
        self.calls(("/ag1/call2", "active"))
        self.assertFalse(self.app.recorder.recording or self.app.recorded)
        saved, = self.app.recordings.all()
        self.assertEqual((saved.name, saved.number, saved.seconds), ("Anna", "1", 1))
        self.assertGreater(len(decode(saved.path)), RATE // 2)
        self.app.tell.assert_called_once_with("Recording saved")

    def test_a_new_call_on_the_same_path_is_not_recorded(self):
        self.record()
        self.calls(("/ag1/call1", "active"),
                   events=[("ended", Call("/ag1/call1", "/ag1", "1", "", "active"))])
        self.assertFalse(self.app.recorder.recording)

    def test_failure_keeps_what_there_is(self):
        self.record()
        self.app.recorder.connect("failed", self.app._recorder_failed)
        for process in self.app.recorder._processes.values():
            process.kill()
        run(0.5)
        self.assertIsNone(self.app.recorded)
        self.assertEqual(len(self.app.recordings.all()), 1)


if __name__ == "__main__":
    unittest.main()
