"""Keeps the other person from hearing themselves.

Their voice comes out of the speakers and into the microphone. PipeWire's echo canceller
(WebRTC, as in web browsers) hears what the speakers play and takes it out. It runs only
during calls, as a process of its own, and offers a cleaned microphone that the call uses."""
import json
import os
import subprocess

from gi.repository import GLib

# The names of its PipeWire nodes.
CLEANED = "deskring-echo-cleaned"
MICROPHONE = "deskring-echo-microphone"
SPEAKER = "deskring-echo-speaker"

CONFIG = """context.spa-libs = {
  audio.convert.* = audioconvert/libspa-audioconvert
  support.* = support/libspa-support
}
context.modules = [
  { name = libpipewire-module-rt args = { nice.level = -11 } flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native }
  { name = libpipewire-module-client-node }
  { name = libpipewire-module-adapter }
  { name = libpipewire-module-echo-cancel
    args = {
      monitor.mode = true
      audio.rate = 48000
      audio.channels = 1
      audio.position = [ MONO ]
      library.name = aec/libspa-aec-webrtc
      capture.props = %s
      sink.props = %s
      source.props = %s
    }
  }
]
"""


def config(microphone, speaker, wait=True):
    """The devices are only where it starts; pipewire.route moves it like any stream.
    wait: if the microphone is unplugged, take no other until then, see MICROPHONE_RULE."""
    def stream(name, target, **more):
        props = {"node.name": name, "node.description": "Deskring echo cancellation", **more}
        return json.dumps(props | ({"target.object": target} if target else {}))
    return CONFIG % (stream(MICROPHONE, microphone, **(
        {"node.dont-fallback": True, "node.linger": True} if wait and microphone else {})), stream(SPEAKER, speaker), json.dumps({
        "node.name": CLEANED, "node.description": "Deskring echo cancellation",
        "media.class": "Audio/Source", "priority.session": 0, "priority.driver": 0}))


class EchoCanceller:
    TRIES = 3

    def __init__(self):
        self._process = None
        self._tries = 0

    def ensure(self, microphone, speaker, wait=True):
        """Starts it unless it runs, and returns whether it does. After a few failures in
        one call it stays off."""
        if self._process and self._process.poll() is None:
            return True
        if self._tries >= self.TRIES:
            return False
        self._tries += 1
        path = os.path.join(GLib.get_user_runtime_dir(), "deskring", "echo.conf")
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            with open(path, "w") as f:
                f.write(config(microphone, speaker, wait))
            # setpriv: it must not outlive the app.
            self._process = subprocess.Popen(
                ["setpriv", "--pdeathsig", "TERM", "pipewire", "-c", path],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        except OSError:
            self._process = None
        return bool(self._process)

    def stop(self):
        self._tries = 0
        if self._process:
            self._process.terminate()
            try:
                self._process.wait(2)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            self._process = None
