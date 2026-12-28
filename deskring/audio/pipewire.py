"""Speakers, microphones and the phone's audio streams, from PipeWire's object list.
`python3 -m deskring.audio.pipewire CONFIG_DIR` sets up the microphone, for install.sh."""
from collections import Counter
from dataclasses import dataclass, field
import functools
import json
import os
import re
import subprocess
import sys

from .echo import CLEANED, MICROPHONE, SPEAKER

# The last two: while that microphone is missing the call has none, instead of the system's
# choice, until the app gives it another. That choice can be Bluetooth headphones, which then
# change to their own voice link and lose the sound for seconds. Without "linger" WirePlumber
# removes the stream.
MICROPHONE_RULE = """monitor.bluez.rules = [
  {
    matches = [
      { api.bluez5.profile = "headset-audio-gateway", factory.name = "api.bluez5.sco.sink" }
    ]
    actions = {
      update-props = { target.object = %s, node.dont-fallback = true, node.linger = true }
    }
  }
]
"""

# The same for WirePlumber 0.4, of Ubuntu 24.04.
OLD_MICROPHONE_RULE = """table.insert(bluez_monitor.rules, {
  matches = {
    {
      { "api.bluez5.profile", "=", "headset-audio-gateway" },
      { "factory.name", "=", "api.bluez5.sco.sink" },
    },
  },
  apply_properties = { ["target.object"] = %s },
})
"""


