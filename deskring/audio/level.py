"""Whether a microphone is too loud or too quiet for a call.

One that is turned up too far reaches its limit again and again, which distorts the voice, and
it picks up the whole room, so the other person hears someone far away. One that is too quiet
even at its highest volume can be boosted, on calls only. Everything here stays in memory."""
import array
from collections import deque
import math
import os
import subprocess
import time

from .recording import RATE, capture

LIMIT = 32700       # of 32768: as loud as a sample can get
DISTORTED = 0.005   # of the samples at the limit, in a tenth of a second
OFTEN = 4           # such tenths in a second: a voice. A key touches the limit only for one or two
SECONDS = 3         # distorted ones of the last WITHIN, before saying so
WITHIN, FORGET = 10, 20
SILENCE, QUIET = -65, -42  # dB
TARGET, BOOST = -26, 30     # dB: how loud a boosted voice should get, and the most to add
FULL = 95           # percent, from where on turning it up further is no way out
SPEECH = 15         # dB above the pauses
HEARD, FINE = 50, 10  # tenths of a second: of a quiet voice to say so, of a normal one not to
GOOD, LOUD, LOW, NOTHING = "good", "loud", "low", "nothing"


def at_limit(samples, boost=0):
    """The share of the samples that are at the limit, or would be after a boost in dB."""
    limit = LIMIT / 10 ** (boost / 20)
    return sum(s >= limit or s <= -limit for s in samples) / len(samples) if samples else 0


def distorted(samples, boost=0):
    """Whether this second of a voice is distorted."""
    size = RATE // 10
    return sum(at_limit(samples[i:i + size], boost) >= DISTORTED
               for i in range(0, len(samples), size)) >= OFTEN


def without_hum(samples, state=(0.0, 0.0)):
    """(the samples without what is deeper than a voice, the state for what comes next)"""
    share = 1 - math.exp(-2 * math.pi * 120 / RATE)
    one, two = state
    out = array.array("h")
    for s in samples:
        one += share * (s - one)
        two += share * (s - one - two)
        out.append(max(-32768, min(32767, int(s - one - two))))
    return out, (one, two)


def decibels(value):
    return 20 * math.log10(max(value, 1) / 32768)


def tenths(samples):
    """How loud each tenth of a second is, in dB below the limit."""
    size = RATE // 10
    return [decibels(math.sqrt(sum(s * s for s in samples[i:i + size]) / size))
            for i in range(0, len(samples) - size + 1, size)]


def loudness(samples):
    """Of the louder moments: people pause while they speak."""
    parts = sorted(tenths(samples))
    return parts[int(len(parts) * .8)] if parts else -90.0


def boost_for(level, peak):
    """What to add to a voice of this level, in dB. Its loudest moment still has to fit."""
    return max(0, min(BOOST, round(TARGET - level), int(-3 - peak)))


def judge(raw, heard, boost=0):
    """raw: from the microphone. heard: what a call gets of it, with this boost."""
    level = loudness(heard)
    return (NOTHING if level < SILENCE else LOUD if sum(
                distorted(raw[i:i + RATE], boost) for i in range(0, len(raw), RATE)) >= 2
            else LOW if level < QUIET else GOOD)


def lower(percent):
    """What to turn a microphone down to that is too loud at this volume."""
    return 65 if percent > 75 else max(20, percent - 15)


def less(boost):
    """The same for a boost that is too much, in dB."""
    return boost - 8 if boost > 10 else 0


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
        self._voice, self._peak, self._fine = deque(maxlen=600), 0, 0
        self._hum = 0.0, 0.0
        self.boost = 0  # what would make a quiet voice loud enough, after LOW

    def look(self, name, percent, talking, boost=0):
        """About once a second. Returns LOUD, LOW or GOOD."""
        if (name, percent, boost) != self._of:
            self.stop()
            self._of = name, percent, boost
            self._listener = self._new(name) if name else None
        samples = self._listener.read() if self._listener else None
        now = self._clock()
        if talking and samples:
            if distorted(samples, boost):
                self._distorted.append(now)
            self._listen_for_voice(samples, boost)
        while self._distorted and now - self._distorted[0] > FORGET:
            self._distorted.popleft()
        lately = sum(now - at <= WITHIN for at in self._distorted)
        self._told = lately >= SECONDS or self._told and bool(self._distorted)
        return LOUD if self._told else LOW if self.boost else GOOD

    def _listen_for_voice(self, samples, boost):
        """Someone who only listens is quiet too. So this waits for something that stands out
        from the pauses as a voice does, and gives up once a voice was loud enough."""
        if self._fine >= FINE:
            return
        samples, self._hum = without_hum(samples, self._hum)
        found = tenths(samples)
        self._voice.extend(found)
        self._peak = max(self._peak, max(samples), -min(samples))
        self._fine += sum(level + boost >= QUIET for level in found)
        if self._fine >= FINE:
            self.boost = 0
            return
        pauses = sorted(self._voice)[len(self._voice) // 10]
        voice = sorted(v for v in self._voice if v > max(pauses + SPEECH, SILENCE - boost))
        if len(voice) >= HEARD:
            wanted = boost_for(voice[len(voice) * 6 // 10], decibels(self._peak))
            self.boost = wanted if wanted > boost else 0

    def stop(self):
        if self._listener:
            self._listener.stop()
        self._listener = self._of = None
        self._distorted.clear()
        self._told = False
        self._voice.clear()
        self._peak = self._fine = self.boost = 0
        self._hum = 0.0, 0.0
