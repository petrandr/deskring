"""What a problem report says: how the sound of the last calls went, on what computer.

It has no names, numbers, messages or Bluetooth addresses, and nothing is sent anywhere. To
tell sound from silence, both sides of a call are listened to until sound was found on both.
Only how loud they were is kept, and all of it in memory."""
import array
from collections import deque
from datetime import datetime
import fcntl
import functools
import os
import re
import socket
import subprocess
import time

from gi.repository import GLib

from .audio import pipewire
from .audio.echo import CLEANED
from .audio.headphones import chip_id
from .audio.recording import PIPE_BYTES, node_name, pw_record
from .phone.ofono import RESTART, hindrance

VOICE, MICROPHONE = "report-voice", "report-microphone"
LOUD = 300    # of 32768: more than the noise of an empty line
ENOUGH = 3    # seconds with sound, after which a side is no longer listened to
KEPT, LINES = 5, 60  # calls, and changes in one call
MAKERS = {"bluetooth:004c": "Apple", "bluetooth:038f": "Xiaomi", "bluetooth:0075": "Samsung",
          "bluetooth:00e0": "Google"}
LOGS = (("Sound system", ["--user", "-u", "wireplumber", "-u", "pipewire"]),
        ("Bluetooth", ["-u", "bluetooth", "-u", "ofono"]), ("Kernel", ["-k"]))
LOG_LINES = 40
ABOUT_CALLS = re.compile(r"blue|\bsco\b|hfp|hsp|hands-?free|telephony|modem|rfcomm", re.I)
ROUTINE = re.compile(r"Endpoint (?:un)?registered")


def private_words():
    """What logs and device names may contain about whose computer this is."""
    return [socket.gethostname(), GLib.get_user_name(), *GLib.get_real_name().split()]


