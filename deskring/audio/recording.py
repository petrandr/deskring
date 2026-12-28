"""Records a call: the other person and the microphone, mixed into one Ogg Opus file.

Each side is captured by a pw-record of its own that asks for no latency and is linked to
the ports the call uses (see pipewire.recording_links), so the call's own streams are left
alone. The sides start, stop and move independently; Mixer puts them on one clock."""
import array
from dataclasses import dataclass
from datetime import datetime
import fcntl
import json
import os
import subprocess
import time

from gi.repository import GLib, GObject

from .pipewire import version

RATE = 16000  # what a hands-free call carries at best
FRAME = 4     # two 16-bit channels
POLL_MS = 200
DELAY = 0.6   # how far the file runs behind, for sound that arrives late
SLACK = 0.25  # a smaller difference between a side and the clock is left alone
QUIET_SECONDS = 4
SIDES = ("voice", "microphone")
PIPE_BYTES = 1 << 20  # some 16 seconds, should the app be busy

# Unbuffered, so that a crash costs the last second and not the last half minute.
PIPELINE = ("appsrc name=in format=time caps=audio/x-raw,format=S16LE,rate=%d,channels=1,"
            "layout=interleaved ! audioconvert ! opusenc audio-type=voice bitrate=32000 ! "
            "oggmux ! filesink name=out buffer-mode=unbuffered" % RATE)


def node_name(side):
    return f"deskring-recorder-{side}"


def capture(name, target, channels=2):
    """Records target, a node's name, or nothing until it is linked for "0". setpriv: it must
    not outlive the app."""
    # Before 1.4 there is no --raw: "-" alone gives raw samples.
    raw = ["--raw"] if version() >= (1, 4) else []
    return ["setpriv", "--pdeathsig", "TERM", "pw-record", *raw, "--format", "s16", "--rate", str(RATE), "--channels", str(channels), "--target", target,
            "--latency", "none",
            "-P", "{ node.name = %s, node.description = \"Deskring recording\" }" % name, "-"]


def pw_record(side):
    return capture(node_name(side), "0")


def silence(_side):
    """For test mode."""
    return ["setpriv", "--pdeathsig", "TERM", "sh", "-c",
            "while :; do head -c 12800 /dev/zero; sleep 0.2; done"]


def gst():
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    if not Gst.is_initialized():
        Gst.init(None)
    return Gst


