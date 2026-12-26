"""What a problem report says about calls, with made-up PipeWire objects and sound."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring import report  # noqa: E402
from deskring.audio.pipewire import read  # noqa: E402
from deskring.report import MICROPHONE, VOICE, Reporter, clean, compose  # noqa: E402
from deskring.phone.tracker import Call  # noqa: E402

PHONE = {"api.bluez5.profile": "headset-audio-gateway", "api.bluez5.codec": "msbc"}


def objects(voice=True, linked=True, muted=False, volume=0.064, speaker="Built-in Audio"):
    nodes = {1: ("speaker", "Audio/Sink", {"node.description": speaker}),
             2: ("mic", "Audio/Source", {"node.description": "Webcam"})}
    links = []
    if voice:
        nodes |= {3: ("voice", "Stream/Output/Audio", PHONE),
                  4: ("ours", "Stream/Input/Audio", PHONE)}
        links = [(3, 1)] * linked + [(2, 4)]
    return [{"id": i, "type": "PipeWire:Interface:Node", "info": {
                "state": "running",
                "params": {"Props": [{"channelVolumes": [volume if i == 1 else 1.0],
                                      "mute": muted and i == 1}]},
                "props": {"node.name": name, "media.class": media, **props}}}
            for i, (name, media, props) in nodes.items()] + [
        {"id": 100 + i, "type": "PipeWire:Interface:Link", "info": {
            "output-node-id": a, "input-node-id": b}} for i, (a, b) in enumerate(links)]


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.report = Reporter(clock=lambda: self.now, link=False)
        self.peaks = {VOICE: 9000, MICROPHONE: 9000}
        self.meter = self.report._meter = mock.Mock(running=False)
        self.meter.read.side_effect = lambda: self.peaks

    def call(self, *looks, seconds=5, state="active"):
        """A call that stays seconds in each of the looks. Returns what is said about it."""
        for found in looks:
            for _ in range(seconds):
                self.report.look(found, read(found), [Call("/1", "/", "+35799123456", "Anna",
                                                           state)], True)
                self.now += 1
        self.report.end()
        return self.report.calls[-1].text()

    def test_a_good_call(self):
        text = self.call(objects())
        self.assertIn("other person's voice went through this computer (loudest 27.5%)", text)
        self.assertIn("voice at this computer went through", text)
        self.assertIn("Speaker: Built-in Audio (running, volume 40%)", text)
        self.assertIn("Sound from the phone: codec msbc, running", text)
        self.assertNotIn("MUTED", text)
        self.assertNotIn("Anna", text)
        self.assertNotIn("99123456", text)
        self.assertEqual(text.count("Speaker:"), 1)  # only changes are told

    def test_the_phone_keeps_the_sound(self):
        self.peaks = {}
        text = self.call(objects(voice=False))
        self.assertEqual(text.count("NEVER went through this computer"), 2)
        self.assertIn("Sound from the phone: NOT on this computer", text)

    def test_silence(self):
        self.peaks = {VOICE: 12, MICROPHONE: 9000}
        text = self.call(objects())
        self.assertIn("other person's voice had a link to this computer, but it carried ONLY "
                      "SILENCE", text)
        self.assertNotIn("voice at this computer had", text)

    def test_what_could_not_be_measured_is_not_called_silence(self):
        self.peaks = {}
        text = self.call(objects())
        self.assertEqual(text.count("could not be measured"), 2)
        self.assertNotIn("SILENCE", text)

    def test_muted_or_no_speaker(self):
        self.assertIn("MUTED for 4 s", self.call(objects(muted=True)))
        self.assertIn("MUTED for 4 s", self.call(objects(volume=0)))
        text = self.call(objects(linked=False))
        self.assertIn("NO SPEAKER for 4 s", text)
        self.assertIn("Speaker: NONE", text)

    def test_changes_during_the_call(self):
        text = self.call(objects(voice=False), objects())
        self.assertIn("   5 s  Sound from the phone: codec msbc", text)

    def test_only_conversations_are_listened_to_and_no_longer_than_needed(self):
        text = self.call(objects(), state="incoming")
        self.meter.start.assert_not_called()
        self.assertNotIn("voice", text)
        self.call(objects(), seconds=20)
        self.assertLess(self.meter.start.call_count, 6)
        self.assertGreater(self.meter.stop.call_count, 10)

    def test_where_the_call_was_started(self):
        self.report.note("Started in Deskring")
        self.now += 2
        self.assertIn("0 s  Started in Deskring", self.call(objects()))
        self.assertNotIn("Started", self.call(objects()))
        self.report.note("Started in Deskring")  # it never became a call
        self.now += 60
        self.assertNotIn("Started", self.call(objects()))

    def test_only_the_last_calls_are_kept(self):
        for _ in range(8):
            self.call(objects(), seconds=1)
        self.assertEqual(len(self.report.calls), report.KEPT)
        self.report.clear()
        self.assertFalse(self.report.calls)

    def test_nothing_private(self):
        words = ["elsa-laptop", "elsa", "Al"]
        self.assertEqual(
            clean('Elsa on elsa-laptop: +CLIP: "+35799123456",145 dev_AA_BB_CC_DD_EE_FF '
                  "aa:bb:cc:dd:ee:ff to +357 99 123456, Also", words),
            '[name] on [name]: +CLIP: "[text]",145 dev_[address] [address] to [number], Also')
        self.call(objects(speaker="Elsa Speaker"))
        text = compose("Ubuntu", self.report.calls, "nothing", words)
        self.assertIn("[name] Speaker", text)
        self.assertIn(f"{self.report.calls[0].began:%Y-%m-%d %H:%M}", text)
        self.assertIn("None since", compose("", [], ""))

    def test_log(self):
        lines = ["Dec 24 bluetoothd[1]: Endpoint registered: sender=:1.89",
                 "Dec 24 kernel: usb 1-1: new device", "Dec 24 kernel: Bluetooth: hci0: SCO bad"]
        with mock.patch("deskring.report._run", return_value="\n".join(lines)):
            self.assertEqual(report.logs().count("SCO bad"), 3)
            self.assertNotIn("Endpoint", report.logs())
            self.assertNotIn("usb", report.logs())


class VersionTest(unittest.TestCase):
    def version(self, folder, **answers):
        report.app_version.cache_clear()
        self.addCleanup(report.app_version.cache_clear)
        with mock.patch("deskring.report._run", side_effect=lambda *command: next(
                (text for word, text in answers.items() if word in command), "")):
            return report.app_version(folder)

    def test_from_a_package(self):
        self.assertEqual(self.version("/nonexistent", **{"dpkg-query": "0.1.1"}), "0.1.1")
        self.assertEqual(self.version("/nonexistent", rpm="0.1.1-1"), "0.1.1-1")
        self.assertEqual(self.version("/nonexistent"), "unknown")

    def test_from_the_source(self):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(folder + "/.git")
            self.assertEqual(self.version(folder, log="db53da8"), "from source, db53da8")
            self.assertEqual(self.version(folder, log="db53da8", status=" M a.py"),
                             "from source, db53da8 with changes")

    def test_it_is_the_one_that_was_started(self):
        self.version("/nonexistent", **{"dpkg-query": "0.1.1"})
        with mock.patch("deskring.report._run", return_value="0.1.2"):
            self.assertEqual(report.app_version("/nonexistent"), "0.1.1")


class MeterTest(unittest.TestCase):
    def test_loudness(self):
        loud = {VOICE: r"\000\020\000\360", MICROPHONE: r"\000\000"}
        meter = report.Meter(lambda side: ["sh", "-c", f"printf '{loud[side]}'; sleep 9"])
        meter.start()
        found, until = {}, time.monotonic() + 5
        while len(found) < 2 and time.monotonic() < until:
            found |= meter.read()
            time.sleep(0.02)
        meter.stop()
        self.assertEqual(found, {VOICE: 4096, MICROPHONE: 0})
        self.assertFalse(meter.running)

    def test_without_the_tool(self):
        meter = report.Meter(lambda side: ["/nonexistent"])
        meter.start()
        self.assertFalse(meter.running)
        self.assertEqual(meter.read(), {})


if __name__ == "__main__":
    unittest.main()
