"""A stand-in for BlueZ with a phone and paired earbuds, for a private bus."""
from gi.repository import Gio, GLib

from own_name import own_name
from deskring.phone.phones import (BLUEZ, CALLS_PROFILE, DEVICE, MEDIA_CHANNEL,
                                   MEDIA_PROFILE, TRANSPORT)

ADAPTER = "/org/bluez/hci0"
PHONE, BUDS = ADAPTER + "/dev_phone", ADAPTER + "/dev_buds"
OTHER = ADAPTER + "/dev_other"  # a second phone, see add_other()
ADDRESSES = {PHONE: "00:00:00:00:00:01", BUDS: "00:00:00:00:00:02", OTHER: "00:00:00:00:00:03"}
XML = """<node><interface name='org.freedesktop.DBus.ObjectManager'>
<method name='GetManagedObjects'><arg direction='out' type='a{oa{sa{sv}}}'/></method></interface>
<interface name='org.bluez.Adapter1'><method name='StartDiscovery'/><method name='StopDiscovery'/>
<method name='SetDiscoveryFilter'><arg direction='in' type='a{sv}'/></method>
<method name='RemoveDevice'><arg direction='in' type='o'/></method></interface>
<interface name='org.bluez.AgentManager1'>
<method name='RegisterAgent'><arg direction='in' type='o'/><arg direction='in' type='s'/></method>
<method name='RequestDefaultAgent'><arg direction='in' type='o'/></method>
<method name='UnregisterAgent'><arg direction='in' type='o'/></method></interface>
<interface name='org.bluez.Device1'><method name='Pair'/><method name='CancelPairing'/>
<method name='ConnectProfile'><arg direction='in' type='s'/></method>
<method name='Disconnect'/>
<method name='DisconnectProfile'><arg direction='in' type='s'/></method></interface>
<interface name='org.freedesktop.DBus.Properties'>
<method name='Set'><arg direction='in' type='s'/><arg direction='in' type='s'/>
<arg direction='in' type='v'/></method>
<method name='Get'><arg direction='in' type='s'/><arg direction='in' type='s'/>
<arg direction='out' type='v'/></method></interface></node>"""