class Mixer:
    """Adds up the sides. Where a side has nothing, or is late, there is silence."""
    def __init__(self, now):
        self.start = now
        self.done = 0  # samples given out
        self.waiting = {side: array.array("h") for side in SIDES}
        self.resumes = dict.fromkeys(SIDES, True)  # nothing came lately: put it on the clock

    def _due(self, now):
        return int((now - self.start) * RATE) - self.done

    def add(self, side, stereo, now):
        left, right = stereo[::2], stereo[1::2]
        new = array.array("h", [(a + b) // 2 for a, b in zip(left, right)])
        have = self.waiting[side]
        behind = self._due(now) - len(have) - len(new)
        if behind > (0 if self.resumes[side] else SLACK * RATE):
            have.extend(array.array("h", bytes(2 * behind)))
        elif behind < -SLACK * RATE:
            del new[:-behind]
        have.extend(new)
        self.resumes[side] = False

    def take(self, now, delay=DELAY):
        count = max(0, self._due(now) - int(delay * RATE))
        parts = []
        for side, have in self.waiting.items():
            part = have[:count]
            del have[:count]
            self.resumes[side] |= len(part) < count
            part.extend(array.array("h", bytes(2 * (count - len(part)))))
            parts.append(part)
        self.done += count
        return array.array("h", [max(-32768, min(32767, a + b)) for a, b in zip(*parts)])


class Recorder(GObject.Object):
    __gsignals__ = {
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # Nothing has come from a side ("voice" or "microphone") for a while.
        "quiet": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, capture=pw_record, clock=time.monotonic):
        super().__init__()
        self._capture, self._clock = capture, clock
        self.recording = False
        self.paused = False
        self._processes = {}
        self._timer = 0

    @property
    def seconds(self):
        return int(self._clock() - self._mixer.start) if self.recording else 0

    def start(self, path):
        """Raises OSError or GLib.Error if it cannot."""
        Gst = gst()
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        try:
            self._pipeline = Gst.parse_launch(PIPELINE)
            self._pipeline.get_by_name("out").set_property("location", path)
            for side in SIDES:
                process = subprocess.Popen(
                    self._capture(side), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, bufsize=0)
                self._processes[side] = process
                os.set_blocking(process.stdout.fileno(), False)
                fcntl.fcntl(process.stdout, fcntl.F_SETPIPE_SZ, PIPE_BYTES)
        except (OSError, GLib.Error):
            self._stop_capture()
            os.unlink(path)
            raise
        self._bus = self._pipeline.get_bus()
        self._bus.add_signal_watch()
        self._bus.connect("message::error", self._encoder_failed)
        self._pipeline.set_state(Gst.State.PLAYING)
        now = self._clock()
        self._mixer = Mixer(now)
        self._rest = dict.fromkeys(SIDES, b"")
        self._last_heard = dict.fromkeys(SIDES, now)
        self.recording, self.paused = True, False
        self._timer = GLib.timeout_add(POLL_MS, self._poll)

    def _stop_capture(self):
        for process in self._processes.values():
            process.kill()
            process.stdout.close()
            process.wait()
        self._processes = {}

    def pause(self, on):
        """Records silence, as while the call is on hold and the phone in another one."""
        if self.recording and on != self.paused:
            self._read()  # what came until now belongs to the state until now
            self.paused = on

    def _read(self):
        """Returns whether both sides are still being captured."""
        alive = True
        for side, process in self._processes.items():
            data = self._rest[side]
            try:
                while more := os.read(process.stdout.fileno(), PIPE_BYTES):
                    data += more
                alive = False
            except BlockingIOError:
                pass
            now = self._clock()
            whole = len(data) - len(data) % FRAME
            self._rest[side] = data[whole:]
            if whole:
                self._last_heard[side] = now
            if whole and not self.paused:
                self._mixer.add(side, array.array("h", data[:whole]), now)
        return alive

    def _write(self, delay=DELAY):
        Gst = gst()
        at = self._mixer.done
        samples = self._mixer.take(self._clock(), delay)
        if samples:
            buffer = Gst.Buffer.new_wrapped(samples.tobytes())
            buffer.pts = at * Gst.SECOND // RATE
            buffer.duration = len(samples) * Gst.SECOND // RATE
            self._pipeline.get_by_name("in").emit("push-buffer", buffer)

    def _poll(self):
        alive = self._read()
        self._write()
        if not alive:
            self._timer = 0
            self.stop()
            self.emit("failed", "The computer's sound service stopped it")
            return GLib.SOURCE_REMOVE
        now = self._clock()
        for side, heard in self._last_heard.items():
            if self.paused:
                self._last_heard[side] = now
            elif now - heard > QUIET_SECONDS:
                self._last_heard[side] = float("inf")  # say it once
                self.emit("quiet", side)
        return GLib.SOURCE_CONTINUE

    def _encoder_failed(self, _bus, message):
        self.stop(broken=True)
        self.emit("failed", message.parse_error()[0].message)

    def stop(self, broken=False):
        """Completes the file before it returns."""
        if not self.recording:
            return
        Gst = gst()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if not broken:
            self._read()
            self._write(delay=0)
        self._stop_capture()
        self.recording = False
        self._bus.remove_signal_watch()
        if not broken:
            self._pipeline.get_by_name("in").emit("end-of-stream")
            self._bus.timed_pop_filtered(
                3 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        self._pipeline.set_state(Gst.State.NULL)
        self._pipeline = self._bus = None


@dataclass(frozen=True)
class Recording:
    path: str
    name: str
    number: str
    when: datetime
    seconds: int

    @property
    def notes(self):
        return self.path.removesuffix(".ogg") + ".json"


class Recordings:
    """The saved recordings: for each a sound file, and a small one saying who it was."""
    STAMP = "%Y%m%d-%H%M%S"

    def __init__(self, folder):
        self.folder = folder

    def new(self, name, number, now=None):
        """Where to record a call to. The sound file does not exist yet."""
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        os.chmod(self.folder, 0o700)
        when = (now or datetime.now()).replace(microsecond=0)
        base = os.path.join(self.folder, when.strftime(self.STAMP))
        path, extra = base + ".ogg", 2
        while os.path.exists(path):
            path, extra = f"{base}-{extra}.ogg", extra + 1
        recording = Recording(path, name, number, when, 0)
        self._save(recording, None)  # so that it has a name even after a crash
        return recording

    def finish(self, recording, seconds):
        try:
            self._save(recording, seconds)
        except OSError:
            pass  # a full disk, say: the length is then taken from the sound file's time

    def _save(self, recording, seconds):
        with open(os.open(recording.notes, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
                  "w") as f:
            json.dump({"name": recording.name, "number": recording.number,
                       "seconds": seconds}, f)

    def all(self):
        """Newest first."""
        try:
            files = [f for f in os.listdir(self.folder) if f.endswith(".ogg")]
        except OSError:
            return []
        found = []
        for file in files:
            path = os.path.join(self.folder, file)
            try:
                changed = datetime.fromtimestamp(os.stat(path).st_mtime)
            except OSError:
                continue
            try:
                when = datetime.strptime(file[:15], self.STAMP)
            except ValueError:
                when = changed
            try:
                with open(path.removesuffix(".ogg") + ".json") as f:
                    notes = json.load(f)
                name, number = str(notes["name"]), str(notes["number"])
                seconds = notes["seconds"]
            except (OSError, ValueError, KeyError, TypeError):
                name, number, seconds = "Unknown", "", None
            if not isinstance(seconds, int):
                seconds = max(0, int((changed - when).total_seconds()))
            found.append(Recording(path, name, number, when, seconds))
        return sorted(found, key=lambda r: (r.when, r.path), reverse=True)

    def delete(self, recording):
        """Raises OSError if the sound could not be deleted."""
        for path in (recording.path, recording.notes):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    def clear(self):
        for recording in self.all():
            try:
                self.delete(recording)
            except OSError:
                pass
        try:
            os.rmdir(self.folder)
        except OSError:
            pass  # there was none, or the user keeps something else in it