def clean(text, words=()):
    """Without addresses, numbers, quoted texts and the given words."""
    text = re.sub(r"(?:[0-9A-Fa-f]{2}[:_-]){5}[0-9A-Fa-f]{2}", "[address]", text)
    text = re.sub(r'"[^"]*"', '"[text]"', text)
    text = re.sub(r"\+?\d(?:[ ()-]{0,2}\d){5,}", "[number]", text)
    for word in sorted({w for w in words if len(w) > 2}, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", "[name]", text, flags=re.I)
    return text


def _describe(node):
    """Returns (text, whether nothing would be heard through it)."""
    percent, muted = pipewire.volume(node)
    parts = [node.get("state") or "", "" if percent is None else f"volume {percent}%",
             "MUTED" if muted else "", node.get("error") or ""]
    return ", ".join(filter(None, parts)), muted or percent == 0


def _label(device):
    return "Bluetooth headphones" if device.bluetooth else device.label


def facts(objects, audio, calls, echo_on):
    """How the call's sound goes at this moment: ({title: text}, whether the speaker or the
    caller's stream is silenced)."""
    nodes = {o["id"]: o.get("info") or {} for o in objects
             if o.get("type", "").endswith(":Node")}
    labels = {d.name: _label(d) for d in audio.speakers + audio.microphones}
    silenced = False

    def used(ids):
        nonlocal silenced
        texts = []
        for i in ids:
            text, silent = _describe(nodes.get(i, {}))
            silenced |= silent and i not in audio.microphones_in_use
            name = (nodes.get(i, {}).get("props") or {}).get("node.name", "")
            texts.append(f"{labels.get(name, 'another device')} ({text})")
        return " and ".join(texts) or "NONE"

    def streams(ids, voice):
        nonlocal silenced
        texts = []
        for i in ids:
            text, silent = _describe(nodes.get(i, {}))
            silenced |= silent and voice
            codec = (nodes.get(i, {}).get("props") or {}).get("api.bluez5.codec")
            texts.append(", ".join(filter(None, (f"codec {codec}" if codec else "", text))))
        return " and ".join(texts) or "NOT on this computer"
    return {
        "Call": ", ".join(sorted({c.state for c in calls})),
        "Sound from the phone": streams(audio.voice_out, True),
        "Sound to the phone": streams(audio.voice_in, False),
        "Speaker": used(audio.speakers_in_use),
        "Microphone": used(audio.microphones_in_use),
        "Echo cancellation": "off" if not echo_on
        else "running" if CLEANED in audio.echo else "not running"}, silenced


class Meter:
    """How loud the two sides are."""
    def __init__(self, capture=pw_record):
        self._capture, self._processes, self._rest = capture, {}, {}

    def start(self):
        try:
            for side in (VOICE, MICROPHONE):
                process = subprocess.Popen(
                    self._capture(side), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, bufsize=0)
                self._processes[side], self._rest[side] = process, b""
                os.set_blocking(process.stdout.fileno(), False)
                fcntl.fcntl(process.stdout, fcntl.F_SETPIPE_SZ, PIPE_BYTES)
        except OSError:
            self.stop()

    @property
    def running(self):
        return bool(self._processes)

    def read(self):
        """The loudest sample of each side since the last time, for those that had any."""
        found = {}
        for side, process in self._processes.items():
            data = self._rest[side]
            try:
                while more := os.read(process.stdout.fileno(), PIPE_BYTES):
                    data += more
            except BlockingIOError:
                pass
            whole = len(data) - len(data) % 2
            self._rest[side] = data[whole:]
            if whole:
                samples = array.array("h", data[:whole])
                found[side] = max(max(samples), -min(samples))
        return found

    def stop(self):
        for process in self._processes.values():
            process.kill()
            process.stdout.close()
            process.wait()
        self._processes, self._rest = {}, {}


class CallSound:
    """One call, or several that overlap."""
    def __init__(self, now):
        self.began, self.start, self.last = datetime.now(), now, now
        self.lines, self.now = [], {}
        self.active = self.silenced = self.nowhere = 0  # seconds
        self.open = dict.fromkeys((VOICE, MICROPHONE), 0)
        self.loud = dict.fromkeys((VOICE, MICROPHONE), 0)
        self.peak = {}  # only of a side that was measured

    def add(self, text, now):
        if len(self.lines) < LINES:
            self.lines.append((max(0, round(now - self.start)), text))

    def _side(self, side):
        if not self.open[side]:
            return "NEVER went through this computer. The phone kept it, or the link failed"
        if side not in self.peak:
            return "had a link to this computer, but could not be measured"
        level = f"loudest {100 * self.peak[side] / 32768:.1f}%"
        if not self.loud[side]:
            return f"had a link to this computer, but it carried ONLY SILENCE ({level})"
        return f"went through this computer ({level})"

    def text(self):
        out = [f"{self.began:%Y-%m-%d %H:%M}, {round(self.last - self.start)} s, "
               f"{round(self.active)} s of them in conversation"]
        if self.active:
            out += [f"  The other person's voice {self._side(VOICE)}.",
                    f"  The voice at this computer {self._side(MICROPHONE)}."]
            if self.silenced >= 1:
                out.append(f"  The speaker or the call was MUTED for {round(self.silenced)} s.")
            if self.nowhere >= 1:
                out.append(f"  The call was connected to NO SPEAKER for {round(self.nowhere)} s.")
        return "\n".join(out + [f"  {at:4} s  {text}" for at, text in self.lines])


class Reporter:
    def __init__(self, capture=pw_record, clock=time.monotonic, link=True):
        self._clock, self._link = clock, link
        self._meter = Meter(capture)
        self.clear()

    def clear(self):
        self._meter.stop()
        self.calls, self.current = deque(maxlen=KEPT), None
        self._before = []  # what was asked for before there was a call

    def note(self, text):
        now = self._clock()
        if self.current:
            self.current.add(text, now)
        else:
            self._before = [(at, t) for at, t in self._before if now - at < 30] + [(now, text)]

    def look(self, objects, audio, calls, echo_on):
        """About once a second during calls."""
        now = self._clock()
        if not self.current:
            self.current = CallSound(now)
            self.calls.append(self.current)
            for at, text in self._before:
                if now - at < 30:
                    self.current.add(text, now)
            self._before = []
        call = self.current
        passed, call.last = min(2, now - call.last), now
        found, silenced = facts(objects, audio, calls, echo_on)
        for title, text in found.items():
            if call.now.get(title) != text:
                call.add(f"{title}: {text}", now)
        call.now = found
        if not any(c.state == "active" for c in calls):
            self._meter.read()  # ringing is not the conversation
            return
        call.active += passed
        call.open[VOICE] += passed if audio.voice_out else 0
        call.open[MICROPHONE] += passed if audio.voice_in else 0
        call.silenced += passed if silenced else 0
        call.nowhere += passed if audio.voice_out and not audio.speakers_in_use else 0
        self._measure(call, objects, passed)

    def _measure(self, call, objects, passed):
        if min(call.loud.values()) >= ENOUGH:
            return self._meter.stop()
        if not self._meter.running:
            self._meter.start()
        if self._link:
            pipewire.change_links(*pipewire.recording_links(
                objects, node_name(VOICE), node_name(MICROPHONE)))
        for side, peak in self._meter.read().items():
            call.peak[side] = max(peak, call.peak.get(side, 0))
            call.loud[side] += passed if peak >= LOUD else 0

    def end(self):
        self._meter.stop()
        if self.current:
            self.current.last = self._clock()
            self.current = None


def _run(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace",
                              timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


@functools.cache  # and asked for at the start: an update may come while the app runs
def app_version(folder):
    if os.path.exists(os.path.join(folder, ".git")):
        changed = _run("git", "-C", folder, "status", "--porcelain", "-uno")
        return ("from source, " + (_run("git", "-C", folder, "log", "-1", "--format=%h") or "?")
                + (" with changes" if changed else ""))
    for command in (("dpkg-query", "-W", "-f", "${Version}", "deskring"),
                    ("rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", "deskring"),
                    ("pacman", "-Q", "deskring")):
        found = _run(*command)
        if found and "not installed" not in found:
            return found
    return "unknown"


def _bluetooth(objects):
    """The makers of the phones, and the computer's own Bluetooth chips."""
    phones, chips = set(), set()
    for o in objects:
        props = (o.get("info") or {}).get("props") or {}
        if not o.get("type", "").endswith(":Device") or props.get("device.api") != "bluez5":
            continue
        if "phone" in (props.get("device.form-factor") or props.get("device.form_factor") or ""):
            maker = props.get("device.vendor.id", "")
            phones.add(MAKERS.get(maker, maker) or "unknown")
        path = props.get("api.bluez5.path", "")
        if "/dev_" in path:
            chips.add(chip_id(path.split("/dev_")[0]) or "not a USB one")
    return phones, chips


def _calls():
    through_ofono = pipewire.version() < (1, 4)
    blocked = hindrance(through_ofono)
    return (f"through {'oFono' if through_ofono else 'PipeWire'}"
            + (", once the computer was restarted" if blocked == RESTART
               else ", but oFono takes them" if blocked else ""))


def about(folder, words=()):
    """The computer. Takes a moment, so not for the main thread."""
    objects = pipewire.dump()
    audio, (phones, chips) = pipewire.read(objects), _bluetooth(objects)

    def named(devices):  # only here, as a computer can be called "ubuntu"
        return clean(", ".join(map(_label, devices)), words) or "NONE"
    lines = {
        "Deskring": app_version(folder),
        "System": GLib.get_os_info("PRETTY_NAME") or "unknown",
        "Kernel": os.uname().release,
        "Desktop": os.environ.get("XDG_CURRENT_DESKTOP", "unknown"),
        "PipeWire": ".".join(map(str, pipewire.version())),
        "WirePlumber": (re.search(r"Linked with libwireplumber (\S+)",
                                  _run("wireplumber", "--version")) or [0, "unknown"])[1],
        "Calls": _calls(),
        "Phone's maker": ", ".join(sorted(phones)) or "not connected now",
        "Bluetooth chip": ", ".join(sorted(chips)) or "unknown while nothing is connected",
        "Speakers": named(audio.speakers),
        "Microphones": named(audio.microphones)}
    return "\n".join(f"{title}: {text}" for title, text in lines.items())


def logs(words=()):
    """What the system noted about Bluetooth sound in the last day."""
    out = []
    for title, where in LOGS:
        found = [line for line in _run(
            "journalctl", *where, "--since", "-1d", "--no-pager", "-q", "--no-hostname"
        ).splitlines() if ABOUT_CALLS.search(line) and not ROUTINE.search(line)]
        out.append(f"{title}:\n" + ("\n".join(
            "  " + clean(line, words)[:300] for line in found[-LOG_LINES:]) or "  nothing"))
    return "\n".join(out)


def compose(computer, calls, log, words=()):
    told = "\n\n".join(clean_calls(calls, words)) or (
        "None since Deskring was started. Make a call, then save the report.")
    return (f"Deskring problem report, {datetime.now():%Y-%m-%d %H:%M}\n"
            "No names, phone numbers, messages or recordings are in here.\n\n"
            f"== Computer ==\n{computer}\n\n== Calls, newest first ==\n{told}\n\n"
            f"== System log, last day ==\n{log}\n")


def clean_calls(calls, words):
    # Dates look like numbers, so only the lines below them are cleaned.
    for call in reversed(calls):
        first, *rest = call.text().split("\n")
        yield "\n".join([first, *(clean(line, words) for line in rest)])