@functools.cache
def version():
    """(1, 6) for PipeWire 1.6.2. If it cannot be told, one that has everything."""
    try:
        text = subprocess.run(["pipewire", "--version"], capture_output=True, text=True,
                              timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    found = re.search(r"Linked with libpipewire (\d+)\.(\d+)", text)
    return tuple(map(int, found.groups())) if found else (99, 0)


@dataclass(frozen=True)
class Device:
    name: str   # stable across restarts and reconnections
    label: str
    bluetooth: bool = False


@dataclass
class Audio:
    speakers: list = field(default_factory=list)
    microphones: list = field(default_factory=list)
    voice_out: list = field(default_factory=list)  # streams with the caller's voice
    voice_in: list = field(default_factory=list)   # streams with ours
    speakers_in_use: list = field(default_factory=list)
    microphones_in_use: list = field(default_factory=list)  # behind the echo canceller too
    echo: dict = field(default_factory=dict)  # the echo canceller's nodes, name -> id
    default_microphone: str = ""  # what WirePlumber's rule gives calls
    system_microphone: str = ""   # the one chosen in the system, unless it is a Bluetooth one
    own_microphone: str = ""      # the computer's built-in one, or else a wired one
    muted: list = field(default_factory=list)  # what keeps our voice from the call
    turned_down: bool = False     # the same, but by a volume of zero
    speaker_name: str = ""        # the one in use
    microphone_name: str = ""     # the same
    microphone_volume: int | None = None  # its percentage
    system_speaker: str = ""      # the one chosen in the system
    cleaned_volume: int | None = None  # of the echo canceller's microphone, where a boost is


def dump():
    try:
        return json.loads(subprocess.run(["pw-dump"], capture_output=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def volume(info):
    """(percent or None, muted) of a node's info."""
    props = {k: v for part in (info.get("params") or {}).get("Props") or []
             for k, v in part.items()}
    levels = props.get("channelVolumes")
    return round(100 * max(levels) ** (1 / 3)) if levels else None, bool(props.get("mute"))


def _chosen(objects, key):
    """The system's choice, by name: key is "sink" or "source"."""
    for o in objects:
        if o.get("type", "").endswith(":Metadata") and \
                (o.get("props") or {}).get("metadata.name") == "default":
            for entry in o.get("metadata") or []:
                if entry.get("key") == "default.audio." + key and \
                        isinstance(entry.get("value"), dict):
                    return entry["value"].get("name", "")
    return ""


def _pluggable(name):
    return ".usb-" in name


def _own_microphone(nodes):
    """The built-in one that the system prefers, or else a USB one, but no Bluetooth one."""
    found = [p for p in nodes.values() if p.get("media.class") == "Audio/Source"
             and p.get("node.name", CLEANED) != CLEANED
             and not p["node.name"].startswith("bluez_")]
    return min(found, default={"node.name": ""}, key=lambda p: (
        _pluggable(p["node.name"]), -int(p.get("priority.session") or 0),
        p["node.name"]))["node.name"]


def read(objects):
    nodes = {o["id"]: (o.get("info") or {}).get("props") or {}
             for o in objects if o.get("type", "").endswith(":Node")}
    links = [o.get("info") or {} for o in objects if o.get("type", "").endswith(":Link")]

    def devices(kind):
        found = [(p.get("node.name", ""), (p.get("node.description") or p.get("node.name", ""))
                  .removesuffix(" Analog Stereo"))
                 for p in nodes.values() if p.get("media.class") == kind
                 and p.get("node.name") != CLEANED]
        count = Counter(label for _name, label in found)
        return sorted((Device(name, label if count[label] == 1 else f"{label} ({name})",
                              name.startswith("bluez_"))
                       for name, label in found), key=lambda d: (d.bluetooth, d.label))

    def voice(kind):
        return [i for i, p in nodes.items() if p.get("media.class") == kind
                and p.get("api.bluez5.profile") == "headset-audio-gateway"]
    out, into = voice("Stream/Output/Audio"), voice("Stream/Input/Audio")
    echo = {p["node.name"]: i for i, p in nodes.items()
            if p.get("node.name") in (CLEANED, MICROPHONE, SPEAKER)}

    def feeding(streams):
        return {n["output-node-id"] for n in links
                if n.get("input-node-id") in streams and n.get("output-node-id") in nodes}
    microphones = feeding(into)
    if echo.get(CLEANED) in microphones:
        microphones = microphones - {echo[CLEANED]} | feeding([echo.get(MICROPHONE)])
    speakers = sorted({n["input-node-id"] for n in links
                       if n.get("output-node-id") in out and n.get("input-node-id") in nodes
                       and nodes[n["input-node-id"]].get("media.class") == "Audio/Sink"})
    found, chosen = devices("Audio/Source"), _chosen(objects, "source")
    volumes = [(i, *volume(o.get("info") or {})) for o in objects
               if (i := o["id"]) in microphones or i in into]
    return Audio(
        devices("Audio/Sink"), found, out, into,
        speakers, sorted(microphones), echo,
        next((str(nodes[i]["target.object"]) for i in into
              if nodes[i].get("target.object")), ""),
        next((d.name for d in found if d.name == chosen and not d.bluetooth), ""),
        _own_microphone(nodes),
        [i for i, _percent, muted in volumes if muted],
        any(percent == 0 for _i, percent, _muted in volumes),
        nodes[speakers[0]].get("node.name", "") if speakers else "",
        nodes[min(microphones)].get("node.name", "") if microphones else "",
        next((percent for i, percent, _m in volumes if i in microphones), None),
        _chosen(objects, "sink"),
        next((volume(o["info"])[0] for o in objects if o["id"] == echo.get(CLEANED)), None))


def route(stream, device_name):
    """Moves a stream to a device, or back to the system's choice if it is ""."""
    if device_name:
        args = [str(stream), "target.object", device_name]
    else:
        args = ["-d", str(stream), "target.object"]
    try:
        return subprocess.run(["pw-metadata", *args], stdout=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def recording_links(objects, voice, microphone, address=""):
    """What to change so that a call is recorded: ([(port, port) to link], [links to remove]).

    voice and microphone are the names of the two recording nodes. They get the ports that
    the call itself uses at this moment, whichever devices those belong to. address: the
    phone's, in case two are connected."""
    nodes = {o["id"]: (o.get("info") or {}).get("props") or {}
             for o in objects if o.get("type", "").endswith(":Node")}
    ports, links = {}, {}  # port -> (node, direction, monitor), link -> (port, port)
    for o in objects:
        info = o.get("info") or {}
        if o.get("type", "").endswith(":Port"):
            props = info.get("props") or {}
            ports[o["id"]] = (props.get("node.id"), info.get("direction"),
                              bool(props.get("port.monitor")))
        elif o.get("type", "").endswith(":Link"):
            links[o["id"]] = info.get("output-port-id"), info.get("input-port-id")

    def ports_of(wanted, direction):
        return sorted(i for i, (node, way, monitor) in ports.items()
                      if node in wanted and way == direction and not monitor)

    def streams(kind):
        found = {i: p for i, p in nodes.items() if p.get("media.class") == kind
                 and p.get("api.bluez5.profile") == "headset-audio-gateway"}
        ours = [i for i, p in found.items()
                if p.get("api.bluez5.address", "").lower() == address.lower()]
        return ours or list(found)
    into_call = ports_of(streams("Stream/Input/Audio"), "input")
    sources = {
        voice: ports_of(streams("Stream/Output/Audio"), "output"),
        microphone: sorted({out for out, into in links.values() if into in into_call})}
    wanted, recording = set(), []
    for name, found in sources.items():
        targets = ports_of([i for i, p in nodes.items() if p.get("node.name") == name], "input")
        recording += targets
        if found:
            # One source goes to both channels, which the recorder averages.
            wanted |= {(found[min(i, len(found) - 1)], port)
                       for i, port in enumerate(targets)}
    current = {pair: link for link, pair in links.items() if pair[1] in recording}
    return (sorted(wanted - set(current)),
            sorted(link for pair, link in current.items() if pair not in wanted))


def change_links(add, remove):
    for args in [["-d", str(link)] for link in remove] + [
            [str(out), str(into)] for out, into in add]:
        try:
            subprocess.run(["pw-link", *args], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass  # tried again a second later


def set_up_microphone(config_dir):
    """Has calls begin with a microphone of this computer, from the next login on. Returns its
    name if that was set up or corrected now, or "" if it is right or there is no microphone.
    During the call the app moves it to the one that is chosen in the system.

    Taking the microphone of a Bluetooth headset would need a second voice link next to
    the phone's, which one adapter may not carry: on Intel's 8087:0a2b both went silent
    ("corrupted SCO packet" in the kernel log), and on 8087:0033 the headset did."""
    file, rule = ("wireplumber.conf.d/51-deskring.conf", MICROPHONE_RULE) \
        if version() >= (1, 4) else ("bluetooth.lua.d/51-deskring.lua", OLD_MICROPHONE_RULE)
    path = os.path.join(config_dir, "wireplumber", file)
    try:
        with open(path) as f:
            before = f.read()
    except OSError:
        before = ""
    audio = read(dump())
    name = audio.own_microphone
    if not name:
        return ""
    for d in audio.microphones:  # the one it has, unless that can be unplugged and this cannot
        if json.dumps(d.name) in before and not d.bluetooth and (
                _pluggable(name) or not _pluggable(d.name)):
            name = d.name
    text = rule % json.dumps(name)
    if text == before:
        return ""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return name


if __name__ == "__main__":
    print(set_up_microphone(sys.argv[1]))
