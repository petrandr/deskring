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
        self.items = {}  # id: (label, callback), or None for a separator
        self.inside = {0: []}  # id: the ids in its menu
        self.ids = {}  # what it is: id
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
        """[(label, callback)]: no callback: greyed; a list of items: a menu of its own;
        None instead of an item: a separator."""
        before = self._shown()
        self.items, self.inside = {}, {0: []}

        def add(parent, items):
            for place, item in enumerate(items):
                # Each item keeps its own id, so that a click in a menu that has changed
                # meanwhile never lands on another one, such as another person to call.
                key = (parent, item[0] if item else place)
                i = self.ids.setdefault(key, len(self.ids) + 1)
                self.items[i] = item
                self.inside[parent].append(i)
                if item and isinstance(item[1], list):
                    self.inside[i] = []
                    add(i, item[1])
        add(0, items)
        if self._shown() != before:
            self.revision += 1
            self.bus.emit_signal(None, MENU_PATH, MENU, "LayoutUpdated",
                                 GLib.Variant("(ui)", (self.revision, 0)))

    def _shown(self):
        return self.inside, {i: item and bool(item[1]) for i, item in self.items.items()}

    def _get(self, _bus, _sender, _path, interface, name):
        if name == "Status":
            return GLib.Variant("s", "Active" if interface == ITEM else "normal")
        return self.properties[name]

    def _item(self, i):
        if i == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        if i not in self.items:
            return {}
        item = self.items[i]
        if item is None:
            return {"type": GLib.Variant("s", "separator")}
        # An underscore marks a shortcut key unless it is doubled.
        shown = {"label": GLib.Variant("s", item[0].replace("_", "__")),
                 "enabled": GLib.Variant("b", bool(item[1]))}
        if i in self.inside:
            shown["children-display"] = GLib.Variant("s", "submenu")
        return shown

    def _layout(self, i, depth):
        """With the menus inside it, depth levels down; -1: all."""
        return (i, self._item(i), [] if depth == 0 else [
            GLib.Variant("(ia{sv}av)", self._layout(child, depth - 1))
            for child in self.inside.get(i, [])])

    def _clicked(self, i, event):
        item = self.items.get(i)
        if event == "clicked" and item and callable(item[1]):
            GLib.idle_add(lambda: item[1]() and False)

    def _call(self, _bus, _sender, _path, _interface, method, args, invocation):
        args = args.unpack()
        result = None
        if method == "Activate":
            self.on_activate()
        elif method == "GetLayout":
            result = GLib.Variant("(u(ia{sv}av))",
                                  (self.revision, self._layout(args[0], args[1])))
        elif method == "GetGroupProperties":
            ids = args[0] or [0, *self.items]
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
