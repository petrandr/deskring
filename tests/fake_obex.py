"""A stand-in for obexd with a phone's text messages, for a private bus."""
from gi.repository import Gio, GLib

from own_name import own_name
from deskring.phone.messages import OBEX, text_of

SESSION = "/org/bluez/obex/client/session1"
XML = """<node><interface name='org.bluez.obex.Client1'>
<method name='CreateSession'><arg direction='in' type='s'/><arg direction='in' type='a{sv}'/>
<arg direction='out' type='o'/></method>
<method name='RemoveSession'><arg direction='in' type='o'/></method></interface>
<interface name='org.bluez.obex.MessageAccess1'>
<method name='SetFolder'><arg direction='in' type='s'/></method>
<method name='ListMessages'><arg direction='in' type='s'/><arg direction='in' type='a{sv}'/>
<arg direction='out' type='a{oa{sv}}'/></method>
<method name='PushMessage'><arg direction='in' type='s'/><arg direction='in' type='s'/>
<arg direction='in' type='a{sv}'/><arg direction='out' type='o'/>
<arg direction='out' type='a{sv}'/></method></interface>
<interface name='org.bluez.obex.Message1'>
<method name='Get'><arg direction='in' type='s'/><arg direction='in' type='b'/>
<arg direction='out' type='o'/><arg direction='out' type='a{sv}'/></method></interface>
<interface name='org.freedesktop.DBus.Properties'>
<method name='Get'><arg direction='in' type='s'/><arg direction='in' type='s'/>
<arg direction='out' type='v'/></method>
<method name='Set'><arg direction='in' type='s'/><arg direction='in' type='s'/>
<arg direction='in' type='v'/></method></interface></node>"""


class FakeObex:
    def __init__(self, bus):
        self.bus, self.log, self.pushed = bus, [], []
        self.messages = {}  # path -> [folder, address, name, text, time, read, type]
        self.refuse = self.broken = self.deaf = False
        self.session = False
        self.interfaces = {i.name.rpartition(".")[2]: i
                           for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces}
        self._export("/org/bluez/obex", "Client1")
        self._export(SESSION, "MessageAccess1", "Properties")
        self._export(SESSION + "/transfer1", "Properties")
        own_name(bus, OBEX)

    def _export(self, path, *names):
        for name in names:
            self.bus.register_object(path, self.interfaces[name], self._method, None, None)

    def add(self, folder, address, text, when, name="", read=True, kind="sms-gsm", report=False):
        path = f"{SESSION}/message{len(self.messages) + 1}"
        self.messages[path] = [folder, address, name, text, when, read, kind]
        self._export(path, "Message1", "Properties")
        if report:
            self.bus.emit_signal(None, "/", "org.freedesktop.DBus.ObjectManager",
                                 "InterfacesAdded", GLib.Variant("(oa{sa{sv}})", (
                                     path, {OBEX + ".Message1": {}})))
        return path

    def _listed(self, path):
        folder, address, name, text, when, read, kind = self.messages[path]
        side = "Recipient" if folder == "sent" else "Sender"
        plain = "".join(c for c in text if c <= "\uffff")  # as Android does
        cut = plain.replace("\n", "").encode()[:255].decode("utf-8", "ignore")
        return {"Subject": GLib.Variant("s", cut), "Timestamp": GLib.Variant("s", when),
                side: GLib.Variant("s", name), side + "Address": GLib.Variant("s", address),
                "Read": GLib.Variant("b", read), "Type": GLib.Variant("s", kind),
                "Size": GLib.Variant("q", len(text.encode("utf-16-le")) // 2)}

    def _method(self, _b, _s, path, _i, method, args, invocation):
        args = args.unpack()
        self.log.append((method, *args[:2]))

        def fail(name="Failed"):
            invocation.return_dbus_error(f"{OBEX}.Error.{name}", "Not today")
        transfer = GLib.Variant("(oa{sv})", (SESSION + "/transfer1", {}))
        if method == "CreateSession":
            if self.refuse:
                return fail()
            self.session = True
            return invocation.return_value(GLib.Variant("(o)", (SESSION,)))
        if method == "RemoveSession":
            self.session = False
        elif not self.session:
            return fail("NotFound")
        elif method == "ListMessages" and self.deaf:
            return fail()
        elif method == "ListMessages":
            found = sorted((p for p, m in self.messages.items() if m[0] == args[0]),
                           key=lambda p: self.messages[p][4], reverse=True)
            return invocation.return_value(GLib.Variant("(a{oa{sv}})", (
                {p: self._listed(p) for p in found[args[1]["Offset"]:][:args[1]["MaxCount"]]},)))
        elif method == "PushMessage":
            if self.broken:
                return fail()
            with open(args[0], "rb") as f:
                self.pushed.append((args[1], f.read()))
            return invocation.return_value(transfer)
        elif method == "Get" and path in self.messages:
            text = self.messages[path][3].replace("\n", "\r\n")
            with open(args[0], "wb") as f:
                f.write(f"BEGIN:BMSG\r\nBEGIN:MSG\r\n{text}\r\nEND:MSG\r\nEND:BMSG\r\n".encode())
            return invocation.return_value(transfer)
        elif method == "Get":
            return invocation.return_value(GLib.Variant("(v)", (
                GLib.Variant("s", "complete"),)))
        elif method == "Set" and self.broken:
            return fail()
        elif method == "Set":
            self.messages[path][5] = args[2]
        invocation.return_value(None)

    def deliver(self, when, report=True):
        """The phone sends what it was given, and lists it."""
        data = self.pushed[-1][1]
        number = data.split(b"TEL:")[1].split(b"\r\n")[0].decode()
        return self.add("sent", number, text_of(data), when, report=report)
