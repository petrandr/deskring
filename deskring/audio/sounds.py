"""Which sound a call and a text message make: one of Deskring's, or the user's own."""
import os
import threading
import wave

from gi.repository import GLib

from ..edition import FOLDER, HERE
from .recording import gst

OWN = "own"
SYSTEM = "/usr/share/sounds/freedesktop/stereo/phone-incoming-call.oga"
# For each kind of sound (also its setting): the choices, and how much of an own file is kept
CHOICES = {
    "ringtone": (("Classic", "classic"), ("Old telephone", "bells"), ("Marimba", "marimba"),
                 ("Chimes", "chimes"), ("Digital", "digital")),
    "message-sound": (("Two notes", "notes"), ("Ding", "ding"), ("Drop", "drop"),
                      ("None", "none")),
}
SECONDS = {"ringtone": 30, "message-sound": 10}
RATE, FRAME = 48000, 4  # bytes: two sides of 16 bits
SILENT = 100  # of 32767


def own_path(kind):
    return os.path.join(GLib.get_user_data_dir(), FOLDER, "sounds", kind + ".wav")


def path(kind, choice):
    """The file to play, or None for no sound. If the user's own is gone, the first one."""
    if choice == "none":
        return None
    if choice == OWN and os.path.exists(own_path(kind)):
        return own_path(kind)
    if choice not in [key for _label, key in CHOICES[kind]]:
        choice = CHOICES[kind][0][1]
    return SYSTEM if choice == "classic" else os.path.join(HERE, "data", "sounds",
                                                           choice + ".oga")


def _decode(uri, seconds):
    """The start of any file with sound, as samples. Raises ValueError."""
    Gst = gst()
    pipeline = Gst.parse_launch(
        "uridecodebin name=file caps=audio/x-raw expose-all-streams=false ! audioconvert ! "
        f"audioresample ! audio/x-raw,format=S16LE,rate={RATE},channels=2 ! "
        "appsink name=out sync=false max-buffers=20")
    pipeline.get_by_name("file").set_property("uri", uri)
    out, data, most = pipeline.get_by_name("out"), bytearray(), seconds * RATE * FRAME
    failed, bus, waited = False, pipeline.get_bus(), 0
    try:
        pipeline.set_state(Gst.State.PLAYING)
        while len(data) < most and not failed:
            sample = out.emit("try-pull-sample", Gst.SECOND // 10)
            if sample:
                buffer, waited = sample.get_buffer(), 0
                data += buffer.extract_dup(0, buffer.get_size())
            elif out.get_property("eos"):
                break
            else:
                waited += 1
                failed = bool(bus.pop_filtered(Gst.MessageType.ERROR)) or waited > 50
    finally:
        pipeline.set_state(Gst.State.NULL)
    if not data or failed:
        raise ValueError("This file cannot be played")
    data = data[:most]
    if max(map(abs, memoryview(data).cast("h"))) < SILENT:
        raise ValueError("Nothing can be heard in this file"
                         + (f"'s first {seconds} seconds" if len(data) == most else ""))
    return data


def keep(kind, uri):
    """Copies the start of the user's file, so that moving the file does no harm."""
    data, target = _decode(uri, SECONDS[kind]), own_path(kind)
    os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
    try:
        with wave.open(target + ".tmp", "wb") as f:
            f.setparams((2, 2, RATE, 0, "NONE", ""))
            f.writeframes(data)
        os.replace(target + ".tmp", target)
    finally:
        if os.path.exists(target + ".tmp"):
            os.unlink(target + ".tmp")


def keep_later(kind, uri, on_done):
    """Without holding up the window. Calls on_done(error), "" if it worked."""
    def work():
        try:
            keep(kind, uri)
            error = ""
        except (ValueError, OSError, GLib.Error) as problem:
            error = getattr(problem, "message", None) or str(problem)
        GLib.idle_add(lambda: on_done(error) and False)
    threading.Thread(target=work, daemon=True).start()


def forget():
    for kind in CHOICES:
        try:
            os.unlink(own_path(kind))
        except FileNotFoundError:
            pass
