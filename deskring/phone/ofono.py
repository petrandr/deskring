"""Calls through oFono (org.ofono), for Ubuntu 24.04.

PipeWire has its own telephony service only since 1.4. It was modelled on this one, so the
two differ mostly in how the calls are found. oFono notices by itself when the phone's
calling profile is connected, which phones.py asks BlueZ for."""
import re

from gi.repository import Gio, GLib

from ..audio import pipewire
from .telephony import Telephony
from .tracker import Call

NAME = "org.ofono"
CALLS = NAME + ".VoiceCallManager"
HANDSFREE = NAME + ".Handsfree"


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
