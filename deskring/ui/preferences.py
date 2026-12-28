from datetime import datetime

from gi.repository import Adw, Gio, GLib, GObject, Gtk

from ..audio import sounds
from ..away import CLEAR_AFTER
from ..edition import DEV, NAME, OTHER_NAME
from ..reminders import time_text
from .mictest import MicrophoneTest

LOCK_AFTER = (("1 minute", 1), ("5 minutes", 5), ("15 minutes", 15), ("30 minutes", 30),
              ("Only when closed or screen locks", 0))


DURING_MEETINGS = (("Do nothing", ""), ("Silent", "silent"), ("Do not disturb", "quiet"))
APPEARANCES = (("Same as system", "system"), ("Light", "light"), ("Dark", "dark"))


class WarningDialog(Adw.AlertDialog):
    """A warning whose safe answer is the default, and what closing it means. The other
    answer can be given only after some seconds, if wait is set."""
    def __init__(self, heading, text, points, stay, go, on_go, wait=0):
        super().__init__(heading=heading, body=text, prefer_wide_layout=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      css_classes=["warning-points"])
        for point in points:
            line = Gtk.Box(spacing=12)
            line.append(Gtk.Image(icon_name="dialog-warning-symbolic", valign=Gtk.Align.START))
            line.append(Gtk.Label(label=point, xalign=0, wrap=True, hexpand=True))
            box.append(line)
        self.set_extra_child(box)
        self.add_response("stay", stay)
        self.add_response("go", go)
        self.set_response_appearance("stay", Adw.ResponseAppearance.SUGGESTED)
        self.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_default_response("stay")
        self.set_close_response("stay")
        self.connect("response", lambda _d, answer: on_go(answer == "go"))
        self.go, self.left, self._timer = go, wait, 0
        if wait:
            self._count()
            self._timer = GLib.timeout_add(1000, self._tick)
            self.connect("closed", lambda *_: self._timer and GLib.source_remove(self._timer))

    def _count(self):
        self.set_response_label("go", f"{self.go} ({self.left})" if self.left else self.go)
        self.set_response_enabled("go", not self.left)

    def _tick(self):
        self.left -= 1
        self._count()
        if self.left:
            return GLib.SOURCE_CONTINUE
        self._timer = 0
        return GLib.SOURCE_REMOVE


def recording_warning(on_answer):
    return WarningDialog(
        "Recording calls can be illegal", "Before you turn it on, check the law where you are "
        "and where the other person is.", (
            "Many countries require you to tell the other person, or to get their consent, "
            "before you record.",
            "Recording without it can lead to fines, claims for damages or criminal charges.",
            "Deskring does not tell the other person. That is up to you, on every call.",
            "Recordings are not encrypted, and you are responsible for how they are kept and "
            "shared."),
        # Short: with the count, a longer one would widen the window until it is over.
        "Don't Enable", "Enable", on_answer, wait=5)


def passcode_warning(on_answer):
    return WarningDialog(
        "Remove the passcode?", "Deskring will no longer lock. Anyone who can use this "
        "computer while you are logged in will be able to:", (
            "Read your text messages, including codes from banks and other services.",
            "Send messages and make calls from your number, at your cost.",
            "See your contacts, calls and phone notifications, and play your recordings."),
        "Keep Passcode", "Remove…", on_answer, wait=5)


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


