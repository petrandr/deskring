"""Finds and pairs a phone through BlueZ, so that Ubuntu's settings are not needed.

Searches only between start() and stop(). BlueZ asks the program that called Pair to
confirm the code, through the agent object exported here.

A phone that has removed the pairing starts a new one whenever the two connect while its
Bluetooth settings are open. listen() has BlueZ ask here about that too; without an
answer the phone would complain of a wrong PIN."""
from dataclasses import dataclass

from gi.repository import Gio, GLib, GObject

from .errors import error_text
from .phones import BLUEZ, DEVICE

ADAPTER, AGENT = "org.bluez.Adapter1", "org.bluez.Agent1"
AGENT_PATH = "/io/github/petrandr/Deskring/agent"
AGENT_XML = """<node><interface name='org.bluez.Agent1'>
<method name='Release'/><method name='Cancel'/>
<method name='RequestConfirmation'><arg direction='in' type='o'/><arg direction='in' type='u'/></method>
<method name='RequestAuthorization'><arg direction='in' type='o'/></method>
<method name='AuthorizeService'><arg direction='in' type='o'/><arg direction='in' type='s'/></method>
<method name='RequestPinCode'><arg direction='in' type='o'/><arg direction='out' type='s'/></method>
<method name='RequestPasskey'><arg direction='in' type='o'/><arg direction='out' type='u'/></method>
</interface></node>"""
ERRORS = {"AuthenticationCanceled": "Pairing was cancelled",
          "AuthenticationRejected": "Pairing was declined on the phone",
          "AuthenticationFailed": "The codes were not confirmed on both sides",
          "AuthenticationTimeout": "The phone did not answer in time",
          "ConnectionAttemptFailed": "The phone could not be reached. Keep its Bluetooth "
                                     "settings open and try again"}


@dataclass(frozen=True)
class Found:
    path: str
    address: str
    name: str
    paired: bool


