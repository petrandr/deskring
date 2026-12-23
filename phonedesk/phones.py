"""Paired phones, through BlueZ. Connects only the calling profile."""
from dataclasses import dataclass

from gi.repository import Gio, GLib, GObject

from .errors import error_text

BLUEZ = "org.bluez"
DEVICE = "org.bluez.Device1"
CALLS_PROFILE = "0000111f-0000-1000-8000-00805f9b34fb"  # Handsfree Audio Gateway


@dataclass(frozen=True)
class Phone:
    path: str
    address: str
    name: str


class Phones(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.paired = []
        self._pending = 0
        self._connecting = set()
        if bus:
            for signal in ("InterfacesAdded", "InterfacesRemoved", "PropertiesChanged"):
                bus.signal_subscribe(BLUEZ, None, signal, None, None,
                                     Gio.DBusSignalFlags.NONE, self._on_signal)
            self.refresh()

    def _on_signal(self, *_):
        if not self._pending:  # scanning produces bursts of signals
            self._pending = GLib.timeout_add(500, self._refresh_later)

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
            if paired != self.paired:
                self.paired = paired
                self.emit("changed")
        self.bus.call(BLUEZ, "/", "org.freedesktop.DBus.ObjectManager",
                      "GetManagedObjects", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 5000, None, done)

    def name_for(self, address):
        return next((p.name for p in self.paired if p.address == address), "Phone")

    def connect_phone(self, phone, on_error=None):
        if phone.path in self._connecting:
            return
        self._connecting.add(phone.path)

        def done(bus, result):
            self._connecting.discard(phone.path)
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                if on_error:
                    on_error(error_text(error))
        self.bus.call(BLUEZ, phone.path, DEVICE, "ConnectProfile",
                      GLib.Variant("(s)", (CALLS_PROFILE,)), None,
                      Gio.DBusCallFlags.NONE, 40000, None, done)
