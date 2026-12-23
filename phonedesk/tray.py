"""Panel icon: a StatusNotifierItem with a com.canonical.dbusmenu menu.

Written on plain D-Bus because the usual library, libappindicator, needs GTK 3."""
from gi.repository import Gio, GLib

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
MENU = "com.canonical.dbusmenu"
ITEM_PATH, MENU_PATH = "/StatusNotifierItem", "/StatusNotifierItem/Menu"
XML = f"""<node>
<interface name="{ITEM}">
 <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
 <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
 <property name="IconName" type="s" access="read"/><property name="Menu" type="o" access="read"/>
 <property name="ItemIsMenu" type="b" access="read"/>
 <method name="Activate"><arg direction="in" type="i"/><arg direction="in" type="i"/></method>
 <method name="SecondaryActivate"><arg direction="in" type="i"/><arg direction="in" type="i"/></method>
</interface>
<interface name="{MENU}">
 <property name="Version" type="u" access="read"/><property name="Status" type="s" access="read"/>
 <property name="TextDirection" type="s" access="read"/>
 <property name="IconThemePath" type="as" access="read"/>
 <method name="GetLayout"><arg direction="in" type="i"/><arg direction="in" type="i"/>
  <arg direction="in" type="as"/><arg direction="out" type="u"/>
  <arg direction="out" type="(ia{{sv}}av)"/></method>
 <method name="GetGroupProperties"><arg direction="in" type="ai"/><arg direction="in" type="as"/>
  <arg direction="out" type="a(ia{{sv}})"/></method>
 <method name="GetProperty"><arg direction="in" type="i"/><arg direction="in" type="s"/>
  <arg direction="out" type="v"/></method>
 <method name="Event"><arg direction="in" type="i"/><arg direction="in" type="s"/>
  <arg direction="in" type="v"/><arg direction="in" type="u"/></method>
 <method name="EventGroup"><arg direction="in" type="a(isvu)"/>
  <arg direction="out" type="ai"/></method>
 <method name="AboutToShow"><arg direction="in" type="i"/><arg direction="out" type="b"/></method>
 <method name="AboutToShowGroup"><arg direction="in" type="ai"/><arg direction="out" type="ai"/>
  <arg direction="out" type="ai"/></method>
 <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface></node>"""


class Tray:
    def __init__(self, bus, app_id, title, icon, on_activate):
        self.bus, self.on_activate = bus, on_activate
        self.items = []  # (label, callback); no callback: greyed; None: a separator
        self.revision = 1
        self.properties = {
            "Category": GLib.Variant("s", "Communications"), "Id": GLib.Variant("s", app_id),
            "Title": GLib.Variant("s", title), "IconName": GLib.Variant("s", icon),
            "Menu": GLib.Variant("o", MENU_PATH), "ItemIsMenu": GLib.Variant("b", False),
            "Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
            "IconThemePath": GLib.Variant("as", [])}
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        for path, name in ((ITEM_PATH, ITEM), (MENU_PATH, MENU)):
            bus.register_object(path, info.lookup_interface(name), self._call, self._get, None)
        # Also registers again whenever the panel restarts.
        Gio.bus_watch_name_on_connection(bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                         lambda *_: self._register(), None)

    def _register(self):
        self.bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (ITEM_PATH,)), None, Gio.DBusCallFlags.NONE,
                      -1, None, None)

    def set_items(self, items):
        labels = [i and (i[0], bool(i[1])) for i in items]
        if labels != [i and (i[0], bool(i[1])) for i in self.items]:
            self.revision += 1
            self.bus.emit_signal(None, MENU_PATH, MENU, "LayoutUpdated",
                                 GLib.Variant("(ui)", (self.revision, 0)))
        self.items = items

    def _get(self, _bus, _sender, _path, interface, name):
        if name == "Status":
            return GLib.Variant("s", "Active" if interface == ITEM else "normal")
        return self.properties[name]

    def _item(self, i):
        if i == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        if not 0 < i <= len(self.items):
            return {}
        item = self.items[i - 1]
        if item is None:
            return {"type": GLib.Variant("s", "separator")}
        # An underscore marks a shortcut key unless it is doubled.
        return {"label": GLib.Variant("s", item[0].replace("_", "__")),
                "enabled": GLib.Variant("b", bool(item[1]))}

    def _clicked(self, i, event):
        if event == "clicked" and 0 < i <= len(self.items):
            item = self.items[i - 1]
            if item and item[1]:
                GLib.idle_add(lambda: item[1]() and False)

    def _call(self, _bus, _sender, _path, _interface, method, args, invocation):
        args = args.unpack()
        result = None
        if method == "Activate":
            self.on_activate()
        elif method == "GetLayout":
            children = [] if args[0] or args[1] == 0 else [
                GLib.Variant("(ia{sv}av)", (i, self._item(i), []))
                for i in range(1, len(self.items) + 1)]
            result = GLib.Variant("(u(ia{sv}av))", (
                self.revision, (args[0], self._item(args[0]), children)))
        elif method == "GetGroupProperties":
            ids = args[0] or range(len(self.items) + 1)
            result = GLib.Variant("(a(ia{sv}))", ([(i, self._item(i)) for i in ids],))
        elif method == "GetProperty":
            value = self._item(args[0]).get(args[1], GLib.Variant("s", ""))
            result = GLib.Variant("(v)", (value,))
        elif method == "Event":
            self._clicked(args[0], args[1])
        elif method == "EventGroup":
            for i, event, _data, _time in args[0]:
                self._clicked(i, event)
            result = GLib.Variant("(ai)", ([],))
        elif method == "AboutToShow":
            result = GLib.Variant("(b)", (False,))
        elif method == "AboutToShowGroup":
            result = GLib.Variant("(aiai)", ([], []))
        invocation.return_value(result)
