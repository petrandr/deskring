import json
import os
import socket
import sys
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .callwindow import CallWindow  # noqa: E402
from .contacts import ContactBook, HistoryEntry, clean_number, sync  # noqa: E402
from .link import PhoneLink, available  # noqa: E402
from .mainwindow import MainWindow  # noqa: E402
from .notifications import PairDialog  # noqa: E402
from . import pipewire  # noqa: E402
from .passcode import Passcode  # noqa: E402
from .phones import Phones  # noqa: E402
from .preferences import Preferences  # noqa: E402
from .sound import Sound  # noqa: E402
from .telephony import Telephony  # noqa: E402
from .tracker import CallTracker  # noqa: E402
from .tray import Tray  # noqa: E402

APP_ID = "local.phonedesk.PhoneDesk"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(HERE, "phonedesk.sh")
ICON = os.path.join(HERE, "data", "icon.svg")
RECONNECT_SECONDS = 60
# Calls are announced by PhoneDesk itself while the phone's calls come here.
CALL_APPS = ("com.android.incallui", "com.android.server.telecom", "com.google.android.dialer")


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        # Test mode: no system Bluetooth, no sound, no touching the microphone.
        self.testing = os.environ.get("PHONEDESK_TEST") == "1"
        self.config_path = os.path.join(GLib.get_user_config_dir(), "phonedesk", "config.json")
        self.config = {"ring": True, "auto-connect": True, "speaker": "", "microphone": "",
                       "lock-after": 5, "show-text": True}
        try:
            with open(self.config_path) as f:
                self.config.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.passcode = Passcode(
            os.path.join(GLib.get_user_config_dir(), "phonedesk", "passcode.json"))
        self.locked = self.passcode.is_set
        self.last_used = 0
        self.link_peer = None
        self.pending_number = ""  # to show on the keypad once unlocked
        self.autostart_path = os.path.join(
            GLib.get_user_config_dir(), "autostart", APP_ID + ".desktop")
        self.routed = {}  # stream id -> device name, during a call
        self.audio_timer = 0
        self.checked_speakers = None
        self.syncing = False
        self.sync_retries = 0
        self.synced = set()

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()  # stay alive to announce calls with every window closed
        css = Gtk.CssProvider()
        style = Adw.StyleManager.get_default()

        def follow_style(*_):
            css.set_property("prefers-color-scheme", Gtk.InterfaceColorScheme.DARK
                             if style.get_dark() else Gtk.InterfaceColorScheme.LIGHT)
        style.connect("notify::dark", follow_style)
        follow_style()
        css.load_from_path(os.path.join(HERE, "data", "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.book = ContactBook()
        try:  # earlier versions saved contacts, unencrypted
            os.unlink(os.path.join(GLib.get_user_data_dir(), "phonedesk", "contacts.json"))
        except OSError:
            pass
        self.tracker = CallTracker()
        self.sound = Sound(enabled=not self.testing)
        self.phones = Phones(
            None if self.testing else Gio.bus_get_sync(Gio.BusType.SYSTEM))
        session = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.telephony = Telephony(session)
        self.tray = Tray(session, APP_ID, "PhoneDesk", ICON, self.window_present)
        self.link = PhoneLink(
            os.path.join(GLib.get_user_data_dir(), "phonedesk", "link"),
            f"PhoneDesk {socket.gethostname()}")
        self._actions()
        self.window = MainWindow(self)
        self.call_window = CallWindow(self)
        self.window.show_book(self.book)

        self.telephony.connect("changed", self._calls_changed)
        self.telephony.connect("failed", lambda _t, text: self.tell(text))
        self.phones.connect("changed", self._phones_changed)
        self.link.connect("changed", self._link_changed)
        self.link.connect("notification", self._notified)
        self.link.connect("removed", lambda _l, key: self._remove_notification(key))
        GLib.timeout_add_seconds(RECONNECT_SECONDS, self._reconnect)
        session.signal_subscribe(
            None, "org.gnome.ScreenSaver", "ActiveChanged", None, None,
            Gio.DBusSignalFlags.NONE,
            lambda *args: self.lock() if args[5].unpack()[0] else None)
        GLib.timeout_add_seconds(5, self._lock_if_unused)
        self.touch()
        if self.locked:
            self.window.set_locked(True)
        self.passcode_changed()
        self._show_status()
        if not self.testing and pipewire.set_up_microphone(GLib.get_user_config_dir()):
            self.tell("Log out and back in once, so that calls use the built-in microphone")

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        if "--background" not in args:
            for arg in args:
                number = clean_number(GLib.uri_unescape_string(arg.removeprefix("tel:")) or "")
                if number:  # a link only fills the keypad: the user presses Call
                    self.show_number(number)
            self.window_present()
        return 0

    def _actions(self):
        def add(name, run, kind=None):
            action = Gio.SimpleAction.new(name, GLib.VariantType(kind) if kind else None)
            action.connect("activate", lambda _a, value: run(*([value.unpack()] if kind else [])))
            self.add_action(action)
        add("quit", self._quit)
        add("sync", self._refresh)
        add("open", self.window_present)
        add("dial", self.dial, "s")
        add("answer", lambda path: self._with_call(path, self.telephony.answer), "s")
        add("reject", lambda path: self._with_call(path, self.reject), "s")
        add("preferences", self._preferences)
        add("show-notification", self._show_notification, "s")
        add("dismiss-notification", self.dismiss_notification, "s")
        add("lock", self.lock)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("app.preferences", ["<Control>comma"])
        self.set_accels_for_action("app.lock", ["<Control>l"])

    # Locking. Anything may activate our actions over D-Bus, so each one checks.

    @staticmethod
    def _now():
        return time.clock_gettime(time.CLOCK_BOOTTIME)  # keeps counting during suspend

    def touch(self):
        self.last_used = self._now()

    def _lock_if_unused(self):
        limit = self.config["lock-after"] * 60
        if limit and self._now() - self.last_used >= limit:
            self.lock()
        return GLib.SOURCE_CONTINUE

    def lock(self):
        if self.passcode.is_set and not self.locked:
            self.locked = True
            self.window.set_locked(True)
            self._show_status()

    def unlock(self):
        self.locked = False
        self.touch()
        self.window.set_locked(False)
        if self.pending_number:
            self.window.show_number(self.pending_number)
            self.pending_number = ""
        self._show_status()

    def passcode_changed(self):
        self.lookup_action("lock").set_enabled(self.passcode.is_set)
        self._show_status()

    def _preferences(self):
        self.window_present()
        if not self.locked:
            Preferences(self).present(self.window)

    # Settings

    def set_option(self, name, value):
        self._save(name, value)
        if name == "ring" and not value:
            self.sound.stop()
        elif name == "auto-connect":
            self._reconnect()

    def _save(self, key, value):
        self.config[key] = value
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, "w") as f:
            json.dump(self.config, f)

    @property
    def autostart(self):
        return os.path.exists(self.autostart_path)

    def set_autostart(self, on):
        if on:
            os.makedirs(os.path.dirname(self.autostart_path), exist_ok=True)
            with open(self.autostart_path, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=PhoneDesk\n"
                        f'Exec="{LAUNCHER}" --background\nIcon={APP_ID}\n')
        elif self.autostart:
            os.unlink(self.autostart_path)

    def _quit(self):
        self.sound.stop()
        self.sound.set_muted(False)
        self.quit()

    def window_present(self):
        self.window.present()
        if self.locked:
            self.window.lock_page.entry.grab_focus()
        if self.telephony.calls:  # reachable while locked, to hang up
            self.call_window.present()

    def show_number(self, number):
        if self.locked:
            self.pending_number = number
        else:
            self.window.show_number(number)

    def tell(self, text):
        if self.window.is_visible():
            self.window.toast(text)
        else:
            note = Gio.Notification.new("PhoneDesk")
            note.set_body(text)
            self.send_notification("problem", note)

    # Calls

    def display_name(self, call):
        return (self.book.name_for(call.number) or call.name or call.number
                or "Private number")

    def dial(self, number):
        number = clean_number(number)
        if not number:
            return
        if self.locked:
            self.show_number(number)
            self.window_present()
        elif "*" in number or "#" in number:
            self._confirm_code(number)
        else:
            self.telephony.dial(number)

    def _confirm_code(self, code):
        """A link or a paste can carry a code that, say, forwards every call elsewhere."""
        dialog = Adw.AlertDialog(
            heading=f"Send {code}?", body="This is a network code, not an ordinary number. "
            "Codes can change settings such as call forwarding.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("send", "Send")
        dialog.set_response_appearance("send", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, answer: answer == "send" and not self.locked
                       and self.telephony.dial(code))
        self.window.present()
        dialog.present(self.window)

    def _with_call(self, path, act):
        call = next((c for c in self.telephony.calls if c.path == path), None)
        if call and call.ringing:  # the notification may be out of date
            act(call)

    def reject(self, call):
        self.tracker.decline(call.path)
        self.telephony.hang_up(
            call, on_error=lambda: self.tracker.undo_decline(call.path))

    def _calls_changed(self, _telephony):
        calls = self.telephony.calls
        if calls and not self.audio_timer:
            self.audio_timer = GLib.timeout_add(1000, self._follow_audio)
            self._follow_audio()
        events = self.tracker.update(calls)
        for event, call in events:
            if event == "incoming":
                self._announce(call)
            else:
                self.withdraw_notification("call" + call.path)
                if event == "missed":
                    self._missed(call)
        for call in calls:
            if not call.ringing:
                self.withdraw_notification("call" + call.path)

        # A waiting call is announced silently: the user is talking.
        if not any(c.state == "incoming" for c in calls):
            self.sound.stop()
        if not calls:
            self.sound.set_muted(False)
        self.call_window.show_calls(calls)
        if calls and (not self.call_window.is_visible()
                      or any(e == "incoming" for e, _ in events)):
            self.call_window.present()
        if events and not calls:
            GLib.timeout_add_seconds(3, lambda: self.sync_contacts() and False)
        self._show_status()
        for path, address in self.telephony.gateways.items():
            if address not in self.synced:
                self.synced.add(address)
                self.sync_retries = 3
                self.sync_contacts()
        # Forget phones that left, so that they are read again when they return.
        self.synced &= set(self.telephony.gateways.values())

    # Call audio

    def choose_device(self, kind, name):
        """kind is "speaker" or "microphone"; name is "" for the system's choice."""
        self._save(kind, name)
        self._follow_audio()

    def _follow_audio(self):
        """Once a second during calls: the phone's streams come and go with its audio."""
        if not self.telephony.calls:
            self.audio_timer = 0
            self.routed = {}
            self.checked_speakers = None
            return GLib.SOURCE_REMOVE
        audio = pipewire.read(pipewire.dump())
        for kind, streams in (("speaker", audio.voice_out), ("microphone", audio.voice_in)):
            for stream in streams:
                if self.routed.get(stream, "") != self.config[kind]:
                    if pipewire.route(stream, self.config[kind]):
                        self.routed[stream] = self.config[kind]
        self.sound.keep_muted(audio.microphones_in_use)
        if audio.speakers_in_use != self.checked_speakers:
            self.checked_speakers = audio.speakers_in_use
            for speaker in audio.speakers_in_use:
                self.sound.if_silent(speaker, lambda: self.tell(
                    "The speaker for this call is muted, so you will not hear it"))
        self.call_window.show_devices(audio)
        return GLib.SOURCE_CONTINUE

    def _announce(self, call):
        note = Gio.Notification.new(self.display_name(call))
        note.set_body("Incoming call")
        note.set_priority(Gio.NotificationPriority.URGENT)
        target = GLib.Variant("s", call.path)
        note.add_button_with_target("Answer", "app.answer", target)
        note.add_button_with_target("Reject", "app.reject", target)
        self.send_notification("call" + call.path, note)
        if self.config["ring"] and call.state == "incoming":
            self.sound.ring()

    def _missed(self, call):
        now = GLib.DateTime.new_now_local()
        note = Gio.Notification.new(f"Missed call from {self.display_name(call)}")
        note.set_body(now.format("%H:%M"))
        note.set_priority(Gio.NotificationPriority.HIGH)
        note.set_default_action("app.open")
        if call.number:
            note.add_button_with_target("Call back", "app.dial",
                                        GLib.Variant("s", call.number))
        self.send_notification(f"missed{now.to_unix()}", note)
        # Shown at once; the next sync replaces it with the phone's own log.
        self.book.history.insert(0, HistoryEntry(
            call.name, call.number, "missed", now.format("%Y-%m-%dT%H:%M:%S")))
        self.window.show_book(self.book)

    # Phone notifications, from the KDE Connect app

    def pair_phone(self):
        if self.locked:
            return
        if not available():
            return self.tell("This needs the openssl and glib-networking packages")
        PairDialog(self).present(self.window)

    def _link_changed(self, link):
        connected = link.connected
        if connected and connected is not self.link_peer:
            # The phone is about to send everything it still shows.
            self._forget_notifications()
        elif not link.paired:
            self._forget_notifications()
        self.link_peer = connected
        self.window.notifications.update()
        self._show_phone()

    def _forget_notifications(self):
        for key in self.window.notifications.rows:
            self.withdraw_notification("phone" + key)
        self.window.notifications.forget()
        self.window.show_badge()

    def _notified(self, _link, n):
        if n.package in CALL_APPS and self.telephony.gateways:
            return
        if not (n.title or n.text):
            return
        self.window.notifications.add(n)
        self.window.show_badge()
        if n.silent:
            return
        if self.locked and not self.config["show-text"]:
            note = Gio.Notification.new(n.app)
            note.set_body("New notification")
        else:
            note = Gio.Notification.new(f"{n.app}: {n.title}" if n.title else n.app)
            note.set_body(n.text)
        target = GLib.Variant("s", n.id)
        note.set_default_action_and_target("app.show-notification", target)
        if n.reply_id:
            note.add_button_with_target("Reply", "app.show-notification", target)
        if n.clearable:
            note.add_button_with_target("Dismiss", "app.dismiss-notification", target)
        self.send_notification("phone" + n.id, note)

    def _remove_notification(self, key):
        self.window.notifications.remove(key)
        self.window.show_badge()
        self.withdraw_notification("phone" + key)

    def dismiss_notification(self, key):
        row = self.window.notifications.rows.get(key)
        if row:
            self.link.dismiss(row.notification)
            self._remove_notification(key)

    def _show_notification(self, key):
        self.window.stack.set_visible_child_name("notifications")
        self.window_present()

    def _refresh(self):
        self.sync_contacts(manual=True)
        self.link.request_notifications()

    # Phone connection

    def _phones_changed(self, _phones):
        self._show_status()
        self._reconnect()

    def _reconnect(self):
        if self.config["auto-connect"]:
            self.connect_phones()
        return GLib.SOURCE_CONTINUE

    def connect_phones(self, manual=False):
        if self.telephony.gateways or not self.telephony.available:
            return
        for phone in self.phones.paired:
            self.phones.connect_phone(phone, on_error=(
                lambda text, p=phone: self.tell(f"Could not connect to {p.name}: {text}"))
                if manual else None)

    def banner_clicked(self):
        if self.telephony.calls:
            self.call_window.present()
        else:
            self.connect_phones(manual=True)

    def _show_status(self):
        self._show_tray()
        self._show_phone()
        if self.telephony.calls:
            self.window.show_status("Call in progress", "Show")
        elif not self.telephony.available:
            self.window.show_status("Ubuntu's Bluetooth calling service is not running")
        elif self.telephony.gateways:
            self.window.show_status("")
        elif self.phones.paired:
            self.window.show_status(f"{self.phones.paired[0].name} is not connected",
                                    "Connect")
        else:
            self.window.show_status("Pair your phone in Settings › Bluetooth")

    def _show_phone(self):
        address = next(iter(self.telephony.gateways.values()), "")
        link = self.link
        name = (self.phones.name_for(address) if address
                else self.phones.paired[0].name if self.phones.paired
                else link.paired["name"] if link.paired else "No phone")
        self.window.show_phone(name, bool(address),
                               bool(link.connected) if link.paired else None)

    def _show_tray(self):
        calls, connected = self.telephony.calls, bool(self.telephony.gateways)
        items = [("Phone connected" if connected else "Phone not connected", None), None]
        if calls:
            items.append(("Show call", self.call_window.present))
        items.append(("Open PhoneDesk", self.window_present))
        if self.passcode.is_set and not self.locked:
            items.append(("Lock now", self.lock))
        items += [None, ("Quit and stop call alerts", self._quit)]
        self.tray.set_items(items)

    def sync_contacts(self, manual=False):
        address = next(iter(self.telephony.gateways.values()), "")
        if self.syncing or self.testing:
            return
        if not address:
            if manual:
                self.tell("Your phone is not connected")
            return
        self.syncing = True

        def done(contacts, history, error):
            self.syncing = False
            if error:
                if manual:
                    self.tell("Could not read contacts. Allow contact access for this "
                              "computer in the phone's Bluetooth settings.")
                print("Contact sync failed:", error, file=sys.stderr)
                if self.sync_retries:
                    self.sync_retries -= 1
                    GLib.timeout_add_seconds(30, lambda: self.sync_contacts() and False)
                return
            self.book.set(contacts, self.book.history if history is None else history)
            self.window.show_book(self.book)
            self.call_window.show_calls(self.telephony.calls)
            if manual:
                self.tell(f"Loaded {len(contacts)} phone numbers")
        sync(Gio.bus_get_sync(Gio.BusType.SESSION), address, done)


def main():
    GLib.set_application_name("PhoneDesk")
    return App().run(sys.argv)
