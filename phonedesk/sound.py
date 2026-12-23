"""Ringtone and microphone mute on this computer."""
import subprocess

from gi.repository import Gio, GLib

from .pipewire import dump, read

RINGTONE = "/usr/share/sounds/freedesktop/stereo/phone-incoming-call.oga"


def is_silent(wpctl_volume):
    """Whether "Volume: 0.40 [MUTED]" means that nothing would be heard."""
    words = wpctl_volume.split()
    return "[MUTED]" in words or words[1:2] == ["0.00"]


class Sound:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.muted = False
        self._muted_mics = []
        self._ringing = False
        self._player = None

    def _run(self, *argv):
        return Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_SILENCE
                                  | Gio.SubprocessFlags.STDERR_SILENCE)

    def ring(self):
        if self._ringing or not self.enabled:
            return
        self._ringing = True
        self._play()

    def _play(self):
        if not self._ringing or self._player:
            return GLib.SOURCE_REMOVE
        try:
            self._player = self._run("pw-play", RINGTONE)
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
