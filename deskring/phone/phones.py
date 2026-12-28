"""Paired phones, through BlueZ. Connects only the calling profile.

The phone adds its media sound by itself, as to any speaker; that is closed again."""
from dataclasses import dataclass
import sys
import time

from gi.repository import Gio, GLib, GObject

from .errors import error_text

BLUEZ = "org.bluez"
DEVICE = "org.bluez.Device1"
CALLS_PROFILE = "0000111f-0000-1000-8000-00805f9b34fb"  # Handsfree Audio Gateway
MEDIA_PROFILE = "0000110a-0000-1000-8000-00805f9b34fb"  # Audio Source: the phone's side
MEDIA_CHANNEL = "0000110b-0000-1000-8000-00805f9b34fb"  # Audio Sink: this computer's side
TRANSPORT = "org.bluez.MediaTransport1"
BATTERY = "org.bluez.BatteryProvider1"
KEY_MISSING = "key-missing"  # in BlueZ's error when the phone has removed the pairing
BUSY = "br-connection-busy"  # BlueZ has not finished an earlier attempt
BUSY_SECONDS = 30  # real attempts to reach an absent phone end well before
BUSY_PAUSE = 3
ERRORS = {BUSY: "this computer's Bluetooth is busy. Try again in a minute",
          "page-timeout": "it is out of range, or its Bluetooth is off",
          "adapter-not-powered": "Bluetooth is off on this computer"}


@dataclass(frozen=True)
class Phone:
    path: str
    address: str
    name: str


