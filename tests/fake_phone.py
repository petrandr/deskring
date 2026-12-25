"""A stand-in for PipeWire's telephony service. Use only on a private bus:
    dbus-run-session -- python3 tests/fake_phone.py
Commands on stdin: ring NUMBER, pickup, remote_hangup, disconnect, connect."""
import sys

from gi.repository import Gio, GLib

NAME = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
AG = ROOT + "/ag1"
OM = """<interface name='org.freedesktop.DBus.ObjectManager'>
<method name='GetManagedObjects'><arg direction='out' type='a{oa{sa{sv}}}'/></method>
<signal name='InterfacesAdded'><arg type='o'/><arg type='a{sa{sv}}'/></signal>
<signal name='InterfacesRemoved'><arg type='o'/><arg type='as'/></signal></interface>"""
AGI = f"""<interface name='{NAME}.AudioGateway1'>
<method name='Dial'><arg direction='in' type='s'/></method><method name='SwapCalls'/>
<method name='HoldAndAnswer'/><method name='SendTones'><arg direction='in' type='s'/></method>
</interface>"""
CALLI = f"<interface name='{NAME}.Call1'><method name='Answer'/><method name='Hangup'/></interface>"


class FakePhone:
    def __init__(self, bus):
        self.bus, self.calls, self.regs, self.log = bus, {}, {}, []
        self.connected = True
        self.n = self.silent = 0  # silent: how many questions to leave unanswered
        self._export(ROOT, OM)
        self._export(AG, OM + AGI)
        Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE, None, None)

    def _export(self, path, xml):
        node = Gio.DBusNodeInfo.new_for_xml(f"<node>{xml}</node>")
        self.regs[path] = [self.bus.register_object(path, i, self._method, None, None)
                           for i in node.interfaces]

    def _props(self, path):
        number, state = self.calls[path]
        return {NAME + ".Call1": {"LineIdentification": GLib.Variant("s", number),
                                  "Name": GLib.Variant("s", ""),
                                  "State": GLib.Variant("s", state)}}

    def _method(self, _b, _s, path, _i, method, args, invocation):
        if method == "GetManagedObjects" and self.silent:
            self.silent -= 1
            return
        if method == "GetManagedObjects":
            if path == ROOT:
                out = {AG: {NAME + ".AudioGateway1": {
                    "Address": GLib.Variant("s", "00:00:00:00:00:01")}}} if self.connected else {}
            else:
                out = {p: self._props(p) for p in self.calls}
            return invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (out,)))
        self.log.append((method, *args.unpack()))
        if method == "Dial":
            if args.unpack()[0] == "000":
                return invocation.return_dbus_error(NAME + ".Error.Failed", "Call refused")
            self.add(args.unpack()[0], "dialing")
        elif method == "Answer":
            self.state(path, "active")
        elif method == "Hangup":
            self.remove(path)
        elif method in ("SwapCalls", "HoldAndAnswer"):
            swap = {"active": "held", "held": "active", "waiting": "active"}
            for p, (_n, s) in list(self.calls.items()):
                self.state(p, swap.get(s, s))
        invocation.return_value(None)

    def add(self, number, state):
        self.n += 1
        path = f"{AG}/call{self.n}"
        self.calls[path] = (number, state)
        self._export(path, CALLI)
        self.bus.emit_signal(None, AG, "org.freedesktop.DBus.ObjectManager", "InterfacesAdded",
                             GLib.Variant("(oa{sa{sv}})", (path, self._props(path))))
        return path

    def state(self, path, state):
        self.calls[path] = (self.calls[path][0], state)
        self.bus.emit_signal(None, path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (
                                 NAME + ".Call1", {"State": GLib.Variant("s", state)}, [])))

    def remove(self, path):
        del self.calls[path]
        for reg in self.regs.pop(path):
            self.bus.unregister_object(reg)
        self.bus.emit_signal(None, AG, "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved",
                             GLib.Variant("(oas)", (path, [NAME + ".Call1"])))

    def set_connected(self, connected):
        self.connected = connected
        for path in list(self.calls):
            self.remove(path)
        args = (("InterfacesAdded", GLib.Variant("(oa{sa{sv}})", (AG, {
            NAME + ".AudioGateway1": {"Address": GLib.Variant("s", "00:00:00:00:00:01")}}))) if connected else
                ("InterfacesRemoved", GLib.Variant("(oas)", (AG, []))))
        self.bus.emit_signal(None, ROOT, "org.freedesktop.DBus.ObjectManager", *args)


if __name__ == "__main__":
    phone = FakePhone(Gio.bus_get_sync(Gio.BusType.SESSION))

    def command(*_):
        words = sys.stdin.readline().split()
        if not words:
            loop.quit()
            return False
        last = next(reversed(phone.calls), None)
        if words[0] == "ring":
            phone.add(words[1], "waiting" if phone.calls else "incoming")
        elif words[0] == "pickup":
            phone.state(last, "active")
        elif words[0] == "remote_hangup":
            phone.remove(last)
        else:
            phone.set_connected(words[0] == "connect")
        return True
    GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, command)
    loop = GLib.MainLoop()
    loop.run()
