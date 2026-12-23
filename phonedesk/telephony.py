"""Client for PipeWire's Bluetooth telephony service (org.pipewire.Telephony)."""
from gi.repository import Gio, GLib, GObject

from .errors import error_text
from .tracker import Call

NAME = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
AG = NAME + ".AudioGateway1"
CALL = NAME + ".Call1"
MANAGER = "org.freedesktop.DBus.ObjectManager"


class Telephony(GObject.Object):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.available = False
        self.gateways = {}  # object path -> Bluetooth address
        self.calls = []
        self._busy = self._dirty = False
        self._epoch = 0
        bus.signal_subscribe(NAME, None, None, None, None,
                             Gio.DBusSignalFlags.NONE, lambda *_: self.refresh())
        Gio.bus_watch_name_on_connection(
            bus, NAME, Gio.BusNameWatcherFlags.NONE,
            lambda *_: self._appeared(), lambda *_: self._vanished())

    def _appeared(self):
        self.available = True
        self.refresh()

    def _vanished(self):
        self._epoch += 1
        self._busy = False
        self.available = False
        self.gateways, self.calls = {}, []
        self.emit("changed")

    # Every signal triggers a full re-read, so state cannot drift from the service.
    def refresh(self):
        if self._busy:
            self._dirty = True
            return
        self._busy, self._dirty = True, False
        epoch, found = self._epoch, {}

        def got_root(objects):
            found.update(objects)
            gateways = [p for p, i in objects.items() if AG in i]
            left = len(gateways)
            if not left:
                return finish()

            def got_calls(objects):
                nonlocal left
                found.update(objects)
                left -= 1
                if not left:
                    finish()
            for path in gateways:
                self._objects(path, got_calls)

        def finish():
            if epoch != self._epoch:
                return
            self._busy = False
            if self._dirty:
                return self.refresh()
            self.gateways = {p: i[AG].get("Address", "")
                             for p, i in found.items() if AG in i}
            self.calls = [
                Call(p, p.rsplit("/", 1)[0], i[CALL].get("LineIdentification", ""),
                     i[CALL].get("Name", ""), i[CALL].get("State", ""))
                for p, i in sorted(found.items()) if CALL in i]
            self.emit("changed")

        self._objects(ROOT, got_root)

    def _objects(self, path, callback):
        def done(bus, result):
            try:
                objects = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                objects = {}  # it went away between the signal and this read
            callback(objects)
        self.bus.call(NAME, path, MANAGER, "GetManagedObjects", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 5000, None, done)

    def _do(self, path, iface, method, args=None, on_error=None):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                if on_error:
                    on_error()
                self.emit("failed", error_text(error))
            self.refresh()
        self.bus.call(NAME, path, iface, method, args, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 15000, None, done)

    def dial(self, number):
        if not self.gateways:
            return self.emit("failed", "Your phone is not connected")
        self._do(next(iter(self.gateways)), AG, "Dial", GLib.Variant("(s)", (number,)))

    def answer(self, call):
        if call.state == "waiting":  # keep the current call, on hold
            self._do(call.gateway, AG, "HoldAndAnswer")
        else:
            self._do(call.path, CALL, "Answer")

    def hang_up(self, call, on_error=None):
        self._do(call.path, CALL, "Hangup", on_error=on_error)

    def swap(self, call):
        """Hold the active call, or resume the held one."""
        self._do(call.gateway, AG, "SwapCalls")

    def send_tone(self, call, tone):
        self._do(call.gateway, AG, "SendTones", GLib.Variant("(s)", (tone,)))
