"""What Ubuntu 24.04's GTK 4.14 and libadwaita 1.5 do not have yet. With newer ones, all of
this is theirs. And, at the end, what other desktops do not have."""
import re

from gi.repository import Adw, GObject, Gtk


def old_style(text, dark):
    """The stylesheet without CSS variables, colour mixing and dark mode of its own."""
    def named(found):
        return found[1].replace("-", "_")

    def block(found):
        colors = re.findall(r"--([\w-]+):\s*([^;]+);", found[1])
        return "\n".join(f"@define-color {n.replace('-', '_')} {v};" for n, v in colors)

    def mixed(found):
        color, share, other = found[1], int(found[2]) / 100, found[3]
        return (f"alpha({color}, {share:g})" if other == "transparent"
                else f"mix({other}, {color}, {share:g})")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"@media \(prefers-color-scheme: dark\) \{(\s*:root \{[^}]*\}\s*)\}",
                  r"\1" if dark else "", text)
    text = re.sub(r":root \{([^}]*)\}", block, text)
    text = re.sub(r"var\(--([\w-]+)\)", lambda found: "@" + named(found), text)
    return re.sub(r"color-mix\(in srgb,\s*(\S+)\s+(\d+)%,\s*([^\s()]+)\)", mixed, text)


def load_style(provider, path, style):
    """Loads the stylesheet, and follows style, the Adw.StyleManager, to dark and back."""
    if hasattr(Gtk, "InterfaceColorScheme"):
        provider.load_from_path(path)

        def follow(*_):
            provider.set_property("prefers-color-scheme", Gtk.InterfaceColorScheme.DARK
                                  if style.get_dark() else Gtk.InterfaceColorScheme.LIGHT)
    else:
        with open(path) as f:
            text = f.read()

        def follow(*_):
            provider.load_from_string(old_style(text, style.get_dark()))
    style.connect("notify::dark", follow)
    follow()


def spinner(**options):
    if hasattr(Adw, "Spinner"):
        return Adw.Spinner(**options)
    return Gtk.Spinner(spinning=True, **options)


class _WrapLayout(Gtk.LayoutManager):
    __gtype_name__ = "DeskringWrapLayout"

    def __init__(self, across, down, align):
        super().__init__()
        self.across, self.down, self.align = across, down, align

    def _lines(self, widget, width):
        """[[(child, width)]], each line within the width if possible."""
        lines, used = [[]], 0
        child = widget.get_first_child()
        while child:
            if child.should_layout():
                least, wanted = child.measure(Gtk.Orientation.HORIZONTAL, -1)[:2]
                wanted = max(least, min(wanted, width))
                if lines[-1] and used + self.across + wanted > width:
                    lines.append([])
                    used = 0
                used += wanted + (self.across if lines[-1] else 0)
                lines[-1].append((child, wanted))
            child = child.get_next_sibling()
        return lines

    @staticmethod
    def _height(line):
        return max((c.measure(Gtk.Orientation.VERTICAL, w)[1] for c, w in line), default=0)

    def do_get_request_mode(self, _widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget, orientation, for_size):
        if orientation == Gtk.Orientation.VERTICAL:
            lines = self._lines(widget, for_size if for_size >= 0 else 1 << 20)
            height = sum(map(self._height, lines)) + self.down * (len(lines) - 1)
            return height, height, -1, -1
        sizes, child = [], widget.get_first_child()
        while child:
            if child.should_layout():
                sizes.append(child.measure(orientation, -1)[:2])
            child = child.get_next_sibling()
        return (max((least for least, _w in sizes), default=0),
                sum(w for _l, w in sizes) + self.across * max(0, len(sizes) - 1), -1, -1)

    def do_allocate(self, widget, width, _height, _baseline):
        y = 0
        for line in self._lines(widget, width):
            height = self._height(line)
            free = width - sum(w for _c, w in line) - self.across * (len(line) - 1)
            x = int(max(0, free) * self.align)
            for child, wanted in line:
                child.size_allocate(_rectangle(x, y, wanted, height), -1)
                x += wanted + self.across
            y += height + self.down


def _rectangle(x, y, width, height):
    from gi.repository import Gdk
    place = Gdk.Rectangle()
    place.x, place.y, place.width, place.height = x, y, width, height
    return place


def wrap_box(child_spacing=0, line_spacing=0, align=0.0, **options):
    """A row of widgets that goes on below when it is full."""
    if hasattr(Adw, "WrapBox"):
        return Adw.WrapBox(child_spacing=child_spacing, line_spacing=line_spacing,
                           align=align, **options)
    box = Gtk.Box(**options)
    box.set_layout_manager(_WrapLayout(child_spacing, line_spacing, align))
    return box


class _Choice(Gtk.Box):
    """Stands in for Adw.ToggleGroup."""
    __gtype_name__ = "DeskringChoice"
    active_name = GObject.Property(type=str, default="")

    def __init__(self, **options):
        super().__init__(**options)
        self.add_css_class("linked")
        self.buttons = {}
        self.connect("notify::active-name", lambda *_: self._show())

    def _show(self):
        if self.active_name in self.buttons:
            self.buttons[self.active_name].set_active(True)

    def add_choice(self, name, label):
        button = Gtk.ToggleButton(label=label, group=next(iter(self.buttons.values()), None))
        button.connect("toggled", lambda b: b.get_active() and self.set_active_name(name))
        self.buttons[name] = button
        self.append(button)

    def get_active_name(self):
        return self.active_name

    def set_active_name(self, name):
        if name != self.active_name:
            self.active_name = name


def choice(options, active, **properties):
    """One of [(name, label)], with an active-name property."""
    if hasattr(Adw, "ToggleGroup"):
        group = Adw.ToggleGroup(css_classes=["round"], **properties)
        for name, label in options:
            group.add(Adw.Toggle(name=name, label=label))
    else:
        group = _Choice(**properties)
        for name, label in options:
            group.add_choice(name, label)
    group.set_active_name(active)
    return group


def icon_theme(name):
    """The icon theme to use where the desktop asks for "name". Others, such as KDE's
    Breeze, lack some of the icons that Deskring shows."""
    return name if (name or "").startswith(("Adwaita", "Yaru")) else "Adwaita"
