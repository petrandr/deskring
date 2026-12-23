"""The page shown instead of the app while it is locked."""
import os

from gi.repository import Adw, GLib, Gtk

ICON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "icon.svg")


class LockPage(Adw.Bin):
    def __init__(self, passcode, on_unlock):
        super().__init__()
        self.passcode, self.on_unlock = passcode, on_unlock
        self._timer = 0
        self.entry = Gtk.PasswordEntry(placeholder_text="Passcode", show_peek_icon=True,
                                       width_request=260, css_classes=["passcode"])
        self.button = Gtk.Button(label="Unlock", css_classes=["pill", "suggested-action"],
                                 halign=Gtk.Align.CENTER)
        self.message = Gtk.Label(css_classes=["error"], wrap=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      halign=Gtk.Align.CENTER)
        for child in (self.entry, self.message, self.button):
            box.append(child)
        icon = Gtk.Image(file=ICON, pixel_size=88, margin_bottom=8)
        title = Gtk.Label(label="PhoneDesk is locked", css_classes=["lock-title"])
        text = Gtk.Label(label="Incoming calls still come through", margin_bottom=16,
                         css_classes=["dim-label"])
        for child in (text, title, icon):
            box.prepend(child)
        box.set_valign(Gtk.Align.CENTER)
        box.set_margin_bottom(46)  # centred in the window, not below its header
        page = box
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.set_child(view)
        self.entry.connect("activate", self._try)
        self.button.connect("clicked", self._try)

    def reset(self):
        self.entry.set_text("")
        self.message.set_label("")
        self._show_wait()
        self.entry.grab_focus()

    def _try(self, *_):
        text = self.entry.get_text()
        if not text or self.passcode.wait():
            return
        self.entry.set_text("")
        if self.passcode.check(text):
            self.message.set_label("")
            self.on_unlock()
            return
        self.message.set_label("Wrong passcode")
        self._show_wait()
        self.entry.grab_focus()

    def _show_wait(self):
        def tick():
            left = self.passcode.wait()
            self.entry.set_sensitive(not left)
            self.button.set_sensitive(not left)
            if left:
                self.message.set_label(f"Too many tries. Wait {left} s.")
                return GLib.SOURCE_CONTINUE
            self.message.set_label("")
            self._timer = 0
            return GLib.SOURCE_REMOVE
        if self.passcode.wait() and not self._timer:
            self._timer = GLib.timeout_add(500, tick)
            tick()
