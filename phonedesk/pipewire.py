"""Speakers, microphones and the phone's audio streams, from PipeWire's object list.
`python3 -m phonedesk.pipewire` prints the built-in microphone, for install.sh."""
from collections import Counter
from dataclasses import dataclass, field
import json
import subprocess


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
    microphones_in_use: list = field(default_factory=list)


def dump():
    try:
        return json.loads(subprocess.run(["pw-dump"], capture_output=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def read(objects):
    nodes = {o["id"]: (o.get("info") or {}).get("props") or {}
             for o in objects if o.get("type", "").endswith(":Node")}
    links = [o.get("info") or {} for o in objects if o.get("type", "").endswith(":Link")]

    def devices(kind):
        found = [(p.get("node.name", ""), (p.get("node.description") or p.get("node.name", ""))
                  .removesuffix(" Analog Stereo"))
                 for p in nodes.values() if p.get("media.class") == kind]
        count = Counter(label for _name, label in found)
        return sorted((Device(name, label if count[label] == 1 else f"{label} ({name})",
                              name.startswith("bluez_"))
                       for name, label in found), key=lambda d: (d.bluetooth, d.label))

    def voice(kind):
        return [i for i, p in nodes.items() if p.get("media.class") == kind
                and p.get("api.bluez5.profile") == "headset-audio-gateway"]
    out, into = voice("Stream/Output/Audio"), voice("Stream/Input/Audio")
    return Audio(
        devices("Audio/Sink"), devices("Audio/Source"), out, into,
        sorted({n["input-node-id"] for n in links
                if n.get("output-node-id") in out and n.get("input-node-id") in nodes}),
        sorted({n["output-node-id"] for n in links
                if n.get("input-node-id") in into and n.get("output-node-id") in nodes}))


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


if __name__ == "__main__":
    print(next((d.name for d in read(dump()).microphones if not d.bluetooth), ""))
