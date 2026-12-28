"""Calls through oFono (org.ofono), for Ubuntu 24.04.

PipeWire has its own telephony service only since 1.4. It was modelled on this one, so the
two differ mostly in how the calls are found. oFono notices by itself when the phone's
calling profile is connected, which phones.py asks BlueZ for."""
import re
import shutil
import subprocess

from gi.repository import Gio, GLib

from ..audio import pipewire
from .telephony import Telephony
from .tracker import Call

NAME = "org.ofono"
CALLS = NAME + ".VoiceCallManager"
HANDSFREE = NAME + ".Handsfree"
RESTART = "Restart the computer once, so that calls can come to Deskring"
# WirePlumber says so whenever oFono starts, unless it has read Deskring's setting.
LEFT_OUT = "ofono running, but not configured as HFP/HSP backend"
REFUSED = "RegisterProfile() failed"  # what PipeWire says when another program has the calls


def _output(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _taken():
    remove = "with “sudo apt remove ofono”" if shutil.which("apt") else "from this computer"
    return ("Another program, oFono, takes the phone's calls. Deskring does not need it here: "
            f"remove it {remove}, then restart the computer")


def hindrance(through_ofono):
    """What the user has to do before calls can come to Deskring, or "". Takes a moment, so not
    for the main thread.

    With oFono: WirePlumber reads the setting that leaves the calls to it only as it starts, and
    until then keeps the phone to itself. Bluetooth is connected and oFono has no phone.

    With PipeWire: BlueZ gives the calls to the first program that asks. That can be an oFono
    left from Ubuntu 24.04, and PipeWire asks again only as it starts."""
    pid = _output("systemctl", "--user", "show", "-P", "MainPID", "wireplumber").strip()
    if not pid.isdigit() or pid == "0":
        return ""
    said = _output("journalctl", "--user", "-b", "-q", "-o", "cat", f"_PID={pid}")
    if LEFT_OUT not in said:
        return ""
    if through_ofono:
        return RESTART
    if REFUSED not in said:
        return ""
    running = _output("systemctl", "is-active", "ofono").strip() == "active"
    return _taken() if running else RESTART


def address_of(path):
    """/hfp/org/bluez/hci0/dev_02_00_00_00_00_01 -> 02:00:00:00:00:01"""
    found = re.search(r"/dev_((?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2})", path)
    return found[1].replace("_", ":").upper() if found else ""


class OFono(Telephony):
    NAME, CALL, GATEWAY = NAME, NAME + ".VoiceCall", CALLS

    def _read(self, done):
        def got_modems(modems):
            # Others may be the computer's own mobile modem, or a phone that is not here.
            paths = [path for path, p in modems
                     if p.get("Type") == "hfp" and CALLS in p.get("Interfaces", ())]
            calls, left = [], len(paths)
            for path, p in modems:
                if path in paths and HANDSFREE in p["Interfaces"]:
                    self._read_battery(path)
            if not left:
                return done({}, [])

            def got_calls(gateway, found):
                nonlocal left
                left -= 1
                for path, p in found:
                    number = p.get("LineIdentification", "")
                    if p.get("State") != "disconnected":
                        calls.append(Call(path, gateway, "" if number == "withheld" else number,
                                          p.get("Name", ""), p.get("State", "")))
                if not left:
                    done({p: address_of(p) for p in paths}, sorted(calls, key=lambda c: c.path))
            for path in paths:
                self._ask(path, CALLS, "GetCalls",
                          lambda found, gateway=path: got_calls(gateway, found), [])
        self._ask("/", NAME + ".Manager", "GetModems", got_modems, [])

    def _read_battery(self, path):
        """Apart from the calls, which do not wait for it."""
        def done(bus, result):
            try:
                level = bus.call_finish(result).unpack()[0].get("BatteryChargeLevel")
            except GLib.Error:
                return
            if level is not None and self.batteries.get(address_of(path)) != level * 20:
                self.batteries[address_of(path)] = level * 20
                self.emit("changed")
        self.bus.call(NAME, path, HANDSFREE, "GetProperties", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 5000, None, done)

    def _dial(self, number):
        return GLib.Variant("(ss)", (number, ""))  # "": hide the number as the phone does


def phone_service(session, system):
    """The service for calls on this computer. system is None in test mode."""
    if system and pipewire.version() < (1, 4):
        return OFono(system)
    return Telephony(session)
