"""The Notifications tab and the window that pairs the phone's KDE Connect app."""
from datetime import datetime

from gi.repository import Adw, Gtk

from .compat import wrap_box
from .connect import Panel
from ..phone.link import available
from .radar import Radar

MAX_SHOWN = 100


class NotificationRow(Gtk.ListBoxRow):
    def __init__(self, page, notification):
        super().__init__(activatable=False, selectable=False)
        self.page = page
        self.draft, self.replying = page.drafts.pop(notification.id, ("", False))
        self.show(notification)

    def show(self, n):
        self.notification = n
        card = Gtk.Box(spacing=14, css_classes=["card", "notice"])
        card.append(Adw.Avatar(size=36, text=n.app, show_initials=True, valign=Gtk.Align.START))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        card.append(box)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=n.app, xalign=0, hexpand=True, ellipsize=3,
                             css_classes=["caption", "dim-label"]))
        when = datetime.fromtimestamp(n.time)
        today = when.date() == datetime.now().date()
        top.append(Gtk.Label(label=f"{when:%H:%M}" if today else f"{when.day} {when:%b %H:%M}",
                             css_classes=["caption", "dim-label", "numeric"]))
        if n.clearable:
            dismiss = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Dismiss",
                                 css_classes=["flat", "circular"])
            dismiss.connect("clicked", lambda *_: self.page.app.dismiss_notification(n.id))
            top.append(dismiss)
        box.append(top)
        if n.title:
            box.append(Gtk.Label(label=n.title, xalign=0, wrap=True, wrap_mode=2,
                                 css_classes=["heading"]))
        if n.text:
            box.append(Gtk.Label(label=n.text, xalign=0, wrap=True, wrap_mode=2, lines=12,
                                 ellipsize=3, selectable=True, can_focus=False))
        if n.reply_id or n.actions:
            buttons = wrap_box(child_spacing=6, line_spacing=6, margin_top=6)
            if n.reply_id:
                reply = Gtk.ToggleButton(label="Reply", active=self.replying)
                buttons.append(reply)
            for action in n.actions:
                button = Gtk.Button(label=action)
                button.connect("clicked", lambda _b, a=action: self.page.app.link.act(n, a))
                buttons.append(button)
            box.append(buttons)
        if n.reply_id:
            self.entry = Gtk.Entry(text=self.draft, placeholder_text="Write a reply",
                                   hexpand=True)
            send = Gtk.Button(label="Send", css_classes=["suggested-action"],
                              sensitive=bool(self.draft.strip()))
            line = Gtk.Box(spacing=6, margin_top=6, visible=self.replying)
            line.append(self.entry)
            line.append(send)
            # Kept across updates, so a new message does not wipe a half-written reply.
            def typed(entry):
                self.draft = entry.get_text()
                send.set_sensitive(bool(self.draft.strip()))
            self.entry.connect("changed", typed)
            self.entry.connect("activate", self._send)
            send.connect("clicked", self._send)

            def toggled(button):
                self.replying = button.get_active()
                line.set_visible(self.replying)
                if self.replying:
                    self.entry.grab_focus()
            reply.connect("toggled", toggled)
            box.append(line)
        had_focus = bool(self.get_focus_child())
        self.set_child(card)
        if had_focus and self.replying and n.reply_id:
            self.entry.grab_focus()
            self.entry.set_position(-1)

    def _send(self, *_):
        text = self.draft.strip()
        if not text:
            return
        if not self.page.app.link.reply(self.notification, text):
            return self.page.app.tell("Not sent: the phone is not connected")
        self.draft, self.replying = "", False
        self.show(self.notification)
        self.page.app.tell("Reply sent to the phone")