class Bluetooth(GObject.Object):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "paired": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # A known phone wants to pair again: to answer(), or refuse with cancel().
        "asked": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # That came to nothing, so the phone does not know this computer.
        "lost": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.adapter, self.powered, self.phones = "", False, []
        self.known = False      # whether BlueZ has answered yet
        self.pairing = None     # the phone being paired
        self.again = None       # the phone to pair as soon as it is found once more
        self.code = None        # what to confirm; "" if the phone sent no code
        self._renewing = False  # the phone began it, see listen()
        self._known = None      # returns the phones that may
        self._question = None   # BlueZ's unanswered request for that
        self._running = self._searching = False
        self._signals, self._agent, self._pending = [], 0, 0

    @property
    def running(self):
        return self._running

    def start(self):
        if self._running or not self.bus:
            return
        self._running, self.known = True, False
        for signal in ("InterfacesAdded", "InterfacesRemoved", "PropertiesChanged"):
            self._signals.append(self.bus.signal_subscribe(
                BLUEZ, None, signal, None, None, Gio.DBusSignalFlags.NONE, self._on_signal))
        if not self._known:
            self._register()
        self._refresh()

    def listen(self, known):
        """From now on, known phones may pair again. known() returns them."""
        self._known = known
        if self.bus:  # again whenever Bluetooth restarts
            Gio.bus_watch_name_on_connection(
                self.bus, BLUEZ, Gio.BusNameWatcherFlags.NONE,
                lambda *_: self._register(default=True), None)

    def _register(self, default=False):
        if not self._agent:
            self._agent = self.bus.register_object(
                AGENT_PATH, Gio.DBusNodeInfo.new_for_xml(AGENT_XML).interfaces[0],
                self._asked, None, None)

        def done(_value, _name, _text):
            if default:
                self._call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent",
                           GLib.Variant("(o)", (AGENT_PATH,)))
        self._call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
                   GLib.Variant("(os)", (AGENT_PATH, "DisplayYesNo")), done)

    def stop(self):
        if not self._running:
            return
        self._running, self.again = False, None
        self.cancel()
        self._search(False)
        for signal in self._signals:
            self.bus.signal_unsubscribe(signal)
        self._signals = []
        if self._pending:
            GLib.source_remove(self._pending)
            self._pending = 0
        if not self._known:
            self._call("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent",
                       GLib.Variant("(o)", (AGENT_PATH,)))
            self.bus.unregister_object(self._agent)
            self._agent = 0

    def _call(self, path, interface, method, args=None, on_done=None, timeout=20000):
        def done(bus, result):
            name = text = ""
            try:
                value = bus.call_finish(result)
            except GLib.Error as error:
                value, text = None, error_text(error) or "Bluetooth did not answer"
                name = (Gio.DBusError.get_remote_error(error) or "").rpartition(".")[2]
            if on_done:
                on_done(value, name, text)
        self.bus.call(BLUEZ, path, interface, method, args, None,
                      Gio.DBusCallFlags.NONE, timeout, None, done)

    def _set(self, path, interface, name, value, on_done=None):
        self._call(path, "org.freedesktop.DBus.Properties", "Set",
                   GLib.Variant("(ssv)", (interface, name, value)), on_done)

    # What is around

    def _on_signal(self, *_):
        if not self._pending:
            self._pending = GLib.timeout_add(250, self._refresh_later)

    def _refresh_later(self):
        self._pending = 0
        self._refresh()
        return GLib.SOURCE_REMOVE

    def _refresh(self):
        def done(value, _name, _text):
            if not self._running:
                return
            objects = value.unpack()[0] if value else {}
            self.adapter, properties = self._pick_adapter(objects)
            self.powered = bool(properties.get("Powered"))
            self.phones = []
            for path, interfaces in sorted(objects.items()):
                d = interfaces.get(DEVICE)
                if (d and self.adapter and path.startswith(self.adapter + "/")
                        and d.get("Icon") == "phone" and (d.get("Paired") or d.get("Name"))):
                    self.phones.append(Found(path, d["Address"], d.get("Alias") or "Phone",
                                             bool(d.get("Paired"))))
            self.known = True
            if not self.powered:
                self._searching = False
            elif not self.pairing:
                self._search(True)
                for phone in self.phones:
                    if self.again and phone.address == self.again.address and not phone.paired:
                        self.pair(phone)
                        break
            self.emit("changed")
        self._call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                   on_done=done)

    @staticmethod
    def _pick_adapter(objects):
        """Its path and properties: one that is on, if the computer has several."""
        found = [(p, i[ADAPTER]) for p, i in objects.items() if ADAPTER in i]
        return min(found, key=lambda a: (not a[1].get("Powered"), a[0]), default=("", {}))

    # The name other devices see. BlueZ keeps it, apart from the computer's own name.

    def read_name(self, on_done):
        """Calls on_done(name, is_own): is_own if it is just the computer's name. The name
        is "" without Bluetooth."""
        self._read_name(lambda _path, name, own: on_done(name, own))

    def _read_name(self, on_done):
        if not self.bus:
            return on_done("", "", True)

        def done(value, _name, _text):
            path, properties = self._pick_adapter(value.unpack()[0] if value else {})
            name = properties.get("Alias", "")
            on_done(path, name, name == properties.get("Name", ""))
        self._call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                   on_done=done)

    def rename(self, name, on_done, only_if=None):
        """Calls on_done(error, name before, whether that was the computer's own).

        An empty name stands for the computer's own. only_if: the name it must have now."""
        def found(path, before, own):
            if not path:
                return on_done("This computer has no Bluetooth", before, own)
            if only_if is not None and before != only_if:
                return on_done("", before, own)
            self._set(path, ADAPTER, "Alias", GLib.Variant("s", name),
                      lambda _value, _name, text: on_done(text, before, own))
        self._read_name(found)

    def _search(self, on):
        if on == self._searching or not self.adapter:
            return
        self._searching = on
        if on:
            self._call(self.adapter, ADAPTER, "SetDiscoveryFilter",
                       GLib.Variant("(a{sv})", ({"Transport": GLib.Variant("s", "bredr")},)))
        self._call(self.adapter, ADAPTER, "StartDiscovery" if on else "StopDiscovery")

    def turn_on(self):
        def done(_value, _name, text):
            if text:
                self.emit("failed", "Bluetooth could not be turned on. Check that aeroplane "
                                    "mode is off")
        self._set(self.adapter, ADAPTER, "Powered", GLib.Variant("b", True), done)

    # Pairing

    def pair_again(self, phone):
        """For a phone that has removed the pairing: BlueZ pairs only what it does not
        know, so this side is removed too. Then the phone has to be found again."""
        def done(_value, name, text):
            if text and name != "DoesNotExist":
                self.again = None
                self.emit("failed", text)
            self._on_signal()
        self.again = phone
        self._call(self.adapter, ADAPTER, "RemoveDevice",
                   GLib.Variant("(o)", (phone.path,)), done)
        self.emit("changed")

    def pair(self, phone):
        if self.pairing:
            return
        self.pairing, self.again = phone, None
        self._search(False)  # searching slows the connection down
        self._set(self.adapter, ADAPTER, "Pairable", GLib.Variant("b", True))

        def done(_value, name, text):
            if self.pairing is not phone:
                return  # cancelled here
            self._end()
            if text and name != "AlreadyExists":
                self.emit("failed", ERRORS.get(name, text))
            else:
                # So that the phone may reconnect by itself later.
                self._set(phone.path, DEVICE, "Trusted", GLib.Variant("b", True))
                self.emit("paired", phone)
            self._on_signal()
        self._call(phone.path, DEVICE, "Pair", on_done=done, timeout=90000)
        self.emit("changed")

    def answer(self, yes):
        """Confirms, or not, that both sides show the same code."""
        question, self._question, self.code = self._question, None, None
        if question and yes:
            question.return_value(None)
        elif question:
            question.return_dbus_error("org.bluez.Error.Rejected", "Rejected")
        if self._renewing:
            self._renewed(yes)
        self.emit("changed")

    def _renewed(self, yes):
        phone, self.pairing, self._renewing = self.pairing, None, False
        self.emit("paired" if yes else "lost", phone)

    def cancel(self):
        if self._renewing:
            self.answer(False)
        elif self.pairing:
            phone = self.pairing
            self._end()
            self._call(phone.path, DEVICE, "CancelPairing")
            self._on_signal()
            self.emit("changed")

    def _end(self):
        self.pairing = None
        if self._question:
            self.answer(False)

    def _asked(self, _bus, _sender, _path, _interface, method, args, invocation):
        args = args.unpack()
        asks = method in ("RequestConfirmation", "RequestAuthorization")
        phone = next((p for p in self._known() if p.path == args[0]), None) if (
            asks and self._known and not self.pairing) else None
        if phone:
            self.pairing, self._renewing, self.again = phone, True, None
        ours = bool(self.pairing and args and args[0] == self.pairing.path)
        if method in ("Release", "Cancel"):
            self._question = self.code = None
            invocation.return_value(None)
            if self._renewing:
                self._renewed(False)
            self.emit("changed")
        elif ours and asks:
            self._question = invocation
            self.code = f"{args[1]:06}" if len(args) > 1 else ""
            self.emit("changed")
            if phone:
                self._search(False)
                self.emit("asked", phone)
        elif ours and method == "AuthorizeService":
            invocation.return_value(None)
        else:
            invocation.return_dbus_error("org.bluez.Error.Rejected", "Rejected")
