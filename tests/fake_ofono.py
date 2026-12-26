"""A stand-in for oFono with one phone, for a private bus. Used like FakePhone."""
from gi.repository import Gio, GLib

NAME = "org.ofono"
PHONE = "/hfp/org/bluez/hci0/dev_02_00_00_00_00_01"
XML = """<node><interface name='org.ofono.Manager'>
<method name='GetModems'><arg type='a(oa{sv})' direction='out'/></method></interface>
<interface name='org.ofono.VoiceCallManager'>
<method name='GetCalls'><arg type='a(oa{sv})' direction='out'/></method>
<method name='Dial'><arg type='s'/><arg type='s'/><arg type='o' direction='out'/></method>
<method name='SwapCalls'/><method name='HoldAndAnswer'/>
<method name='SendTones'><arg type='s'/></method></interface>
<interface name='org.ofono.Handsfree'>
<method name='GetProperties'><arg type='a{sv}' direction='out'/></method></interface>
<interface name='org.ofono.VoiceCall'><method name='Answer'/><method name='Hangup'/>
</interface></node>"""


def _values(**values):
    return {k: GLib.Variant({bool: "b", list: "as"}.get(type(v), "s"), v)
            for k, v in values.items()}


class FakeOFono:
    def __init__(self, bus):
        self.bus, self.calls, self.regs, self.log = bus, {}, {}, []
        self.connected, self.n, self.battery = True, 0, 4
        self.xml = Gio.DBusNodeInfo.new_for_xml(XML)
        self._export("/", "Manager")
        self._export(PHONE, "VoiceCallManager")
        bus.register_object(PHONE, self.xml.lookup_interface(NAME + ".Handsfree"),
                            self._method, None, None)
        self.owner = Gio.bus_own_name_on_connection(
            bus, NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def _export(self, path, name):
        self.regs[path] = self.bus.register_object(
            path, self.xml.lookup_interface(f"{NAME}.{name}"), self._method, None, None)

    def _signal(self, path, interface, name, value):
        self.bus.emit_signal(None, path, f"{NAME}.{interface}", name, value)

    def _method(self, _b, _s, path, _i, method, args, invocation):
        if method == "GetModems":
            here = ["org.ofono.VoiceCallManager", "org.ofono.Handsfree"] if self.connected else []
            return invocation.return_value(GLib.Variant("(a(oa{sv}))", ([
                ("/sim_0", _values(Type="hardware", Powered=True,
                                   Interfaces=["org.ofono.VoiceCallManager"])),
                (PHONE, _values(Type="hfp", Powered=self.connected, Interfaces=here))],)))
        if method == "GetProperties":
            return invocation.return_value(GLib.Variant("(a{sv})", ({
                "BatteryChargeLevel": GLib.Variant("y", self.battery)},)))
        if method == "GetCalls":
            return invocation.return_value(GLib.Variant("(a(oa{sv}))", ([
                (p, _values(LineIdentification=number, State=state))
                for p, (number, state) in self.calls.items()],)))
        self.log.append((method, *args.unpack()))
        if method == "Dial":
            if args.unpack()[0] == "000":
                return invocation.return_dbus_error(NAME + ".Error.Failed", "Call refused")
            return invocation.return_value(
                GLib.Variant("(o)", (self.add(args.unpack()[0], "dialing"),)))
        if method == "Answer":
            self.state(path, "active")
        elif method == "Hangup":
            self.remove(path)
        elif method in ("SwapCalls", "HoldAndAnswer"):
            swap = {"active": "held", "held": "active", "waiting": "active"}
            for p, (_n, s) in list(self.calls.items()):
                self.state(p, swap.get(s, s))
        invocation.return_value(None)

    def set_battery(self, level):
        self.battery = level
        self._signal(PHONE, "Handsfree", "PropertyChanged", GLib.Variant(
            "(sv)", ("BatteryChargeLevel", GLib.Variant("y", level))))

    def add(self, number, state):
        self.n += 1
        path = f"{PHONE}/voicecall{self.n:02}"
        self.calls[path] = (number, state)
        self._export(path, "VoiceCall")
        self._signal(PHONE, "VoiceCallManager", "CallAdded", GLib.Variant(
            "(oa{sv})", (path, _values(LineIdentification=number, State=state))))
        return path

    def state(self, path, state):
        self.calls[path] = (self.calls[path][0], state)
        self._signal(path, "VoiceCall", "PropertyChanged", GLib.Variant(
            "(sv)", ("State", GLib.Variant("s", state))))

    def remove(self, path):
        self.state(path, "disconnected")  # as oFono does first
        del self.calls[path]
        self.bus.unregister_object(self.regs.pop(path))
        self._signal(PHONE, "VoiceCallManager", "CallRemoved", GLib.Variant("(o)", (path,)))

    def set_connected(self, connected):
        for path in list(self.calls):
            self.remove(path)
        self.connected = connected
        self._signal(PHONE, "Modem", "PropertyChanged", GLib.Variant(
            "(sv)", ("Powered", GLib.Variant("b", connected))))
