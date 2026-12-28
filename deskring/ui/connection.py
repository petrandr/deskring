"""The window that tells how the phone is connected and what came from it."""
from gi.repository import Adw, Gtk

from ..audio import headphones, pipewire
from ..phone.ofono import RESTART
from ..words import battery_text


def many(count, what):
    return f"{count} {what}{'' if count == 1 else 's'}"


class ConnectionDialog(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title="Connection", content_width=460, content_height=600)
        self.app, self.rows = app, {}
        page = Adw.PreferencesPage()
        self.add(page)
        self.phones, self.phone_rows, self.shown = Adw.PreferencesGroup(title="Phones"), [], None
        page.add(self.phones)
        for title, description, rows in (
                ("Bluetooth", "For calls, contacts and text messages",
                 ("Phone", "Status", "Battery", "Contacts and calls", "Text messages",
                  "Music and videos", "Calls in headphones", "Phone's address")),
                ("Wi-Fi", "For the phone's notifications, through KDE Connect and encrypted",
                 ("Phone", "Status", "Battery", "Phone's address")),
                ("This computer", "", ("Bluetooth name", "KDE Connect name"))):
            group = Adw.PreferencesGroup(title=title, description=description)
            page.add(group)
            for name in rows:
                row = Adw.ActionRow(title=name, use_markup=False, subtitle_selectable=True,
                                    css_classes=["property"])
                group.add(row)
                self.rows[title, name] = row
        self.buttons = {}
        for part, run in (("Bluetooth", app.banner_clicked), ("Wi-Fi", app.pair_phone)):
            button = Gtk.Button(label="Connect", valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda _b, run=run: (self.force_close(), run()))
            self.rows[part, "Status"].add_suffix(button)
            self.buttons[part] = button
        self._set("This computer", "Bluetooth name", "")
        app.bluetooth.read_name(
            lambda name, _own: self._set("This computer", "Bluetooth name", name))
        self._set("This computer", "KDE Connect name", app.link.name)
        self.again = Gtk.Button(label="Ask again", valign=Gtk.Align.CENTER)
        self.again.connect("clicked", lambda *_: (app.forget_how_it_sounded(), self._show()))
        self.rows["Bluetooth", "Calls in headphones"].add_suffix(self.again)
        self.objects = pipewire.dump()
        messages = app.messages
        handlers = [(app, app.connect("state-changed", self._show)),
                    (app.phones, app.phones.connect("changed", self._show)),
                    (messages, messages.connect("changed", self._show))]
        self.connect("closed", lambda *_: [o.disconnect(h) for o, h in handlers])
        self._show()

    def _set(self, part, name, text):
        row = self.rows[part, name]
        row.set_subtitle(text)
        row.set_visible(bool(text))

    def _show_phones(self):
        app = self.app
        used, calling = app.phone_address, bool(app.telephony.calls)
        shown = used, calling, tuple(app.phones.paired)
        if shown == self.shown:
            return
        self.shown = shown
        for row in self.phone_rows:
            self.phones.remove(row)
        self.phone_rows = []
        self.phones.set_visible(bool(app.phones.paired))
        self.phones.set_description("End the call to change the phone" if calling else
                                    "Deskring uses one at a time and leaves the others alone")

        def add(row):
            self.phones.add(row)
            self.phone_rows.append(row)

        def button(what, run, **options):
            found = Gtk.Button(valign=Gtk.Align.CENTER, sensitive=not calling, **options)
            found.connect("clicked", lambda *_: run())
            what.add_suffix(found)
        for phone in sorted(app.phones.paired, key=lambda p: (p.name.casefold(), p.address)):
            row = Adw.ActionRow(title=phone.name, use_markup=False,
                                subtitle="In use" if phone.address == used else "")
            row.add_prefix(Gtk.Image(icon_name="phone-symbolic"))
            if phone.address != used:
                button(row, lambda p=phone: app.switch_phone(p.address), label="Use",
                       tooltip_text=f"Use {phone.name} for calls and messages")
            button(row, lambda p=phone: self._remove(p), icon_name="user-trash-symbolic",
                   css_classes=["flat"], tooltip_text=f"Remove {phone.name}")
            add(row)
        another = Adw.ActionRow(title="Use another phone", use_markup=False)
        another.add_prefix(Gtk.Image(icon_name="list-add-symbolic"))
        button(another, lambda: (self.force_close(), app.connect_phone_dialog(another=True)),
               label="Connect")
        add(another)

    def _remove(self, phone):
        dialog = Adw.AlertDialog(
            heading=f"Remove {phone.name}?",
            body="It is removed from this computer's Bluetooth, and has to be paired again to be "
            "used here. Your preferences and recordings stay. Nothing on the phone is deleted.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, answer: (
            answer == "remove" and not self.app.locked and self.app.remove_phone(phone)))
        dialog.present(self)

    def _show(self, *_):
        self._show_phones()
        app, link = self.app, self.app.link
        address = next(iter(app.telephony.gateways.values()), "")
        paired = app.phones.paired
        self._set("Bluetooth", "Phone", app.phones.name_for(address) if address
                  else paired[0].name if paired else "")
        self._set("Bluetooth", "Status", "Connected" if address
                  else RESTART if app.restart
                  else f"Connecting to {app.connecting}…" if app.connecting
                  else "Not connected" if paired else "No phone paired")
        self.buttons["Bluetooth"].set_visible(
            not address and not app.connecting and not app.restart)
        self._set("Bluetooth", "Phone's address", address or (
            paired[0].address if paired else ""))
        level, charging, exact = app.battery() or (None, False, False)
        text = "" if level is None else battery_text(level, exact).capitalize()
        self._set("Bluetooth", "Battery", "" if exact or not text else
                  f"{text}. The exact level comes with phone notifications")
        self._set("Wi-Fi", "Battery", text + (", charging" if charging else "") if exact else "")
        book = app.book
        self._set("Bluetooth", "Contacts and calls", "Loading…" if app.syncing else
                  f"{many(len(book.contacts), 'phone number')} and "
                  f"{many(len(book.history), 'recent call')}, loaded at {app.synced_at:%H:%M}"
                  if app.synced_at else app.sync_result or "Not loaded")
        state, count = app.messages.state, len(app.messages.found)
        self._set("Bluetooth", "Text messages",
                  "Off in Preferences" if not app.config["messages"]
                  else "The phone did not share them" if state == "failed"
                  else "Loading…" if state == "loading"
                  else f"{many(count, 'message')} loaded" if count or state == "ready"
                  else "Not loaded")
        self._set("Bluetooth", "Music and videos", "Play on this computer"
                  if app.config["media-sound"] else "Stay on the phone")
        found = headphones.connected(self.objects, address).values()
        self._set("Bluetooth", "Calls in headphones",
                  headphones.summary(found, app.config["headphones"], bool(address)))
        self.again.set_visible(bool(app.config["headphones"]))
        peer = link.connected
        self._set("Wi-Fi", "Phone", link.paired["name"] if link.paired else "")
        self._set("Wi-Fi", "Status", "Connected" if peer
                  else "Not reachable: the phone must be on the same Wi-Fi" if link.paired
                  else "Not set up")
        self.buttons["Wi-Fi"].set_visible(not link.paired)
        self._set("Wi-Fi", "Phone's address", peer.address if peer else "")
