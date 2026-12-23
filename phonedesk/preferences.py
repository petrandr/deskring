from gi.repository import Adw, Gtk

LOCK_AFTER = (("1 minute", 1), ("5 minutes", 5), ("15 minutes", 15), ("30 minutes", 30),
              ("Only when closed or screen locks", 0))


class PasscodeDialog(Adw.Dialog):
    """Sets, changes or (remove=True) removes the passcode."""
    def __init__(self, passcode, on_done, remove=False):
        super().__init__(title="Remove passcode" if remove else
                         "Change passcode" if passcode.is_set else "Set passcode",
                         content_width=360)
        self.passcode, self.on_done, self.remove = passcode, on_done, remove
        group = Adw.PreferencesGroup()
        self.current = Adw.PasswordEntryRow(title="Current passcode")
        self.new = Adw.PasswordEntryRow(title="New passcode")
        self.again = Adw.PasswordEntryRow(title="New passcode again")
        rows = ([self.current] if passcode.is_set else []) + (
            [] if remove else [self.new, self.again])
        for row in rows:
            row.connect("entry-activated", self._save)
            group.add(row)
        self.error = Gtk.Label(css_classes=["error"], wrap=True)
        save = Gtk.Button(label="Remove" if remove else "Save", halign=Gtk.Align.CENTER,
                          css_classes=["pill", "destructive-action" if remove
                                       else "suggested-action"])
        save.connect("clicked", self._save)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12,
                      margin_bottom=24, margin_start=18, margin_end=18)
        for child in (group, self.error, save):
            box.append(child)
        view = Adw.ToolbarView(content=box)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.set_focus(rows[0])

    def _save(self, *_):
        if not self.remove and self.new.get_text() != self.again.get_text():
            return self.error.set_label("The new passcodes do not match")
        if self.passcode.is_set and not self.passcode.check(self.current.get_text()):
            wait = self.passcode.wait()
            return self.error.set_label(f"Too many tries. Wait {wait} s." if wait
                                        else "The current passcode is wrong")
        try:
            if self.remove:
                self.passcode.remove()
            else:
                self.passcode.set(self.new.get_text())
        except (ValueError, OSError) as error:
            return self.error.set_label(str(error))
        self.force_close()
        self.on_done()


class Preferences(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title="Preferences")
        self.app = app
        page = Adw.PreferencesPage()
        self.add(page)

        general = Adw.PreferencesGroup(title="General")
        page.add(general)
        for title, subtitle, value, changed in (
                ("Start at login", "Runs in the background, ready for calls",
                 app.autostart, app.set_autostart),
                ("Ring on this computer", "", app.config["ring"],
                 lambda on: app.set_option("ring", on)),
                ("Keep the phone connected", "Reconnects when the phone is in range",
                 app.config["auto-connect"], lambda on: app.set_option("auto-connect", on))):
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=value)
            row.connect("notify::active", lambda r, _p, f=changed: f(r.get_active()))
            general.add(row)

        phone = Adw.PreferencesGroup(title="Phone notifications")
        page.add(phone)
        self.phone = Adw.ActionRow(title="Phone", use_markup=False)
        self.phone_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.phone_button.connect("clicked", self._phone_clicked)
        self.phone.add_suffix(self.phone_button)
        phone.add(self.phone)
        text = Adw.SwitchRow(title="Show text while PhoneDesk is locked",
                             subtitle="Otherwise only the app's name is shown",
                             active=app.config["show-text"])
        text.connect("notify::active", lambda r, _p: app.set_option("show-text", r.get_active()))
        phone.add(text)
        handler = app.link.connect("changed", lambda *_: self._show_phone())
        self.connect("closed", lambda *_: app.link.disconnect(handler))
        self._show_phone()

        security = Adw.PreferencesGroup(
            title="Security", description="Hides contacts, recent calls and notifications, and "
            "prevents calling out. Incoming calls can always be answered.")
        page.add(security)
        self.passcode = Adw.ActionRow(title="Passcode")
        self.remove_button = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
        self.remove_button.connect("clicked", lambda *_: self._edit(remove=True))
        self.set_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.set_button.connect("clicked", lambda *_: self._edit())
        self.passcode.add_suffix(self.remove_button)
        self.passcode.add_suffix(self.set_button)
        security.add(self.passcode)
        self.after = Adw.ComboRow(title="Lock when unused for", model=Gtk.StringList.new(
            [label for label, _m in LOCK_AFTER]))
        minutes = [m for _l, m in LOCK_AFTER]
        if app.config["lock-after"] in minutes:
            self.after.set_selected(minutes.index(app.config["lock-after"]))
        self.after.connect("notify::selected", lambda r, _p: app.set_option(
            "lock-after", minutes[r.get_selected()]))
        security.add(self.after)
        self._update()

    def _show_phone(self):
        link = self.app.link
        self.phone.set_subtitle(
            "Not set up" if not link.paired else link.paired["name"]
            + (" · connected" if link.connected else " · not reachable"))
        self.phone_button.set_label("Unpair" if link.paired else "Connect")

    def _phone_clicked(self, *_):
        if self.app.link.paired:
            self.app.link.unpair()
        else:
            self.close()
            self.app.pair_phone()

    def _edit(self, remove=False):
        PasscodeDialog(self.app.passcode, self._changed, remove).present(self)

    def _changed(self):
        self._update()
        self.app.passcode_changed()

    def _update(self):
        on = self.app.passcode.is_set
        self.passcode.set_subtitle("On" if on else "Off: anyone at this computer can open the app")
        self.set_button.set_label("Change" if on else "Set")
        self.remove_button.set_visible(on)
        self.after.set_sensitive(on)