class ResetDialog(Adw.AlertDialog):
    """Confirms a reset. Asks for the passcode, which the reset removes."""
    def __init__(self, app, on_done):
        phones = " and ".join(p.name for p in app.phones.paired)
        recordings = len(app.recordings.all())
        super().__init__(
            heading=f"Reset {NAME}?",
            body=(f"{phones} will be disconnected and forgotten in this computer's Bluetooth"
                  + (f", so {OTHER_NAME} loses it too. " if DEV else ". ")
                  if phones else "")
            + "Notifications are unpaired, and your preferences, passcode and Start at login "
            "are cleared. Nothing on the phone is deleted."
            + (f"\n\nYour {recordings} call recordings will be deleted for good."
               if recordings > 1 else "\n\nYour call recording will be deleted for good."
               if recordings else ""))
        self.app, self.on_done = app, on_done
        self.add_response("cancel", "Cancel")
        self.add_response("reset", "Reset")
        self.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        self.set_close_response("cancel")
        self.entry = None
        if app.passcode.is_set:
            self.entry = Gtk.PasswordEntry(placeholder_text="Passcode", show_peek_icon=True)
            self.entry.connect("changed", lambda e: self.set_response_enabled(
                "reset", bool(e.get_text())))
            self.set_response_enabled("reset", False)
            self.set_extra_child(self.entry)
        self.connect("response", self._answered)

    def _answered(self, _dialog, answer):
        if answer != "reset" or self.app.locked:
            return
        if self.entry and not self.app.passcode.check(self.entry.get_text()):
            wait = self.app.passcode.wait()
            return self.on_done(f"Too many tries. Wait {wait} s." if wait
                                else "Wrong passcode. Nothing was reset.")
        if self.app.telephony.calls:
            return self.on_done("End the call first. Nothing was reset.")
        self.app.reset(lambda error: self.on_done(
            error and f"Bluetooth could not forget the phone: {error}. Your settings were kept."))


class SoundRow(Adw.ComboRow):
    """Chooses the sound of calls or messages, plays it, and takes the user's own file."""
    def __init__(self, app, kind, title, tell):
        super().__init__(title=title, use_markup=False)
        self.app, self.kind, self.tell = app, kind, tell
        self.button = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["flat"])
        self.button.connect("clicked", self._clicked)
        self.add_suffix(self.button)
        self._playing(False)
        self._show()
        self.connect("notify::selected", self._selected)

    def _show(self):
        self.keys = [key for _label, key in sounds.CHOICES[self.kind]]
        labels = [label for label, _key in sounds.CHOICES[self.kind]]
        if self.kind in self.app.config["own-sounds"]:
            self.keys.append(sounds.OWN)
            labels.append(self.app.config["own-sounds"][self.kind])
        self.keys.append(None)
        self.filling = True
        self.set_model(Gtk.StringList.new([*labels, "Choose a file…"]))
        self._select()

    def _select(self):
        choice = self.app.config[self.kind]
        self.filling = True
        self.set_selected(self.keys.index(choice) if choice in self.keys else 0)
        self.filling = False
        self.button.set_sensitive(choice != "none")

    def _selected(self, *_):
        if self.filling:
            return
        key = self.keys[self.get_selected()]
        if key is None:
            self._select()  # until a file is chosen
            return self._ask()
        self.app.set_option(self.kind, key)
        self._select()
        self._play()

    def _playing(self, playing):
        self.playing = playing
        self.button.set_icon_name("media-playback-stop-symbolic" if playing
                                  else "media-playback-start-symbolic")
        self.button.set_tooltip_text("Stop" if playing else "Listen")

    def _play(self):
        turn = self.turn = object()  # an earlier sound may end after this one began
        self._playing(self.app.sound.play(
            sounds.path(self.kind, self.app.config[self.kind]),
            lambda: self.turn is turn and self._playing(False)))

    def _clicked(self, *_):
        if self.playing:
            self.app.sound.stop_playing()
        else:
            self._play()

    def _ask(self):
        kinds = Gtk.FileFilter(name="Sound files")
        kinds.add_mime_type("audio/*")
        kinds.add_mime_type("application/ogg")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(kinds)

        def chosen(dialog, result):
            try:
                self.use(dialog.open_finish(result))
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.tell(f"Could not open: {error.message}")
        Gtk.FileDialog(title=f"Choose a {self.get_title().lower()}",
                       filters=filters).open(self.app.window, None, chosen)

    def use(self, file):
        def done(error):
            self.set_sensitive(True)
            if error:
                return self.tell(error)
            self._show()
            if self.get_mapped():
                self._play()
        self.set_sensitive(False)
        self.app.set_own_sound(self.kind, file.get_uri(),
                               GLib.path_get_basename(file.get_parse_name())[:60], done)


