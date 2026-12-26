"""The recorder itself, in real time. Apart from the other tests to run beside them."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_recording import RATE, decode, run, strength, tone  # noqa: E402
from deskring.audio.recording import Recorder  # noqa: E402


class RecorderTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a.ogg")
        self.events = []

    def recorder(self, capture=tone):
        recorder = Recorder(capture)
        for name in ("failed", "quiet"):
            recorder.connect(name, lambda _r, text, n=name: self.events.append((n, text)))
        self.addCleanup(recorder.stop)
        return recorder

    def test_both_sides_pause_and_a_playable_file(self):
        recorder = self.recorder()
        recorder.start(self.path)
        run(1.5)
        recorder.pause(True)
        run(1)
        recorder.pause(False)
        run(1)
        self.assertEqual(recorder.seconds, 3)
        processes = list(recorder._processes.values())
        recorder.stop()
        self.assertTrue(all(p.returncode is not None for p in processes))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        sound = decode(self.path)
        self.assertAlmostEqual(len(sound) / RATE, 3.5, delta=0.3)
        for at, there in ((0.9, True), (1.9, False), (3, True)):
            part = sound[int(at * RATE):int((at + 0.2) * RATE)]
            for note in (440, 1000):
                self.assertEqual(strength(part, note) > 4000, there, (at, note))
        self.assertEqual(self.events, [])

    def test_playable_even_if_the_app_is_killed(self):
        code = ("import sys; sys.path[:0] = sys.argv[1:3]\n"
                "from test_recording import *\n"
                "Recorder(tone).start(sys.argv[3]); run(9)")
        here = os.path.dirname(os.path.abspath(__file__))
        app = subprocess.Popen([sys.executable, "-W", "ignore", "-c", code,
                                os.path.dirname(here), here, self.path])
        try:
            deadline = time.monotonic() + 8
            while not (os.path.exists(self.path) and os.path.getsize(self.path) > 3000):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.1)
        finally:
            app.kill()
            app.wait()
        self.assertGreater(len(decode(self.path)), RATE)

    def test_capture_that_dies_or_cannot_start(self):
        self.recorder(lambda _side: ["true"]).start(self.path)
        run(0.5)
        self.assertEqual([e[0] for e in self.events], ["failed"])
        with self.assertRaises(OSError):
            self.recorder(lambda _side: ["/no/such/program"]).start(self.path + "2")
        self.assertFalse(os.path.exists(self.path + "2"))

    def test_says_once_when_a_side_is_missing(self):
        with mock.patch("deskring.audio.recording.QUIET_SECONDS", 0.5):
            self.recorder(lambda side: tone(side) if side == "voice"
                          else ["sleep", "9"]).start(self.path)
            run(1.5)
        self.assertEqual(self.events, [("quiet", "microphone")])


if __name__ == "__main__":
    unittest.main()
