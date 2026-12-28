"""Whether a microphone is turned up so far that it distorts the voice.

It then reaches its limit again and again, and also picks up the whole room, so the other
person hears someone far away. Everything here stays in memory."""
import array
from collections import deque
import math
import os
import subprocess
import time

from .recording import RATE, capture

LIMIT = 32700       # of 32768: as loud as a sample can get
DISTORTED = 0.005   # of the samples at the limit. A laptop had .017 at 85% and .0001 at 50%
SECONDS = 3         # distorted ones of the last WITHIN, before saying so
WITHIN, FORGET = 10, 20
SILENCE, QUIET = -65, -42  # dB
GOOD, LOUD, LOW, NOTHING = "good", "loud", "low", "nothing"


def at_limit(samples):
    """The share of the samples that are at the limit."""
    return sum(s >= LIMIT or s <= -LIMIT for s in samples) / len(samples) if samples else 0


def loudness(samples):
    """In dB below the limit, of the louder moments: people pause while they speak."""
    size = RATE // 10
    parts = sorted(math.sqrt(sum(s * s for s in samples[i:i + size]) / size)
                   for i in range(0, len(samples) - size + 1, size))
    return 20 * math.log10(max(parts[int(len(parts) * .8)], 1) / 32768) if parts else -90.0


def judge(raw, heard):
    """raw: from the microphone. heard: what a call gets of it."""
    level = loudness(heard)
    return (NOTHING if level < SILENCE else LOUD if at_limit(raw) >= DISTORTED
            else LOW if level < QUIET else GOOD)


def lower(percent):
    """What to turn a microphone down to that is too loud at this volume."""
    return 65 if percent > 75 else max(20, percent - 15)


class Listener:
    """The sound of one microphone, given by its name, as 16-bit samples."""
    def __init__(self, name, command=capture):
        self._rest = b""
        try:
            self._process = subprocess.Popen(
                command("deskring-listener", name, channels=1), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            os.set_blocking(self._process.stdout.fileno(), False)
        except OSError:
            self._process = None

    def read(self):
        """What came since the last time."""
        data = self._rest
        try:
            while self._process and (more := os.read(self._process.stdout.fileno(), 1 << 16)):
                data += more
        except BlockingIOError:
            pass
        whole = len(data) - len(data) % 2
        self._rest = data[whole:]
        return array.array("h", data[:whole])

    def stop(self):
        if self._process:
            self._process.kill()
            self._process.stdout.close()
            self._process.wait()
            self._process = None


class LevelWatch:
    """Listens to the microphone of a call."""
    def __init__(self, listener=Listener, clock=time.monotonic):
        self._new, self._clock = listener, clock
        self._listener = self._of = None
        self._distorted, self._told = deque(), False

    def look(self, name, percent, talking):
        """About once a second. Returns whether the microphone is too loud."""
        if (name, percent) != self._of:
            self.stop()
            self._of = name, percent
            self._listener = self._new(name) if name else None
        samples = self._listener.read() if self._listener else None
        now = self._clock()
        if talking and samples and at_limit(samples) >= DISTORTED:
            self._distorted.append(now)
        while self._distorted and now - self._distorted[0] > FORGET:
            self._distorted.popleft()
        lately = sum(now - at <= WITHIN for at in self._distorted)
        self._told = lately >= SECONDS or self._told and bool(self._distorted)
        return self._told

    def stop(self):
        if self._listener:
            self._listener.stop()
        self._listener = self._of = None
        self._distorted.clear()
        self._told = False