class Preferences(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title="Preferences")
        self.app = app
        page = Adw.PreferencesPage()
        self.add(page)

        general = Adw.PreferencesGroup(title="General")
        page.add(general)
        name = Adw.EntryRow(title="Your name", text=app.config["name"], show_apply_button=True)
        name.connect("apply", lambda r: app.set_option("name", r.get_text().strip()[:40]))
        general.add(name)
        looks = [key for _l, key in APPEARANCES]
        look = Adw.ComboRow(title="Appearance", model=Gtk.StringList.new(
            [label for label, _k in APPEARANCES]))
        if app.config["appearance"] in looks:
            look.set_selected(looks.index(app.config["appearance"]))
        look.connect("notify::selected", lambda r, _p: app.set_option(
            "appearance", looks[r.get_selected()]))
        general.add(look)
        for title, subtitle, value, changed in (
                ("Start at login", "Runs in the background, ready for calls",
                 app.autostart, app.set_autostart),
                ("Pause music during calls", "Videos too. They continue after the call",
                 app.config["pause-media"], lambda on: app.set_option("pause-media", on)),
                ("Echo cancellation", "Keeps the other person from hearing themselves",
                 app.config["echo-cancel"], lambda on: app.set_option("echo-cancel", on))):
            if title != "Start at login" or not DEV:
                general.add(self._switch(title, subtitle, value, changed))

        self.sounds = Adw.PreferencesGroup(
            title="Sounds", description="You can use your own files. Deskring keeps the first "
            "30 seconds for the ringtone, and 10 for the message sound. Silent, in the sidebar, "
            "turns both off.")
        page.add(self.sounds)

        def tell(text):
            self.add_toast(Adw.Toast(title=text, use_markup=False))
        self.ringtone = SoundRow(app, "ringtone", "Ringtone", tell)
        self.message_sound = SoundRow(app, "message-sound", "Message sound", tell)
        self.sounds.add(self.ringtone)
        self.sounds.add(self.message_sound)
        self.sounds.add(self._switch("Keypad sounds", "", app.config["key-sounds"],
                                     lambda on: app.set_option("key-sounds", on)))
        test = Adw.ActionRow(title="Test your microphone",
                             subtitle="Hear what others hear, without calling anyone")
        button = Gtk.Button(label="Test", valign=Gtk.Align.CENTER)
        button.connect("clicked", lambda *_: MicrophoneTest(app).present(self))
        test.add_suffix(button)
        self.sounds.add(test)
        self.connect("closed", lambda *_: app.sound.stop_playing())

        quiet = Adw.PreferencesGroup(
            title="Do not disturb", description="No ringing, windows or banners from Deskring. "
            "Calls and messages are still listed. The phone itself is not silenced.")
        page.add(quiet)
        daily = self._switch("Every day", "", app.config["quiet-daily"],
                             lambda on: app.set_option("quiet-daily", on))
        quiet.add(daily)
        times = [f"{m // 60:02}:{m % 60:02}" for m in range(0, 24 * 60, 30)]
        for title, key in (("From", "quiet-from"), ("To", "quiet-to")):
            row = Adw.ComboRow(title=title, model=Gtk.StringList.new(times))
            if app.config[key] in times:
                row.set_selected(times.index(app.config[key]))
            row.connect("notify::selected", lambda r, _p, k=key: app.set_option(
                k, times[r.get_selected()]))
            daily.bind_property("active", row, "sensitive", GObject.BindingFlags.SYNC_CREATE)
            quiet.add(row)
        quiet.add(self._switch(
            "Favorites get through", "Their calls ring and their messages show as usual",
            app.config["quiet-favorites"], lambda on: app.set_option("quiet-favorites", on)))

        self.meetings = Adw.PreferencesGroup(title="Meetings")
        page.add(self.meetings)
        during = Adw.ComboRow(
            title="During meetings", subtitle="Your own Silent and Do not disturb stay as they "
            "were afterwards", model=Gtk.StringList.new([text for text, _m in DURING_MEETINGS]))
        modes = [mode for _t, mode in DURING_MEETINGS]
        during.set_selected(modes.index(app.config["meetings"])
                            if app.config["meetings"] in modes else 0)
        during.connect("notify::selected", lambda r, _p: (
            app.set_option("meetings", modes[r.get_selected()]), self._show_meetings()))
        self.meetings.add(during)
        self.others = self._switch(
            "Only with other people", "Off: also time that you blocked for yourself",
            app.config["meetings-others"], lambda on: (
                app.set_option("meetings-others", on), self._show_meetings()))
        self.meetings.add(self.others)
        reading = app.meetings.connect("changed", self._show_meetings)
        self.connect("closed", lambda *_: app.meetings.disconnect(reading))
        self._show_meetings()

        bluetooth = Adw.PreferencesGroup(title="Bluetooth")
        page.add(bluetooth)
        self.name = Adw.EntryRow(title="This computer's Bluetooth name", sensitive=False,
                                 show_apply_button=True)
        self.name.connect("apply", self._rename)
        bluetooth.add(self.name)
        bluetooth.add(self._switch(
            "Text messages", "Read and send the phone's SMS here",
            app.config["messages"], lambda on: app.set_option("messages", on)))
        bluetooth.add(self._switch(
            "Play the phone's media here", "Music and videos, besides calls",
            app.config["media-sound"], lambda on: app.set_option("media-sound", on)))
        bluetooth.add(self._switch(
            "Keep the phone connected", "Reconnects when the phone is in range",
            app.config["auto-connect"], lambda on: app.set_option("auto-connect", on)))
        bluetooth.set_description("All your Bluetooth devices see the name; a phone may keep "
                                  "showing the old one for a while. Leave it empty to go back "
                                  "to the original.")
        self._show_name()

        phone = Adw.PreferencesGroup(title="Phone notifications")
        page.add(phone)
        self.phone = Adw.ActionRow(title="Phone", use_markup=False)
        self.phone_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.phone_button.connect("clicked", self._phone_clicked)
        self.phone.add_suffix(self.phone_button)
        phone.add(self.phone)
        text = Adw.SwitchRow(title="Show text while Deskring is locked",
                             subtitle="Otherwise only the app's name is shown",
                             active=app.config["show-text"])
        text.connect("notify::active", lambda r, _p: app.set_option("show-text", r.get_active()))
        phone.add(text)
        handler = app.link.connect("changed", lambda *_: self._show_phone())
        self.connect("closed", lambda *_: app.link.disconnect(handler))
        self._show_phone()

        replies = Adw.PreferencesGroup(
            title="Quick replies", description="Offered when you decline a call with a message. "
            "Your operator may charge for each one.")
        page.add(replies)
        for i, text in enumerate(app.config["replies"]):
            row = Adw.EntryRow(title=f"Reply {i + 1}", text=text, show_apply_button=True)
            row.connect("apply", self._set_reply, i)
            replies.add(row)

        recording = Adw.PreferencesGroup(title="Call recording")
        page.add(recording)
        self.recording = self._switch(
            "Allow recording calls", "Adds a Record button to the call window. Nothing is "
            "recorded until you press it.", app.config["recording"], self._set_recording)
        recording.add(self.recording)

        security = Adw.PreferencesGroup(
            title="Security", description="Hides contacts, recent calls and notifications, and "
            "prevents calling out. Incoming calls can always be answered.")
        page.add(security)
        self.passcode = Adw.ActionRow(title="Passcode")
        self.remove_button = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
        self.remove_button.connect("clicked", lambda *_: passcode_warning(
            lambda remove: remove and self._edit(remove=True)).present(self))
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
        self.away = self._switch(
            "Lock when the phone disconnects", "After a minute, so that a short dropout does "
            "not lock Deskring", app.config["away-lock"],
            lambda on: app.set_option("away-lock", on))
        security.add(self.away)
        clear = Adw.ComboRow(
            title="Clear phone data after disconnecting",
            subtitle="Messages, contacts, calls and notifications",
            model=Gtk.StringList.new([label for label, _m in CLEAR_AFTER]))
        times = [m for _l, m in CLEAR_AFTER]
        if app.config["away-clear"] in times:
            clear.set_selected(times.index(app.config["away-clear"]))
        clear.connect("notify::selected", lambda r, _p: app.set_option(
            "away-clear", times[r.get_selected()]))
        security.add(clear)
        reset = Adw.PreferencesGroup()
        page.add(reset)
        row = Adw.ActionRow(title=f"Reset {NAME}",
                            subtitle="Forgets the phone and all settings, and deletes recordings")
        button = Gtk.Button(label="Reset…", valign=Gtk.Align.CENTER,
                            css_classes=["destructive-action"])
        button.connect("clicked", lambda *_: ResetDialog(app, self._reset_done).present(self))
        row.add_suffix(button)
        reset.add(row)
        self._update()

    @staticmethod
    def _switch(title, subtitle, value, changed):
        row = Adw.SwitchRow(title=title, subtitle=subtitle, active=value)
        row.connect("notify::active", lambda r, _p: changed(r.get_active()))
        return row

    def _show_meetings(self, *_):
        app, now = self.app, datetime.now()
        on, state = bool(app.config["meetings"]), app.meetings.state
        self.others.set_sensitive(on)
        if not on:
            text = ("Uses the times in the computer's calendar, never the titles. Silent shows "
                    "who is calling, also when you share your screen. Do not disturb does not.")
        elif state == "missing":
            text = ("The calendar library is missing. Install the package gir1.2-ecal-2.0 "
                    "(Ubuntu and Debian) or evolution-data-server, then open Deskring again.")
        elif state == "none":
            text = ("No calendar found. Add your account to the computer: Settings > Online "
                    "Accounts.")
        elif not state:
            text = "Reading the calendar…"
        else:
            others = app.config["meetings-others"]
            current = app.meetings.now(now.timestamp(), others)
            following = app.meetings.next(now.timestamp(), others)

            def at(moment):
                return time_text(datetime.fromtimestamp(moment).isoformat(), now)
            text = (f"In a meeting until {at(current[1])}" if current else
                    f"Next meeting: {at(following)}" if following else
                    "No meeting today or tomorrow")
        self.meetings.set_description(text)

    def _set_reply(self, row, i):
        replies = list(self.app.config["replies"])
        replies[i] = row.get_text().strip()[:300]
        self.app.set_option("replies", replies)

    def _set_recording(self, on):
        if not on or self.app.config["recording"]:
            if on != self.app.config["recording"]:
                self.app.set_option("recording", on)
            return

        def answered(agreed):
            if agreed and not self.app.locked:
                self.app.set_option("recording", True)
            self.recording.set_active(self.app.config["recording"])
        self.recording.set_active(False)  # on only once the warning was accepted
        recording_warning(answered).present(self)

    def _show_name(self):
        def show(name, _own):
            # Without the apply button for a moment: this is no change to apply.
            self.name.set_show_apply_button(False)
            self.name.set_text(name)
            self.name.set_show_apply_button(True)
            self.name.set_sensitive(bool(name))
        self.app.bluetooth.read_name(show)

    def _rename(self, row):
        def done(error):
            self._show_name()
            self.add_toast(Adw.Toast(use_markup=False, title=(
                f"The Bluetooth name was not changed: {error}" if error else
                "Bluetooth name changed")))
        # Bluetooth allows 248 bytes; phones cut names off much earlier.
        self.app.set_bluetooth_name(row.get_text().strip()[:40], done)

    def _reset_done(self, error):
        if error:
            return self.add_toast(Adw.Toast(title=error, use_markup=False, timeout=8))
        self.force_close()  # it still shows the old settings
        self.app.tell("Deskring was reset. To finish, forget this computer in the phone's "
                      "Bluetooth settings too.")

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
        self.away.set_sensitive(on)
