"""Client for PipeWire's Bluetooth telephony service (org.pipewire.Telephony).
ofono.py has the one for older versions of Ubuntu."""
from gi.repository import Gio, GLib, GObject

from .errors import error_text
from .tracker import Call

NAME = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
AG = NAME + ".AudioGateway1"
CALL = NAME + ".Call1"
MANAGER = "org.freedesktop.DBus.ObjectManager"
TIMEOUT = 5000  # ms
TRIES = 5  # reads without an answer, until the calls count as gone
AGAIN = 1000  # ms


def _no_answer(error):
    """The service is there and did not answer in time: that says nothing about the calls."""
    return error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT) or any(
        error.matches(Gio.DBusError.quark(), code) for code in (
            Gio.DBusError.NO_REPLY, Gio.DBusError.TIMEOUT, Gio.DBusError.TIMED_OUT))


class Telephony(GObject.Object):
    # The service, and its interfaces for one call and for a phone
    NAME, CALL, GATEWAY = NAME, CALL, AG
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # "dial" or "answer": it was done here and not on the phone
        "asked": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.available = False
        self.gateways = {}  # object path -> Bluetooth address
        self.calls = []
        self.only = ""  # the address of the phone to use, or "" for any
        self.others = {}  # like gateways: phones that connected, but are not to be used
        self._found = {}, []
        self.batteries = {}  # Bluetooth address -> percentage, where the service knows it
        self._busy = self._dirty = False
        self._epoch = 0
        self._unanswered, self._tries = False, 0
        bus.signal_subscribe(self.NAME, None, None, None, None,
                             Gio.DBusSignalFlags.NONE, lambda *_: self.refresh())
        Gio.bus_watch_name_on_connection(
            bus, self.NAME, Gio.BusNameWatcherFlags.NONE,
            lambda *_: self._appeared(), lambda *_: self._vanished())

    def _appeared(self):
        self.available = True
        self.refresh()

    def _vanished(self):
        self._epoch += 1
        self._busy, self._tries = False, 0
        self.available = False
        self._take({}, [])

    def use(self, address):
        """From now on only the phone with this address, or any if it is ""."""
        if address != self.only:
            self.only = address
            self._take(*self._found)

    def _take(self, gateways, calls):
        self._found = gateways, calls
        self.gateways = {p: a for p, a in gateways.items() if self.only in ("", a)}
        self.others = {p: a for p, a in gateways.items() if p not in self.gateways}
        self.calls = [c for c in calls if c.gateway not in self.others]
        self.emit("changed")

    # Every signal triggers a full re-read, so state cannot drift from the service.
    def refresh(self):
        if self._busy:
            self._dirty = True
            return
        self._busy, self._dirty, self._unanswered = True, False, False
        epoch = self._epoch

        def done(gateways, calls):
            if epoch != self._epoch:
                return
            self._busy = False
            if self._unanswered and self._tries < TRIES:
                self._tries += 1
                GLib.timeout_add(AGAIN, lambda: epoch == self._epoch and self.refresh() and False)
                return
            if not self._unanswered:
                self._tries = 0
            if self._dirty:
                return self.refresh()
            self._take(gateways, calls)
        self._read(done)

    def _read(self, done):
        """Calls done({gateway path: Bluetooth address}, [Call])."""
        found = {}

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
            done({p: i[AG].get("Address", "") for p, i in found.items() if AG in i},
                 [Call(p, p.rsplit("/", 1)[0], i[CALL].get("LineIdentification", ""),
                       i[CALL].get("Name", ""), i[CALL].get("State", ""))
                  for p, i in sorted(found.items()) if CALL in i])

        self._objects(ROOT, got_root)

    def _objects(self, path, callback):
        self._ask(path, MANAGER, "GetManagedObjects", callback, {})

    def _ask(self, path, iface, method, callback, nothing):
        def done(bus, result):
            try:
                value = bus.call_finish(result).unpack()[0]
            except GLib.Error as error:
                value = nothing  # it went away between the signal and this read
                self._unanswered = self._unanswered or _no_answer(error)
            callback(value)
        self.bus.call(self.NAME, path, iface, method, None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, TIMEOUT, None, done)

    def _do(self, path, iface, method, args=None, on_error=None):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                if on_error:
                    on_error()
                self.emit("failed", error_text(error))
            self.refresh()
        self.bus.call(self.NAME, path, iface, method, args, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 15000, None, done)

    def dial(self, number):
        if not self.gateways:
            return self.emit("failed", "Your phone is not connected")
        self.emit("asked", "dial")
        self._do(next(iter(self.gateways)), self.GATEWAY, "Dial", self._dial(number))

    def _dial(self, number):
        return GLib.Variant("(s)", (number,))

    def answer(self, call):
        self.emit("asked", "answer")
        if call.state == "waiting":  # keep the current call, on hold
            self._do(call.gateway, self.GATEWAY, "HoldAndAnswer")
        else:
            self._do(call.path, self.CALL, "Answer")

    def hang_up(self, call, on_error=None):
        self._do(call.path, self.CALL, "Hangup", on_error=on_error)

    def swap(self, call):
        """Hold the active call, or resume the held one."""
        self._do(call.gateway, self.GATEWAY, "SwapCalls")

    def send_tone(self, call, tone):
        self._do(call.gateway, self.GATEWAY, "SendTones", GLib.Variant("(s)", (tone,)))
