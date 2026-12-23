"""The Notifications tab and the window that pairs the phone's KDE Connect app."""
from datetime import datetime

from gi.repository import Adw, Gtk

MAX_SHOWN = 100


class NotificationRow(Gtk.ListBoxRow):
    def __init__(self, page, notification):
        super().__init__(activatable=False, selectable=False)
        self.page, self.draft, self.replying = page, "", False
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
            buttons = Adw.WrapBox(child_spacing=6, line_spacing=6, margin_top=6)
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

    def forget(self):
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


class PairDialog(Adw.Dialog):
    def __init__(self, app):
        super().__init__(title="Connect phone", content_width=380)
        self.app, self.link = app, app.link
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12,
                           margin_bottom=24, margin_start=18, margin_end=18)
        view = Adw.ToolbarView(content=self.box)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.error = ""
        self._handlers = [self.link.connect("changed", lambda *_: self._show()),
                          self.link.connect("pairing-failed", self._failed)]
        self.connect("closed", self._closed)
        self.link.look(True)
        self._show()

    def _closed(self, *_):
        for handler in self._handlers:
            self.link.disconnect(handler)
        self.link.look(False)

    def _failed(self, _link, text):
        self.error = text
        self._show()

    def _label(self, text, *css):
        self.box.append(Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER,
                                  css_classes=list(css)))

    def _buttons(self, *buttons):
        row = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        for label, css, run in buttons:
            button = Gtk.Button(label=label, css_classes=["pill", *css])
            button.connect("clicked", lambda _b, r=run: r())
            row.append(button)
        self.box.append(row)

    def _show(self):
        while child := self.box.get_first_child():
            self.box.remove(child)
        if self.link.paired:
            self._label(f"{self.link.paired['name']} is connected", "title-2")
            self._label("If nothing arrives, open KDE Connect on the phone and give it "
                        "access to notifications.")
            self._buttons(("Done", ["suggested-action"], self.close))
        elif self.link.pairing:
            peer, _time, key, asked = self.link.pairing
            self._label(peer.name, "title-2")
            self._label("Continue only if the phone shows this same code:")
            self._label(f"{key[:4]} {key[4:]}", "title-1", "monospace")
            if asked:
                self._buttons(("Cancel", [], self.link.cancel_pairing),
                              ("Codes match", ["suggested-action"], self.link.accept_pairing))
            else:
                self._label("Then accept the request on the phone.")
                self._buttons(("Cancel", [], self.link.cancel_pairing))
        else:
            self._label("Install KDE Connect from the Play Store and open it, with the phone "
                        "on the same Wi-Fi as this computer or as its hotspot.")
            if self.error:
                self._label(self.error, "error")
            phones = [p for p in self.link.found if p.type in ("phone", "tablet")]
            if phones:
                group = Adw.PreferencesGroup()
                for peer in phones:
                    row = Adw.ActionRow(title=peer.name, use_markup=False,
                                        subtitle=peer.address)
                    pair = Gtk.Button(label="Pair", valign=Gtk.Align.CENTER,
                                      css_classes=["suggested-action"])
                    pair.connect("clicked", lambda _b, p=peer: self._pair(p))
                    row.add_suffix(pair)
                    group.add(row)
                self.box.append(group)
            else:
                self.box.append(Adw.Spinner(height_request=32))
                self._label("Looking for your phone…", "dim-label")

    def _pair(self, peer):
        self.error = ""
        self.link.request_pairing(peer)
