"""The choice of ringtone and message sound, and the user's own files."""
import array
import math
import os
import pathlib
import tempfile
import unittest
import wave
from unittest import mock

from deskring.audio import sounds
from deskring.audio.sound import Sound


class SoundsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        patch = mock.patch("deskring.audio.sounds.GLib.get_user_data_dir", lambda: folder.name)
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, seconds, loudness=8000, rate=22050, name="my tune #1.wav"):
        file = self.folder / name
        with wave.open(str(file), "wb") as f:
            f.setparams((1, 2, rate, 0, "NONE", ""))
            f.writeframes(array.array("h", [int(loudness * math.sin(i / 9))
                                            for i in range(int(seconds * rate))]).tobytes())
        return file

    def length(self, kind):
        with wave.open(sounds.own_path(kind)) as f:
            return f.getnframes() / f.getframerate()

    def test_every_choice_has_a_file(self):
        for kind, choices in sounds.CHOICES.items():
            for _label, key in choices:
                path = sounds.path(kind, key)
                self.assertTrue(path is None if key == "none" else os.path.exists(path), key)

    def test_the_files_of_deskring_can_be_played(self):
        for kind, key in (("ringtone", "bells"), ("message-sound", "drop")):
            sounds.keep(kind, pathlib.Path(sounds.path(kind, key)).as_uri())
            self.assertGreater(self.length(kind), .2)

    def test_an_own_file_is_copied(self):
        file = self.file(2)
        sounds.keep("ringtone", file.as_uri())
        file.unlink()
        self.assertEqual(sounds.path("ringtone", "own"), sounds.own_path("ringtone"))
        self.assertAlmostEqual(self.length("ringtone"), 2, delta=.05)
        self.assertEqual(os.listdir(os.path.dirname(sounds.own_path("ringtone"))),
                         ["ringtone.wav"])

    def test_a_long_one_is_cut(self):
        file = self.file(40)
        sounds.keep("ringtone", file.as_uri())
        sounds.keep("message-sound", file.as_uri())
        self.assertEqual((self.length("ringtone"), self.length("message-sound")), (30, 10))

    def test_what_cannot_be_heard_is_refused_and_the_old_one_stays(self):
        sounds.keep("ringtone", self.file(1).as_uri())
        text = self.folder / "text.mp3"
        text.write_text("not a sound " * 500)
        for uri in (text.as_uri(), (self.folder / "gone.mp3").as_uri(),
                    self.file(1, loudness=0, name="silent.wav").as_uri()):
            with self.assertRaises(ValueError, msg=uri):
                sounds.keep("ringtone", uri)
        self.assertAlmostEqual(self.length("ringtone"), 1, delta=.05)

    def test_without_the_own_file_the_first_choice_plays(self):
        self.assertEqual(sounds.path("ringtone", "own"), sounds.SYSTEM)
        self.assertEqual(sounds.path("ringtone", "unknown"), sounds.SYSTEM)
        sounds.keep("ringtone", self.file(1).as_uri())
        sounds.forget()
        self.assertEqual(sounds.path("ringtone", "own"), sounds.SYSTEM)


class PlayTest(unittest.TestCase):
    def setUp(self):
        self.sound, self.players = Sound(), []

        def run(*argv):
            self.players.append(mock.Mock(argv=argv))
            return self.players[-1]
        self.sound._run = run

    def test_a_call_ends_a_message_sound_and_none_begins_while_it_rings(self):
        self.assertTrue(self.sound.play("/a"))
        self.sound.ring("/b")
        self.players[0].force_exit.assert_called_once()
        self.assertEqual(self.players[1].argv, ("pw-play", "/b"))
        self.assertFalse(self.sound.play("/a"))
        self.assertEqual(len(self.players), 2)

    def test_nothing_to_play(self):
        self.assertFalse(self.sound.play(None))
        self.assertFalse(Sound(enabled=False).play("/a"))
        self.assertEqual(self.players, [])


if __name__ == "__main__":
    unittest.main()
