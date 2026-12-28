"""Where the echo canceller sits in a call, with made-up PipeWire objects."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.app import App  # noqa: E402
from deskring.audio.echo import CLEANED, MICROPHONE, SPEAKER, EchoCanceller, config  # noqa: E402
from deskring.audio.pipewire import read  # noqa: E402


def objects(cleaning):
    phone = {"api.bluez5.profile": "headset-audio-gateway"}
    nodes = {1: ("speaker", "Audio/Sink", {}), 2: ("mic", "Audio/Source", {}),
             3: ("voice", "Stream/Output/Audio", phone),
             4: ("ours", "Stream/Input/Audio", phone | {"target.object": "mic"})}
    links = [(3, 1), (2, 4)]
    if cleaning:
        nodes |= {5: (MICROPHONE, "Stream/Input/Audio", {}), 6: (CLEANED, "Audio/Source", {}),
                  7: (SPEAKER, "Stream/Input/Audio", {})}
        links = [(3, 1), (1, 7), (2, 5), (6, 4)]
    return [{"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {
                "node.name": name, "media.class": media, **props}}}
            for i, (name, media, props) in nodes.items()] + [
        {"id": 100 + i, "type": "PipeWire:Interface:Link", "info": {
            "output-node-id": a, "input-node-id": b}} for i, (a, b) in enumerate(links)]


class EchoTest(unittest.TestCase):
    def follow(self, cleaning, **chosen):
        """Returns what the app routes where."""
        self.app = mock.Mock(
            testing=False, routed={}, recorded=None,
            config={"speaker": "", "microphone": "", "echo-cancel": True, "boost": {}} | chosen)
        with mock.patch("deskring.audio.pipewire.dump", lambda: objects(cleaning)), \
                mock.patch("deskring.audio.pipewire.route", return_value=True):
            App._follow_audio(self.app)
        return self.app.routed

    def test_the_real_microphone_is_shown_and_muted(self):
        for cleaning in (False, True):
            audio = read(objects(cleaning))
            self.assertEqual([m.name for m in audio.microphones], ["mic"])
            self.assertEqual((audio.microphones_in_use, audio.speakers_in_use), ([2], [1]))
            self.assertEqual((audio.default_microphone, audio.speaker_name),
                             ("mic", "speaker"))

    def test_calls_get_the_cleaned_microphone_once_it_is_there(self):
        self.assertEqual(self.follow(False), {4: "mic"})
        self.app.echo.ensure.assert_called_once_with("mic", "speaker", mock.ANY)
        self.assertEqual(self.follow(True), {5: "mic", 7: "speaker", 4: CLEANED})
        self.assertEqual(self.follow(True, microphone="gone")[5], "mic")

    def test_switched_off(self):
        self.assertEqual(self.follow(True, **{"echo-cancel": False}), {4: "mic"})
        self.app.echo.stop.assert_called_once()

    def test_process(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch("deskring.audio.echo.GLib.get_user_runtime_dir", lambda: folder), \
                mock.patch("deskring.audio.echo.subprocess.Popen") as start:
            start.return_value.poll.return_value = None
            echo = EchoCanceller()
            self.assertTrue(echo.ensure("mic", "speaker") and echo.ensure("mic", "speaker"))
            self.assertEqual(start.call_count, 1)
            start.return_value.poll.return_value = 1  # it keeps crashing
            self.assertEqual([echo.ensure("mic", "speaker") for _ in range(4)],
                             [True, True, False, False])
            echo.stop()
            self.assertTrue(echo.ensure("mic", "speaker"))  # the next call

    def test_config_names_the_devices(self):
        self.assertIn('"target.object": "mic"', config("mic", "speaker"))
        self.assertNotIn("target.object", config("", ""))
        self.assertEqual([c.count("node.linger") for c in (
            config("mic", "speaker"), config("mic", "speaker", False), config("", ""))],
            [1, 0, 0])


if __name__ == "__main__":
    unittest.main()