class FakeBluez:
    """on_connect runs when the calling profile is connected."""
    def __init__(self, bus, paired=True, powered=True, on_connect=lambda: None):
        self.bus, self.on_connect = bus, on_connect
        self.error = ""  # name of the error to answer the next requests with
        self.message = "Not today"
        self.powered, self.searching, self.agent = powered, False, None
        self.passkey, self.pairing, self.answers, self.trusted = 12345, None, [], False
        self.default_agent = ""  # whom to ask about pairings the phone began
        self.busy, self.connected, self.asked = False, False, []  # connecting to the phone
        self.media, self.closed = {}, []  # channel -> device, and those asked to close
        self.alias = "laptop"
        self.devices = {BUDS: ["Test buds", "audio-headset", [], True]}
        self.visible = [PHONE, "Test phone", "phone", [CALLS_PROFILE], paired]
        if paired:
            self.appear()
        self.interfaces = interfaces = {i.name.rpartition(".")[2]: i
                      for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces}
        for path, names in (("/", ["ObjectManager"]), ("/org/bluez", ["AgentManager1"]),
                            (ADAPTER, ["Adapter1", "Properties"]),
                            (PHONE, ["Device1", "Properties"])):
            for name in names:
                bus.register_object(path, interfaces[name], self._method, None, None)
        own_name(bus, BLUEZ)

    def appear(self):
        self.devices[self.visible[0]] = self.visible[1:]
        self.changed()

    def add_other(self, paired=True):
        for name in ("Device1", "Properties"):
            self.bus.register_object(OTHER, self.interfaces[name], self._method, None, None)
        self.devices[OTHER] = ["Other phone", "phone", [CALLS_PROFILE], paired]
        self.changed()

    def changed(self):
        self.bus.emit_signal(None, ADAPTER, "org.freedesktop.DBus.Properties",
                             "PropertiesChanged", GLib.Variant("(sa{sv}as)", (
                                 "org.bluez.Adapter1", {}, [])))

    def _objects(self):
        objects = {path: {DEVICE: {
            "Paired": GLib.Variant("b", paired), "Name": GLib.Variant("s", name),
            "Address": GLib.Variant("s", ADDRESSES[path]),
            "Alias": GLib.Variant("s", name), "Icon": GLib.Variant("s", icon),
            "UUIDs": GLib.Variant("as", uuids)}}
            for path, (name, icon, uuids, paired) in self.devices.items()}
        objects[ADAPTER] = {"org.bluez.Adapter1": {
            "Powered": GLib.Variant("b", self.powered), "Name": GLib.Variant("s", "laptop"),
            "Alias": GLib.Variant("s", self.alias)}}
        for path, device in self.media.items():
            objects[path] = {TRANSPORT: {"UUID": GLib.Variant("s", MEDIA_CHANNEL),
                                         "Device": GLib.Variant("o", device)}}
        return GLib.Variant("(a{oa{sa{sv}}})", (objects,))

    def battery(self, level, new=False, device=PHONE):
        """As PipeWire announces it. None: the phone left."""
        path, name = "/org/freedesktop/pipewire/battery", "org.bluez.BatteryProvider1"
        own, objects = path + device, "org.freedesktop.DBus.ObjectManager"
        values = {"Percentage": GLib.Variant("y", level or 0), "Device": GLib.Variant("o", device)}
        if level is None:
            self.bus.emit_signal(None, path, objects, "InterfacesRemoved",
                                 GLib.Variant("(oas)", (own, [name])))
        elif new:
            self.bus.emit_signal(None, path, objects, "InterfacesAdded",
                                 GLib.Variant("(oa{sa{sv}})", (own, {name: values})))
        else:
            self.bus.emit_signal(None, own, "org.freedesktop.DBus.Properties",
                                 "PropertiesChanged", GLib.Variant("(sa{sv}as)", (
                                     name, values, [])))

    def open_media(self, device, number=0):
        self.media[f"{device}/fd{number}"] = device
        self.changed()

    def _method(self, _b, sender, path, _i, method, args, invocation):
        args = args.unpack()
        if method == "GetManagedObjects":
            return invocation.return_value(self._objects())
        if self.error:
            return invocation.return_dbus_error(self.error, self.message)
        if method == "Get":
            return invocation.return_value(GLib.Variant("(v)", (
                GLib.Variant("b", self.connected),)))
        if method in ("ConnectProfile", "Disconnect") and path == PHONE:
            self.asked.append(method)
            if method == "Disconnect":
                self.busy = False
            elif self.busy:
                return invocation.return_dbus_error("org.bluez.Error.InProgress",
                                                    "br-connection-busy")
        if method == "RemoveDevice":
            del self.devices[args[0]]
            self.changed()
        elif method == "RegisterAgent":
            self.agent = args[0]
        elif method == "RequestDefaultAgent":
            self.default_agent = sender
        elif method == "UnregisterAgent":
            self.agent = None
        elif method in ("StartDiscovery", "StopDiscovery"):
            self.searching = method == "StartDiscovery"
        elif method == "Set":
            if args[1] == "Powered":
                self.powered = args[2]
            elif args[1] == "Alias":
                self.alias = args[2] or "laptop"
            elif args[1] == "Trusted":
                self.trusted = args[2]
            self.changed()
        elif method == "DisconnectProfile":
            self.closed.append((path, args[0]))
            self.media = {c: d for c, d in self.media.items() if d != path}
            self.changed()
        elif method == "ConnectProfile" and args[0] == MEDIA_PROFILE:
            self.open_media(path)
        elif method == "ConnectProfile":
            self.on_connect()
        elif method == "Pair":
            self.pairing = invocation

            def answered(bus, result):
                try:
                    bus.call_finish(result)
                except GLib.Error:
                    self.answers.append(False)
                    return self.finish("org.bluez.Error.AuthenticationFailed")
                self.answers.append(True)
                self.finish()
            return self.bus.call(sender, self.agent, "org.bluez.Agent1", "RequestConfirmation",
                                 GLib.Variant("(ou)", (path, self.passkey)), None,
                                 Gio.DBusCallFlags.NONE, 60000, None, answered)
        elif method == "CancelPairing":
            self.finish("org.bluez.Error.AuthenticationCanceled")
        invocation.return_value(None)

    def ask_again(self, path, on_answer):
        """The phone removed the pairing and starts a new one."""
        def answered(bus, result):
            try:
                bus.call_finish(result)
                on_answer(True)
            except GLib.Error:
                on_answer(False)
        self.bus.call(self.default_agent, self.agent, "org.bluez.Agent1",
                      "RequestConfirmation", GLib.Variant("(ou)", (path, self.passkey)), None,
                      Gio.DBusCallFlags.NONE, 60000, None, answered)

    def finish(self, error=""):
        invocation, self.pairing = self.pairing, None
        if not invocation:
            return
        if error:
            return invocation.return_dbus_error(error, "Failed")
        self.devices[PHONE][3] = True
        invocation.return_value(None)
        self.changed()
