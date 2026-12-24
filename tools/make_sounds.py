#!/usr/bin/env python3
"""Makes the ringtones and message sounds in data/sounds. Only needed to change them."""
import array
import math
import os
import subprocess
import tempfile
import wave

RATE = 48000
FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "sounds")
# How an instrument sounds: (times the note, loudness, seconds until it has faded to a third)
MARIMBA = ((1, 1, .16), (3.93, .28, .05), (9.2, .08, .02))
CHIME = ((1, 1, .75), (2.76, .35, .35), (5.4, .15, .15))
BELL = ((1, 1, .09), (2.1, .5, .06), (3.3, .4, .04), (4.6, .2, .03))
BEEP = ((1, 1, 9), (2, .25, 9), (3, .12, 9))


def note(name):
    """A4 is 440 Hz."""
    return 440 * 2 ** ((" C D EF G A B".index(name[0]) - 10 + ("#" in name)) / 12
                       + int(name[-1]) - 4)


def play(seconds, notes):
    """notes: (when, Hz or name, instrument, how long, loudness)"""
    out = [0.0] * int(RATE * seconds)
    for when, pitch, instrument, length, loudness in notes:
        pitch = note(pitch) if isinstance(pitch, str) else pitch
        first, count = int(when * RATE), int(length * RATE)
        for i in range(min(count, len(out) - first)):
            t = i / RATE
            edge = min(1, t / .002, (count - i) / (RATE * .01))
            out[first + i] += loudness * edge * sum(
                loud * math.exp(-t / fade) * math.sin(2 * math.pi * pitch * times * t)
                for times, loud, fade in instrument)
    return out


def drop():
    """A tone that rises quickly."""
    out, turn = [], 0
    for i in range(int(RATE * .3)):
        t = i / RATE
        turn += (420 + 900 * min(1, t / .09) ** 2) / RATE
        out.append(min(1, t / .002) * math.exp(-t / .055) * math.sin(2 * math.pi * turn))
    return out


SOUNDS = {
    "bells": lambda: play(2.6, [(i * .045, (1050, 1320)[i % 2], BELL, .3, 1) for i in range(44)]),
    "marimba": lambda: play(2.4, [(i * .15, n, MARIMBA, .7, 1) for i, n in enumerate(
        ("G4", "C5", "E5", "G5", "E5", "C5", "D5", "G5", "B5", "G5")) if n]),
    "chimes": lambda: play(3.6, [(i * .42, n, CHIME, 2.2, 1) for i, n in enumerate(
        ("E5", "C5", "D5", "G4"))]),
    "digital": lambda: play(1.6, [(start + i * .06, (880, 1175)[i % 2], BEEP, .06, 1)
                                  for start in (0, .6) for i in range(7)]),
    "notes": lambda: play(.9, [(0, "E5", MARIMBA, .5, .8), (.12, "A5", MARIMBA, .75, 1)]),
    "ding": lambda: play(1.8, [(0, "A5", CHIME, 1.8, 1)]),
    "drop": drop,
}


def main():
    os.makedirs(FOLDER, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        for name, make in SOUNDS.items():
            sound = make()
            top = .55 / max(map(abs, sound))
            with wave.open(f"{folder}/{name}.wav", "wb") as f:
                f.setparams((1, 2, RATE, 0, "NONE", ""))
                f.writeframes(array.array("h", [round(32767 * top * s) for s in sound]).tobytes())
            subprocess.run(["gst-launch-1.0", "-q", "filesrc", f"location={folder}/{name}.wav",
                            "!", "wavparse", "!", "audioconvert", "!", "vorbisenc", "quality=.4",
                            "!", "oggmux", "!", "filesink", f"location={FOLDER}/{name}.oga"],
                           check=True)


if __name__ == "__main__":
    main()
