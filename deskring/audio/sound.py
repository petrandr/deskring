"""Ringtone and microphone mute on this computer."""
import array
import math
import os
import subprocess
import wave

from gi.repository import Gio, GLib

from .pipewire import dump, read

RATE, TONE_SECONDS, FADE_SECONDS, LOUDNESS = 48000, 0.13, 0.008, 0.11
# Every key of a phone is two notes: one for its row and one for its column.
TONES = {key: (row, column) for row, keys in ((697, "123"), (770, "456"), (852, "789"),
                                              (941, "*0#"))
         for column, key in zip((1209, 1336, 1477), keys)}


def tone(key):
    """The sound of a key, as 16-bit samples."""
    count = int(RATE * TONE_SECONDS)

    def sample(i):
        edge = min(1, i / (RATE * FADE_SECONDS), (count - i) / (RATE * FADE_SECONDS))
        return round(32767 * LOUDNESS * edge * sum(
            math.sin(2 * math.pi * note * i / RATE) for note in TONES[key]))
    return array.array("h", map(sample, range(count)))


def is_silent(wpctl_volume):
    """Whether "Volume: 0.40 [MUTED]" means that nothing would be heard."""
    words = wpctl_volume.split()
    return "[MUTED]" in words or words[1:2] == ["0.00"]


def boosted(decibels):
    """The volume in percent that adds this."""
    return round(100 * 10 ** (decibels / 60))


class Sound:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.muted = False
        self._muted_mics = []
        self._ringing = False
        self._player = None
        self._once = None  # plays a sound that is not repeated

    def _run(self, *argv):
        return Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_SILENCE
                                  | Gio.SubprocessFlags.STDERR_SILENCE)

    def key(self, key):
        """Plays the sound of a keypad key."""
        key = "0" if key == "+" else key
        if not self.enabled or key not in TONES:
            return
        folder = os.path.join(GLib.get_user_runtime_dir(), "deskring")
        path = os.path.join(folder, f"key{list(TONES).index(key)}.wav")
        try:
            if not os.path.exists(path):
                os.makedirs(folder, mode=0o700, exist_ok=True)
                with wave.open(path + ".tmp", "wb") as f:
                    f.setparams((1, 2, RATE, 0, "NONE", ""))
                    f.writeframes(tone(key).tobytes())
                os.replace(path + ".tmp", path)
            self._run("pw-play", "--latency=20ms", path)
        except (OSError, GLib.Error):
            pass  # typing works without it

    def play(self, path, on_end=lambda: None):
        """Plays a file once, instead of one that still plays. Returns whether it began."""
        self.stop_playing()
        if not self.enabled or not path or self._ringing:
            return False
        try:
            player = self._once = self._run("pw-play", path)
        except GLib.Error:
            return False

        def finished(player, result):
            player.wait_finish(result)
            if self._once is player:
                self._once = None
            on_end()
        player.wait_async(None, finished)
        return True

    def stop_playing(self):
        if self._once:
            self._once.force_exit()
            self._once = None

    def ring(self, path):
        if self._ringing or not self.enabled:
            return
        self.stop_playing()
        self._ringing = True
        self._ringtone = path
        self._play()

    def _play(self):
        if not self._ringing or self._player:
            return GLib.SOURCE_REMOVE
        try:
            self._player = self._run("pw-play", self._ringtone)
        except GLib.Error:
            return GLib.SOURCE_REMOVE

        def finished(player, result):
            player.wait_finish(result)
            self._player = None
            if self._ringing:
                GLib.timeout_add(700, self._play)
        self._player.wait_async(None, finished)
        return GLib.SOURCE_REMOVE

    def stop(self):
        self._ringing = False
        if self._player:
            self._player.force_exit()

    def if_silent(self, speaker, callback):
        """Calls back when a speaker, given by id, is muted or at zero."""
        if not self.enabled:
            return

        def done(process, result):
            _ok, text, _err = process.communicate_utf8_finish(result)
            if is_silent(text or ""):
                callback()
        try:
            Gio.Subprocess.new(["wpctl", "get-volume", str(speaker)],
                               Gio.SubprocessFlags.STDOUT_PIPE
                               ).communicate_utf8_async(None, None, done)
        except GLib.Error:
            pass

    def _set_mute(self, mics, muted):
        try:
            return not any([subprocess.run(
                ["wpctl", "set-mute", str(mic), "1" if muted else "0"],
                timeout=5).returncode for mic in mics])
        except (OSError, subprocess.TimeoutExpired):
            return False

    def unmute(self, nodes):
        """What was muted elsewhere, as with a key of the keyboard."""
        return self._set_mute(nodes, False)

    def set_volume(self, node, percent):
        """Returns whether that worked."""
        try:
            return self.enabled and subprocess.run(
                ["wpctl", "set-volume", str(node), f"{percent}%"], timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def set_boost(self, node, decibels):
        """Of the echo canceller's microphone, so only calls get it. PipeWire's volumes are
        cubic: 200% is 18 dB."""
        return self.set_volume(node, boosted(decibels))

    def set_muted(self, muted):
        """Mutes the microphone the call is using. Returns whether that worked."""
        if muted == self.muted:
            return True
        if self.enabled:
            if muted:
                mics = read(dump()).microphones_in_use
                if not mics or not self._set_mute(mics, True):
                    return False
                self._muted_mics = mics
            else:
                self._set_mute(self._muted_mics, False)  # one may have been unplugged
                self._muted_mics = []
        self.muted = muted
        return True

    def keep_muted(self, mics):
        """Mutes microphones the call moved to by itself, as when one is unplugged."""
        new = [m for m in mics if m not in self._muted_mics]
        if self.muted and self.enabled and new and self._set_mute(new, True):
            self._muted_mics += new
