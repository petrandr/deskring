"""The pulsing circles shown while PhoneDesk searches, connects or loads."""
from gi.repository import Gtk


class Radar(Gtk.Overlay):
    """Moved entirely by CSS, so it stops with the desktop's "Reduce animation"."""
    def __init__(self, icon="phone-symbolic", size=220):
        super().__init__(halign=Gtk.Align.CENTER, css_classes=["radar"],
                         accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.set_child(Gtk.Box(width_request=size, height_request=size))
        for name, share in (("wave", 1), ("wave late", 1), ("ring outer", .72),
                            ("ring middle", .6), ("ring inner", .48)):
            side = round(size * share)
            self.add_overlay(Gtk.Box(
                width_request=side, height_request=side, halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER, css_classes=name.split()))
        side = round(size * .34)
        self.icon = Gtk.Image(icon_name=icon, pixel_size=round(size * .15), hexpand=True)
        core = Gtk.Box(width_request=side, height_request=side, halign=Gtk.Align.CENTER,
                       valign=Gtk.Align.CENTER, css_classes=["core"])
        core.append(self.icon)
        self.add_overlay(core)

    def finish(self):
        """Comes to rest with a tick."""
        self.icon.set_from_icon_name("object-select-symbolic")
        self.add_css_class("done")
