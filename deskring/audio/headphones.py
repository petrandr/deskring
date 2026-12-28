"""Whether calls can be heard in Bluetooth headphones on this computer.

A chip does not tell whether it can carry the phone's voice link and headphones at once,
and that link only opens during a call. The kernel's "corrupted SCO packet" is no sign
either: it comes with calls that sound fine too. What is certain is whether both are on the
same chip; how it sounds, the user tells after the first such call. The answers are kept as
{"CHIP ADDRESS": {"name", "clear"}}."""
from dataclasses import dataclass
import os
import re

# Seen to break up with a call and headphones together.
WEAK = {"8087:0a2b"}
ENOUGH = 10  # seconds of a call, to tell how it sounds


@dataclass(frozen=True)
class Headphones:
    name: str
    key: str      # the chip and the headphones, for the answers
    shared: bool | None  # on the same chip as the phone; None if that is not known
    weak: bool = False


def chip_id(adapter):
    """The USB vendor and product of "hci0", or "" if it is no USB device."""
    try:
        with open(f"/sys/class/bluetooth/{os.path.basename(adapter)}/device/uevent") as f:
            found = re.search(r"^PRODUCT=(\w+)/(\w+)/", f.read(), re.M)
    except OSError:
        return ""
    return ":".join(part.zfill(4) for part in found.groups()) if found else ""


def _props(objects, kind):
    return {o["id"]: (o.get("info") or {}).get("props") or {}
            for o in objects if o.get("type", "").endswith(":" + kind)}


def _place(devices, address):
    """The adapter a device is connected to: "hci0" for /org/bluez/hci0/dev_..."""
    for p in devices.values():
        path = p.get("api.bluez5.path", "")
        if address and p.get("api.bluez5.address", "").lower() == address.lower() and \
                p.get("api.bluez5.connection") != "disconnected" and "/dev_" in path:
            return path.split("/dev_")[0].rsplit("/", 1)[-1]
    return ""


def connected(objects, phone, chip=chip_id, kind="Audio/Sink"):
    """{speaker's node name: Headphones} for the Bluetooth ones. phone: its address. kind:
    "Audio/Source" for their microphones."""
    devices = _props(objects, "Device")
    phone_at = _place(devices, phone)
    found = {}
    for p in _props(objects, "Node").values():
        if p.get("media.class") != kind or \
                not p.get("node.name", "").startswith("bluez_"):
            continue
        address = p.get("api.bluez5.address") or devices.get(
            p.get("device.id"), {}).get("api.bluez5.address", "")
        at = _place(devices, address)
        if at:
            found[p["node.name"]] = Headphones(
                p.get("node.description") or p["node.name"], f"{chip(at)} {address}".strip(),
                at == phone_at if phone_at else None, chip(at) in WEAK)
    return found


def _phone(objects):
    """The address of the phone whose call is on this computer, or ""."""
    return next((p.get("api.bluez5.address", "") for p in _props(objects, "Node").values()
                 if p.get("media.class") in ("Stream/Output/Audio", "Stream/Input/Audio")
                 and p.get("api.bluez5.profile") == "headset-audio-gateway"), "")


def in_call(objects, speaker, chip=chip_id):
    """The Headphones the call is heard in, or None."""
    return connected(objects, _phone(objects), chip).get(speaker)


def can_speak(objects, microphone, phone=""):
    """Whether a Bluetooth microphone can be used for calls, or None if that is not known:
    only on another chip than the phone. Two voice links on one were silent on every chip that was tried, and headphones
    that change to theirs lose the sound of the call too."""
    found = connected(objects, phone or _phone(objects), kind="Audio/Source").get(microphone)
    return None if not found or found.shared is None else not found.shared


def call_microphone(objects, audio, chosen, phone=""):
    """The one to use for a call: the chosen one if it is there and can be used, or else the
    system's choice, or else the computer's own. "" if there is none."""
    names = [d.name for d in audio.microphones
             if not d.bluetooth or can_speak(objects, d.name, phone)]
    return next((name for name in (chosen, audio.system_microphone, audio.own_microphone,
                                   *names) if name and name in names), "")


def wired_speaker(speakers):
    """The computer's own speakers or wired headphones, rather than a screen's."""
    own = [d for d in speakers if not d.bluetooth]
    return next((d.name for d in own if "hdmi" not in (d.name + d.label).lower()),
                own[0].name if own else "")


def warning(headphones, answers):
    """What to say during a call, or "" if there is no reason to."""
    answer = answers.get(headphones.key) if headphones else None
    if not headphones or not headphones.shared or answer and answer["clear"]:
        return ""
    if answer:
        return f"Calls broke up in {headphones.name} before"
    if headphones.weak:
        return "This computer's Bluetooth chip often breaks up calls in headphones"
    return f"{headphones.name} and the phone share one Bluetooth chip, so the call may break up"


def summary(found, answers, phone_connected):
    """For the Connection window."""
    lines = []
    for h in dict.fromkeys(found):
        answer = answers.get(h.key)
        lines.append(f"{h.name}: " + (
            "connect the phone to check" if not phone_connected
            else "not known yet" if h.shared is None
            else "fine, they have a Bluetooth chip of their own" if not h.shared
            else "calls sound clear" if answer and answer["clear"]
            else "calls break up, as they share a Bluetooth chip with the phone" if answer
            else "calls will probably break up on this Bluetooth chip" if h.weak
            else "not known yet. They share a Bluetooth chip with the phone, so Deskring "
                 "will ask after a call"))
    return "\n".join(lines) or "No Bluetooth headphones connected"