class Phones(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
                    "battery": (GObject.SignalFlags.RUN_FIRST, None, ()),
                    # BlueZ connected the calling profile
                    "reached": (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self, bus, media=False):
        """media: whether the phone may play its music and videos here"""
        super().__init__()
        self.media = media
        self._closing = set()  # media channels
        self.forgotten = set()  # addresses of phones that no longer know this computer
        self.bus = bus
        self.paired = []  # the chosen one first
        self.chosen = ""  # the address of the one to use, if there are several
        self._leaving = set()  # paths
        self._pending = 0
        self._connecting = {}  # path -> who wants to know of a failure
        self.batteries = {}  # device path -> percentage
        if bus:
            for signal in ("InterfacesAdded", "InterfacesRemoved", "PropertiesChanged"):
                bus.signal_subscribe(BLUEZ, None, signal, None, None,
                                     Gio.DBusSignalFlags.NONE, self._on_signal)
            # What PipeWire tells BlueZ. It takes that back as soon as the media channel is
            # closed (see _close_media), with the calls still connected: BlueZ's own Battery1
            # is gone by then, and here its going is not listened to.
            for signal, interface in (
                    ("InterfacesAdded", "org.freedesktop.DBus.ObjectManager"),
                    ("PropertiesChanged", "org.freedesktop.DBus.Properties")):
                bus.signal_subscribe(None, interface, signal, None,
                                     BATTERY if signal == "PropertiesChanged" else None,
                                     Gio.DBusSignalFlags.NONE, self._on_battery)
            self.refresh()

    def _on_signal(self, *_):
        if not self._pending:  # scanning produces bursts of signals
            self._pending = GLib.timeout_add(500, self._refresh_later)

    def _on_battery(self, _bus, _sender, _path, _interface, signal, args):
        values = args.unpack()[1]
        if signal == "InterfacesAdded":
            values = values.get(BATTERY, {})
        device, percentage = values.get("Device"), values.get("Percentage")
        if device and isinstance(percentage, int):
            self.batteries[device] = min(percentage, 100)
            self.emit("battery")

    def battery(self, address):
        """In steps of 20, or None: not known until the phone connects or it changes. Of a phone
        that left, it is the last one."""
        return next((self.batteries.get(p.path) for p in self.paired if p.address == address),
                    None)

    def _refresh_later(self):
        self._pending = 0
        self.refresh()
        return GLib.SOURCE_REMOVE

    def refresh(self):
        def done(bus, result):
            try:
                objects = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                objects = {}
            paired = []
            for path, interfaces in objects.items():
                d = interfaces.get(DEVICE, {})
                if (d.get("Paired") and d.get("Icon") == "phone"
                        and CALLS_PROFILE in d.get("UUIDs", [])):
                    paired.append(Phone(path, d["Address"], d.get("Alias", "Phone")))
            paired.sort(key=lambda p: p.address != self.chosen)
            self.forgotten &= {p.address for p in paired}
            if paired != self.paired:
                self.paired = paired
                self.emit("changed")
            self._close_media({path: i[TRANSPORT].get("Device") for path, i in objects.items()
                               if i.get(TRANSPORT, {}).get("UUID") == MEDIA_CHANNEL})
        self.bus.call(BLUEZ, "/", "org.freedesktop.DBus.ObjectManager",
                      "GetManagedObjects", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 5000, None, done)

    def _close_media(self, channels):
        self._closing &= set(channels)
        for channel, device in channels.items():
            if (not self.media and channel not in self._closing
                    and any(p.path == device for p in self.paired)):
                self._closing.add(channel)
                # The next one may have the same name.
                self._media_profile("DisconnectProfile", device,
                                    lambda c=channel: self._closing.discard(c))

    def _media_profile(self, method, path, on_done=lambda: None):
        def done(bus, result):
            try:
                bus.call_finish(result)
                on_done()
            except GLib.Error:
                pass  # not connected, or gone by itself
        self.bus.call(BLUEZ, path, DEVICE, method, GLib.Variant("(s)", (MEDIA_PROFILE,)),
                      None, Gio.DBusCallFlags.NONE, 20000, None, done)

    def set_media(self, on, connected=()):
        """connected: addresses of the phones that are here now"""
        self.media = on
        if not self.bus:
            return
        if on:
            for phone in self.paired:
                if phone.address in connected:
                    self._media_profile("ConnectProfile", phone.path)
        else:
            self._closing.clear()
            self.refresh()

    def name_for(self, address):
        return next((p.name for p in self.paired if p.address == address), "Phone")

    @property
    def wanted(self):
        """The chosen phone, or all of them if none was chosen or it is not paired any more."""
        return [p for p in self.paired if p.address == self.chosen] or self.paired

    def choose(self, address):
        self.chosen = address
        self.paired = sorted(self.paired, key=lambda p: p.address != address)

    def leave(self, address):
        """Ends the calling connection of a phone that made it by itself and is not wanted."""
        for phone in self.paired:
            if phone.address == address and phone.path not in self._leaving:
                self._leaving.add(phone.path)

                def done(bus, result, path=phone.path):
                    self._leaving.discard(path)
                    try:
                        bus.call_finish(result)
                    except GLib.Error:
                        pass  # it left by itself
                self.bus.call(BLUEZ, phone.path, DEVICE, "DisconnectProfile",
                              GLib.Variant("(s)", (CALLS_PROFILE,)), None,
                              Gio.DBusCallFlags.NONE, 20000, None, done)

    def forget_all(self, on_done):
        """Unpairs every phone, then calls on_done(error), with "" if all went well."""
        self.forget(self.paired, on_done)

    def forget(self, phones, on_done):
        waiting, errors = set(phones), []
        if not waiting:
            return on_done("")

        def forget(phone):
            def done(bus, result):
                try:
                    bus.call_finish(result)
                except GLib.Error as error:
                    if Gio.DBusError.get_remote_error(error) != BLUEZ + ".Error.DoesNotExist":
                        errors.append(error_text(error))
                waiting.discard(phone)
                if not waiting:
                    self.refresh()
                    on_done(errors[0] if errors else "")
            adapter = phone.path.rpartition("/")[0]
            self.bus.call(BLUEZ, adapter, "org.bluez.Adapter1", "RemoveDevice",
                          GLib.Variant("(o)", (phone.path,)), None,
                          Gio.DBusCallFlags.NONE, 20000, None, done)
        for phone in list(waiting):
            forget(phone)

    def lost(self, phone):
        """The phone no longer knows this computer."""
        self.forgotten.add(phone.address)
        self.emit("changed")

    @property
    def attempts(self):
        """Whether any phone is being connected to."""
        return bool(self._connecting)

    def connect_phone(self, phone, on_error=None):
        if phone.path in self._connecting:
            if on_error:
                self._connecting[phone.path].append(on_error)
            return
        self._connecting[phone.path] = [on_error] if on_error else []
        began = time.monotonic()
        here = cleared = False  # whether the phone was connected, and BlueZ told to give up

        def ask(method, args, on_done):
            self.bus.call(BLUEZ, phone.path, DEVICE, method, args, None,
                          Gio.DBusCallFlags.NONE, 40000, None, on_done)

        def attempt():
            ask("ConnectProfile", GLib.Variant("(s)", (CALLS_PROFILE,)), done)
            return GLib.SOURCE_REMOVE

        def busy(bus, result):
            """BlueZ 5.85 can stay "connecting" for days to a phone that is gone, and refuses
            every attempt until told to disconnect: github.com/bluez/bluez/issues/2989"""
            nonlocal here, cleared
            try:
                here = here or bus.call_finish(result).unpack()[0]
            except GLib.Error:
                here = True  # not known, so better left alone
            if time.monotonic() - began < BUSY_SECONDS:
                GLib.timeout_add(int(BUSY_PAUSE * 1000), attempt)
            elif here:
                finish(BUSY)
            else:
                cleared = True
                print("Bluetooth is stuck connecting to the phone: ending that attempt",
                      file=sys.stderr)
                ask("Disconnect", None, lambda *_: GLib.timeout_add(
                    int(BUSY_PAUSE * 1000), attempt))

        def done(bus, result):
            text = ""
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                text = error_text(error)
            if BUSY in text and not cleared:
                return self.bus.call(
                    BLUEZ, phone.path, "org.freedesktop.DBus.Properties", "Get",
                    GLib.Variant("(ss)", (DEVICE, "Connected")), None,
                    Gio.DBusCallFlags.NONE, 5000, None, busy)
            finish(text)

        def finish(text):
            waiting = self._connecting.pop(phone.path)
            if (KEY_MISSING in text) != (phone.address in self.forgotten) and (
                    not text or KEY_MISSING in text):
                self.forgotten ^= {phone.address}
                self.emit("changed")
            if text:
                text = next((t for key, t in ERRORS.items() if key in text), text)
                for on_error in waiting:
                    on_error(text)
            elif phone in self.wanted:
                self.emit("reached", phone.name)
        attempt()