class NotificationsPage(Adw.Bin):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.rows = {}
        self.drafts = {}  # of rows that the phone is about to send again
        self.list = Gtk.ListBox(css_classes=["notices"], valign=Gtk.Align.START, margin_top=8,
                                selection_mode=Gtk.SelectionMode.NONE)
        self.list.set_sort_func(lambda a, b: (b.notification.time > a.notification.time)
                                - (b.notification.time < a.notification.time))
        self.clear = Gtk.Button(label="Dismiss all", halign=Gtk.Align.CENTER, margin_bottom=12,
                                css_classes=["pill"])
        self.clear.connect("clicked", lambda *_: [
            app.dismiss_notification(i) for i, r in list(self.rows.items())
            if r.notification.clearable])
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self.list)
        content.append(self.clear)
        self.connect_button = Gtk.Button(label="Connect phone", halign=Gtk.Align.CENTER,
                                         css_classes=["pill", "suggested-action"])
        self.connect_button.connect("clicked", lambda *_: app.pair_phone())
        self.empty = Adw.StatusPage(icon_name="preferences-system-notifications-symbolic",
                                    child=self.connect_button)
        self.stack = Gtk.Stack()
        self.stack.add_named(Gtk.ScrolledWindow(
            child=Adw.Clamp(child=content, maximum_size=760), hscrollbar_policy=Gtk.PolicyType.NEVER), "list")
        self.stack.add_named(self.empty, "empty")
        self.set_child(self.stack)
        self.update()

    def add(self, notification):
        row = self.rows.get(notification.id)
        if row:
            row.show(notification)
        else:
            row = self.rows[notification.id] = NotificationRow(self, notification)
            self.list.append(row)
            if len(self.rows) > MAX_SHOWN:
                self.remove(min(self.rows.values(), key=lambda r: r.notification.time)
                            .notification.id)
        self.list.invalidate_sort()
        self.update()

    def remove(self, key):
        row = self.rows.pop(key, None)
        if row:
            self.list.remove(row)
        self.update()

    def forget(self, coming_back=False):
        if coming_back:
            self.drafts.update({key: (row.draft, row.replying)
                                for key, row in self.rows.items() if row.draft})
        else:
            self.drafts = {}
        for key in list(self.rows):
            self.remove(key)

    def update(self):
        link = self.app.link
        self.stack.set_visible_child_name("list" if self.rows else "empty")
        self.clear.set_visible(any(r.notification.clearable for r in self.rows.values()))
        self.connect_button.set_visible(not link.paired)
        if not link.paired:
            self.empty.set_title("See your phone's notifications")
            self.empty.set_description("Uses the free KDE Connect app on the phone")
        elif link.connected:
            self.empty.set_title("No notifications")
            self.empty.set_description(f"Connected to {link.paired['name']}")
        else:
            self.empty.set_title("Phone not reachable")
            self.empty.set_description(
                f"{link.paired['name']} must be on the same Wi-Fi as this computer, or be "
                "its hotspot, with KDE Connect allowed to run in the background")


class PairPanel(Panel):
    """Pairs the KDE Connect app. The computer can be found only while this is shown."""
    def __init__(self, app):
        super().__init__()
        self.app, self.link = app, app.link
        self.error = ""
        self._handlers = []
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    @property
    def done(self):
        return bool(self.link.paired)

    def _start(self, *_):
        self._drawn, self.error = None, ""
        self._handlers = [self.link.connect("changed", lambda *_: self._show()),
                          self.link.connect("pairing-failed", self._failed)]
        if available():
            self.link.look(True)
        self._show()

    def _stop(self, *_):
        for handler in self._handlers:
            self.link.disconnect(handler)
        self._handlers = []
        self.link.look(False)

    def _failed(self, _link, text):
        self.error = text
        self._show()

    def _show(self):
        link, text = self.link, self.text
        if link.paired:
            self.draw("done", self.finished,
                      text(f"{link.paired['name']} is connected", "title-2"),
                      text("If nothing arrives, open KDE Connect on the phone and give it "
                           "access to notifications", "dim-label"))
        elif not available():
            self.draw("missing", text("This needs the openssl and glib-networking packages",
                                      "error"))
        elif link.pairing:
            peer, _time, key, asked = link.pairing
            if asked:
                self.draw(("code", key), *self.code(
                    peer.name, key, ("Cancel", [], link.cancel_pairing),
                    ("Codes match", ["suggested-action"], link.accept_pairing)))
            else:
                parts = self.code(peer.name, key, ("Cancel", [], link.cancel_pairing))
                self.draw(("code", key), *parts[:-1],
                          text("Then accept the request on the phone", "dim-label"), parts[-1])
        else:
            phones = [p for p in link.found if p.type in ("phone", "tablet")]
            self.draw(("search", self.error, tuple(id(p) for p in phones)),
                      lambda: Radar("preferences-system-notifications-symbolic",
                                    150 if phones else 200),
                      text("Choose your phone" if phones else "Looking for KDE Connect…",
                           "title-2"),
                      text(self.error, "error") if self.error else
                      text("Install KDE Connect from the Play Store and open it, with the phone "
                           "on the same Wi-Fi as this computer or as its hotspot", "dim-label"),
                      *([self.choices([(p.name, p.address, "Pair",
                                        lambda p=p: self._pair(p)) for p in phones])]
                        if phones else []))

    def _pair(self, peer):
        self.error = ""
        self.link.request_pairing(peer)
