from collections import deque
from datetime import datetime, timedelta
import json
import os
import signal
import socket
import sys
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from .away import LOCK_SECONDS, Absence  # noqa: E402
from .phone.bluetooth import Bluetooth  # noqa: E402
from .ui.callwindow import CallWindow  # noqa: E402
from .ui.compat import icon_theme, load_style  # noqa: E402
from .ui.connect import ConnectPanel, PanelDialog  # noqa: E402
from .ui.connection import ConnectionDialog  # noqa: E402
from .phone.contacts import (ContactBook, HistoryEntry, clean_number, digits,  # noqa: E402
                             number_key, sync)
from .ui.homepage import DAYS  # noqa: E402
from .phone.link import PhoneLink  # noqa: E402
from .ui.mainwindow import MainWindow  # noqa: E402
from .ui.notifications import PairPanel  # noqa: E402
from .audio import headphones, pipewire  # noqa: E402
from .edition import (APP_ID, DEV, FOLDER, HERE, ICON, LAUNCHER, NAME,  # noqa: E402
                      OTHER_ID, STARTING, ask_to_quit, bring_back, take_over)
from .audio.echo import CLEANED, MICROPHONE, SPEAKER, EchoCanceller  # noqa: E402
from .formerly import move_over  # noqa: E402
from .phone.ofono import OFono, hindrance, phone_service  # noqa: E402
from .passcode import Passcode  # noqa: E402
from .phone.messages import Messages, can_reply, conversation_key  # noqa: E402
from .audio.level import FULL, LOUD, LOW, LevelWatch, less, lower  # noqa: E402
from .audio.players import Players  # noqa: E402
from .phone.phones import Phones  # noqa: E402
from .ui import pictures  # noqa: E402
from .ui.preferences import Preferences  # noqa: E402
from .meetings import Meetings  # noqa: E402
from .quiet import FOREVER, quiet_until, turned  # noqa: E402
from .reminders import SOON, due, settled, time_text  # noqa: E402
from .audio.recording import Recorder, Recordings, node_name, pw_record, silence  # noqa: E402
from .report import Reporter, app_version  # noqa: E402
from .ui.reportwindow import ReportDialog  # noqa: E402
from .audio import sounds  # noqa: E402
from .audio.sound import Sound, boosted  # noqa: E402
from .support import Talks, counted, is_time  # noqa: E402
from .phone.tracker import CallTracker  # noqa: E402
from .ui.tray import Tray  # noqa: E402

DONATIONS = "https://ko-fi.com/petrosandreou"
SOURCE = "https://github.com/petrandr/deskring"
# Who says that the screen was locked: GNOME, KDE, Cinnamon, MATE, Xfce
SCREEN_LOCKS = ("org.gnome", "org.freedesktop", "org.cinnamon", "org.mate", "org.xfce")
RECONNECT_SECONDS = 60
ARRIVE_SECONDS = 10  # from the Bluetooth connection to the calling service having the phone
BATTERY_SECONDS = 3600  # how long a level counts while Deskring is closed
PHONE_SECONDS = 5  # for the phone's own notification of a message to come
AWAY_SECONDS = 4  # without sound here, in which an answered call may still bring it
DEFAULTS = {"silent": False, "ringtone": "classic", "message-sound": "notes",  # see sounds.py
            "own-sounds": {},  # the names of the user's own files
            "phone": "",  # the Bluetooth address of the one to use, once one was chosen
            "auto-connect": True, "speaker": "", "microphone": "",
            "lock-after": 5, "show-text": False,
            "away-lock": False, "away-clear": 0,  # minutes, see away.py
            "appearance": "system", "name": "", "setup": False, "key-sounds": True,
            "echo-cancel": True, "boost": {},  # microphone -> dB, on calls
            "media-sound": False, "messages": True,
            "recording": False, "pause-media": True,
            "replies": ["Can't talk now. I'll call you back soon.",
                        "I'm in a meeting. I'll call you later.",
                        "Is it urgent? Please text me.", ""],
            "bluetooth-name": "", "bluetooth-name-before": "",  # "": the computer's own
            "quiet": "", "quiet-skipped": "", "quiet-daily": False,  # see quiet.py
            "quiet-from": "22:00", "quiet-to": "07:00", "quiet-favorites": True,
            "meetings": "", "meetings-others": True,  # "silent" or "quiet" during them
            "meeting-skipped": 0,  # the end of one in which that was turned off
            "headphones": {},  # how calls sound in them, see headphones.py
            "reminders": {},  # to call back, see reminders.py
            "missed-alerts": [],  # ids, as the desktop keeps them after Deskring quits
            "calls-seen": "",  # the newest call when the calls were last looked at
            "returned": {},  # number -> the missed call that needs no call back
            "batteries": {},  # the last levels Bluetooth told, and when
            "support": {},  # when to ask for a donation, see support.py
            "favorites": {}}  # number -> starred here, or unstarred although it is on the phone
SCHEMES = {"light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}
# Calls are announced by Deskring itself while the phone's calls come here.
CALL_APPS = ("com.android.incallui", "com.android.server.telecom", "com.google.android.dialer")


def _escaped(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _no_text_cursor(widget):
    """Text that can be selected shows a text cursor when clicked, as if one could type there."""
    if isinstance(widget, Gtk.Label):
        widget.set_selectable(False)
    child = widget.get_first_child()
    while child:
        _no_text_cursor(child)
        child = child.get_next_sibling()


class App(Adw.Application):
    # The phone connected, disconnected or shared something, or an attempt began or ended.
    __gsignals__ = {"state-changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        # Test mode: no system Bluetooth, no sound, no touching the microphone.
        self.testing = os.environ.get("DESKRING_TEST") == "1"
        self.autostart_path = os.path.join(
            GLib.get_user_config_dir(), "autostart", APP_ID + ".desktop")
        self.took_over = False  # Dev did, so the other Deskring comes back afterwards
        if not DEV and move_over("deskring", GLib.get_user_config_dir(), GLib.get_user_data_dir()):
            self.set_autostart(True)
        self.config_path = os.path.join(GLib.get_user_config_dir(), FOLDER, "config.json")
        self.config = dict(DEFAULTS)
        try:
            with open(self.config_path) as f:
                saved = json.load(f)
            # Used before there was a setup to go through.
            self.config.update({"setup": True} | saved)
            if not self.config.pop("ring", True):  # a setting before there was "silent"
                self.config["silent"] = True
            self.config["reminders"] = {  # earlier versions had shorter keys
                number_key(r["number"]): r for r in self.config["reminders"].values()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        self.passcode = Passcode(
            os.path.join(GLib.get_user_config_dir(), FOLDER, "passcode.json"))
        self.locked = self.passcode.is_set
        self.last_used = 0
        self.away = {what: Absence(self._now) for what in ("lock", "clear", "notifications")}
        self.link_peer = None
        self.pending_number = ""  # to show on the keypad once unlocked
        self.pending_message = ""  # the conversation to open then
        self.routed = {}  # stream id -> device name, during a call
        self.audio_timer = self.audio_soon = 0
        self.checked_speakers = None
        self.away_since = None  # the sound of the call is not on this computer
        self.asked_about = None  # Headphones
        self.heard_in = {}  # Headphones -> seconds of this call
        self.connecting = ""  # the phone the user asked to connect to
        self.arriving = 0  # timer
        self.blocked = ""  # what to do before calls can come here
        self.syncing = False
        self.declining = {}  # call path -> (number, name, text) to send once it has ended
        self.phone_texts = deque(maxlen=50)  # (when, text) of the phone's notifications
        self.markup = None  # whether the desktop reads notifications as markup
        self.save_failed = False
        self.quiet = ""  # until when not to disturb
        self.silent_shown = False, ""  # whether the switch is on, and why
        self.meeting = None  # (start, end) of the one that makes it silent or quiet now
        self.synced_at = None
        self.starting = True  # until the first attempt to reach the phone is over
        self.sync_result = ""
        self.sync_retries = 0
        self.synced = set()
        self.resets = 0
        self.clears = 0  # how often what the phone shared was forgotten

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()  # stay alive to announce calls with every window closed
        css = Gtk.CssProvider()
        self._apply_appearance()
        load_style(css, os.path.join(HERE, "data", "style.css"),
                   Adw.StyleManager.get_default())
        # A field that gets the focus back must not select a half-written message.
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-entry-select-on-focus", False)
        settings.set_property("gtk-icon-theme-name",
                              icon_theme(settings.get_property("gtk-icon-theme-name")))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(
            os.path.dirname(ICON))
        threading.Thread(target=app_version, args=(HERE,), daemon=True).start()

        self.book = ContactBook()
        try:  # earlier versions saved contacts, unencrypted
            os.unlink(os.path.join(GLib.get_user_data_dir(), FOLDER, "contacts.json"))
        except OSError:
            pass
        self.tracker = CallTracker()
        self.talks = Talks()
        self.sound = Sound(enabled=not self.testing)
        self.echo = EchoCanceller()
        self.level = LevelWatch()
        self.recordings = Recordings(
            os.path.join(GLib.get_user_data_dir(), FOLDER, "recordings"))
        self.recorder = Recorder(silence if self.testing else pw_record)
        self.recorder.connect("failed", self._recorder_failed)
        self.recorder.connect("quiet", lambda _r, side: self.tell(
            "The other person is not being recorded" if side == "voice"
            else "Your microphone is not being recorded"))
        self.recorded = self.recorded_call = None  # the recording being made, and its call
        self.report = Reporter(silence if self.testing else pw_record, link=not self.testing)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._step_aside)
        system = None if self.testing else Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.phones = Phones(system, self.config["media-sound"])
        self._recall_batteries()
        self.connect("shutdown", lambda *_: self.telephony.gateways and self._keep_batteries())
        self.bluetooth = Bluetooth(system)
        self.bluetooth.connect("asked", self._phone_asked)
        self.bluetooth.connect("lost", lambda _b, phone: self.phones.lost(phone))
        self.bluetooth.listen(lambda: self.phones.wanted)
        session = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.meetings = Meetings(HERE)
        if self.config["meetings"] and not self.testing:
            self.meetings.start()
        self.telephony = phone_service(session, system)
        self._follow_choice()
        self.players = Players(session)
        self.tray = Tray(session, APP_ID, NAME, ICON, self.window_present)
        self.link = PhoneLink(
            os.path.join(GLib.get_user_data_dir(), FOLDER, "link"),
            f"{NAME} {socket.gethostname()}")
        self.messages = Messages(None if self.testing else session,
                                 busy=lambda: bool(self.telephony.calls))
        self._actions()
        self.window = MainWindow(self)
        self.call_window = CallWindow(self)
        self.window.show_book(self.book)

        self.telephony.connect("changed", self._calls_changed)
        self.telephony.connect("failed", lambda _t, text: self.tell(text))
        self.telephony.connect("failed", lambda _t, text: self.report.note(f"Failed: {text}"))
        self.telephony.connect("asked", lambda _t, what: self.report.note(
            "Started in Deskring" if what == "dial" else "Answered in Deskring"))
        self.phones.connect("changed", self._phones_changed)
        self.phones.connect("reached", self._reached)
        self.phones.connect("battery", lambda *_: (self._keep_batteries(), self._show_phone()))
        self.messages.connect("changed", lambda *_: self.window.messages.update())
        self.messages.connect("arrived", self._message_arrived)
        self.link.connect("changed", self._link_changed)
        self.link.connect("battery", lambda *_: self._show_phone())
        self.link.connect("notification", self._notified)
        self.link.connect("removed", lambda _l, key: self._remove_notification(key))
        if DEV:
            self.started = time.monotonic()
            Gio.bus_watch_name_on_connection(
                session, OTHER_ID, Gio.BusNameWatcherFlags.NONE,
                lambda *_: self._other_appeared(session), None)
        GLib.timeout_add_seconds(RECONNECT_SECONDS, self._reconnect)
        for desktop in SCREEN_LOCKS:
            session.signal_subscribe(
                None, desktop + ".ScreenSaver", "ActiveChanged", None, None,
                Gio.DBusSignalFlags.NONE,
                lambda *args: self.lock() if args[5].unpack()[0] else None)
        GLib.timeout_add_seconds(5, self._lock_if_unused)
        GLib.timeout_add_seconds(5, self._follow_absence)
        GLib.timeout_add_seconds(10, self._check_reminders)
        GLib.timeout_add_seconds(5, self._follow_quiet)
        self.meetings.connect("changed", lambda *_: self._follow_quiet())
        self._show_silent()
        self._follow_quiet()
        self.touch()
        if self.locked:
            self.window.set_locked(True)
        self.passcode_changed()
        self._show_status()
        self._check_blocked()
        if not self.testing:  # not at once: at login some devices are not there yet
            GLib.timeout_add_seconds(10, self._set_up_microphone)

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        if "--background" not in args:
            for arg in args:
                number = clean_number(GLib.uri_unescape_string(
                    arg.removeprefix("tel:").partition("?")[0]) or "")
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
        if DEV:
            add("step-aside", self._step_aside)
        add("sync", self._refresh)
        add("support", self._support)
        add("donate", self._donate)
        add("report", self._report)
        add("about", self._about)
        add("open", self.window_present)
        add("dial", self.dial, "s")
        add("quiet", self.set_quiet, "s")
        self.silent_action = Gio.SimpleAction.new_stateful(
            "silent", None, GLib.Variant("b", self.config["silent"]))
        self.silent_action.connect("change-state",
                                   lambda _a, value: self.set_silent(value.unpack()))
        self.add_action(self.silent_action)
        add("remind", self._remind_soon, "s")
        add("sounded-clear", lambda key: self._sounded(key, True), "s")
        add("broke-up", lambda key: self._sounded(key, False), "s")
        add("answer", lambda path: self._with_call(path, self.telephony.answer), "s")
        add("reject", lambda path: self._with_call(path, self.reject), "s")
        add("reply", lambda path: self._with_call(path, self._choose_reply), "s")
        add("preferences", self.show_preferences)
        add("connection", self._connection)
        add("show-message", self._show_message, "s")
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

    def _follow_absence(self):
        """Locks and clears once the phone has been gone for as long as the user chose."""
        here, away = bool(self.telephony.gateways), self.away
        if away["lock"].due(here, LOCK_SECONDS if self.config["away-lock"] else 0):
            self.lock()
        seconds = self.config["away-clear"] * 60
        if away["clear"].due(here, seconds):
            self._forget_phone_data()
        # They come over Wi-Fi, which phones leave to save power while they are still here.
        if away["notifications"].due(here or bool(self.link.connected), seconds):
            self._forget_notifications()
            self.phone_texts.clear()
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
        if self.pending_message:
            self._show_message(self.pending_message)
        self._show_status()

    def passcode_changed(self):
        self.lookup_action("lock").set_enabled(self.passcode.is_set)
        self._show_status()

    def _connection(self):
        self.window_present()
        if not self.locked and self.config["setup"]:
            ConnectionDialog(self).present(self.window)

    def show_preferences(self):
        self.window_present()
        if not self.locked and self.config["setup"]:
            Preferences(self).present(self.window)

    def _about(self):
        self.window_present()
        dialog = Adw.AboutDialog(
            application_name=NAME, application_icon=os.path.basename(ICON).removesuffix(".svg"),
            version=app_version(HERE), developer_name="Petros Andreou",
            copyright="© 2026 Petros Andreou", license_type=Gtk.License.GPL_3_0_ONLY,
            website=SOURCE, issue_url=SOURCE + "/issues")
        dialog.present(self.window)
        _no_text_cursor(dialog)  # only now is its text in place

    def _report(self):
        self.window_present()
        if not self.locked:
            ReportDialog(self, HERE).present(self.window)

    # Settings

    def set_option(self, name, value):
        self._save(name, value)
        if name == "silent":
            if value:
                self.sound.stop()
            self._show_silent()
        elif name.startswith("meetings"):
            self._save("meeting-skipped", 0)
            if self.config["meetings"]:
                self.meetings.start()
            else:
                self.meetings.stop()
            self._follow_quiet()
        elif name == "auto-connect":
            self._reconnect()
        elif name.startswith("quiet"):
            self._follow_quiet()
        elif name == "away-lock":
            self.away["lock"].restart()
        elif name == "away-clear":
            self.away["clear"].restart()
            self.away["notifications"].restart()
        elif name == "messages":
            if value:
                self.open_messages(again=True)
            else:
                self._forget_messages()
            self.window.messages.update()
        elif name == "recording":
            if not value:
                self.stop_recording()
            self._recording_changed()
        elif name == "media-sound":
            self.phones.set_media(value, self.telephony.gateways.values())
        elif name == "appearance":
            self._apply_appearance()
        elif name == "name":
            self.window.show_greeting()

    def set_own_sound(self, kind, uri, name, on_done):
        """Uses the user's own file as "ringtone" or "message-sound". Calls on_done(error)."""
        resets = self.resets

        def done(error):
            if resets != self.resets:
                return sounds.forget()
            if not error:
                self._save("own-sounds", self.config["own-sounds"] | {kind: name})
                self._save(kind, sounds.OWN)
            on_done(error)
        sounds.keep_later(kind, uri, done)

    def set_bluetooth_name(self, name, on_done):
        """The name other devices see; "" puts back the one from before Deskring's. Calls
        on_done(error)."""
        ours, before = self.config["bluetooth-name"], self.config["bluetooth-name-before"]

        def done(error, found, own):
            if not error:
                if name and found != ours:  # else it is ours, and before is known
                    self._save("bluetooth-name-before", "" if own else found)
                self._save("bluetooth-name", name)
            on_done(error)
        self.bluetooth.rename(name or before, done)

    def _apply_appearance(self):
        Adw.StyleManager.get_default().set_color_scheme(
            SCHEMES.get(self.config["appearance"], Adw.ColorScheme.DEFAULT))

    def finish_setup(self):
        self._save("setup", True)
        self.window.show_home()

    def _save(self, key, value):
        """What is saved is only replaced once the new one is complete. If it cannot be, as
        on a full disk, whatever called this goes on: it may be a call."""
        self.config[key] = value
        path = os.path.realpath(self.config_path)
        new = path + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(self.config, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(new, path)
            self.save_failed = False
        except OSError as error:
            print("Settings not saved:", error, file=sys.stderr)
            try:
                os.unlink(new)
            except OSError:
                pass
            if not self.save_failed:  # once, not at every call
                self.save_failed = True
                self.tell("Your settings could not be saved. Is the disk full?")

    @property
    def autostart(self):
        return os.path.exists(self.autostart_path)

    def set_autostart(self, on):
        if on and not DEV:  # it would take over from the installed one at every login
            os.makedirs(os.path.dirname(self.autostart_path), exist_ok=True)
            with open(self.autostart_path, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Deskring\n"
                        f'Exec="{LAUNCHER}" --background\nIcon={APP_ID}\n')
        elif self.autostart:
            os.unlink(self.autostart_path)

    def reset(self, on_done):
        """Forgets the phone and every setting, then calls on_done(error).

        Bluetooth goes first: it alone can fail, and then nothing else has changed."""
        def forgotten(error):
            if not error:
                self._forget_everything()
            on_done(error)
        self.phones.forget_all(forgotten)

    def _forget_phone_data(self):
        """Messages, contacts and calls. The phone sends them again when it is back."""
        self.clears += 1  # a contact download still under way is not wanted any more
        self.sync_retries = 0
        self.synced = set()
        self.sync_result, self.synced_at = "", None
        self._forget_messages()
        self.book.set([], [])
        self.window.show_book(self.book)
        pictures.forget()
        self.clear_missed()
        self._show_status()

    def _forget_everything(self):
        self.resets += 1
        self.link.reset()
        self._forget_phone_data()
        self.heard_in, self.asked_about = {}, None
        self.report.clear()
        self.withdraw_notification("sound")
        self.window.entry.set_text("")
        self.window.stack.set_visible_child_name("home")
        self.sound.stop()
        self.sound.stop_playing()
        sounds.forget()
        self.stop_recording()
        self.recordings.clear()
        self.window.recordings.update()
        self.set_autostart(False)
        if self.config["bluetooth-name"]:  # unless it was changed elsewhere since
            self.bluetooth.rename(self.config["bluetooth-name-before"], lambda *_: None,
                                  only_if=self.config["bluetooth-name"])
        self.phones.batteries.clear()
        self.config = dict(DEFAULTS)
        self._follow_choice()
        try:
            os.unlink(self.config_path)
        except FileNotFoundError:
            pass
        self.passcode.remove()
        self.passcode_changed()
        self._apply_appearance()
        self.window.show_greeting()
        self._recording_changed()
        self.meetings.stop()
        self._follow_quiet()
        self._show_silent()
        self.window.setup.restart()
        self.window.show_home()

    def _quit(self):
        self.stop_recording()
        self.report.end()
        self.sound.stop()
        self.sound.set_muted(False)
        self.echo.stop()
        self.level.stop()
        self.players.resume(at_once=True)
        self.quit()

    def _step_aside(self):
        """For the other Deskring, or because the session ends."""
        self.took_over = False
        self._quit()

    def _other_appeared(self, session):
        """An installed Deskring from before there was Dev does not ask it to step aside.
        And if both were started at once, the user wants Dev."""
        if self.telephony.calls or time.monotonic() - self.started < STARTING:
            self.took_over = True
            ask_to_quit(session, OTHER_ID)
        else:
            self._step_aside()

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
            note = Gio.Notification.new(NAME)
            note.set_body(self.plain(text))
            self.send_notification("problem", note)

    def plain(self, text):
        """For the body of a notification. Outside GNOME, GLib hands it to the desktop as it
        is, and many read it as markup: a message could show a link that hides its address."""
        if self.markup is None:
            def ask(name, path, interface, method, args=None):
                return self.get_dbus_connection().call_sync(
                    name, path, interface, method, args, None, Gio.DBusCallFlags.NONE, 1000,
                    None).unpack()[0]
            bus = "org.freedesktop.DBus"
            try:
                self.markup = not ask(bus, "/org/freedesktop/DBus", bus, "NameHasOwner",
                                      GLib.Variant("(s)", ("org.gtk.Notifications",))) and (
                    "body-markup" in ask("org.freedesktop.Notifications",
                                         "/org/freedesktop/Notifications",
                                         "org.freedesktop.Notifications", "GetCapabilities"))
            except (GLib.Error, AttributeError):
                return _escaped(text)  # not known yet
        return _escaped(text) if self.markup else text

    # Favorites: the phone's, unless changed here

    def is_favorite(self, numbers):
        here = [self.config["favorites"][k] for k in map(number_key, numbers)
                if k in self.config["favorites"]]
        return any(here) if here else self.book.starred_on_phone(numbers)

    def set_favorite(self, numbers, on):
        keys = {number_key(n) for n in numbers}
        kept = {k: v for k, v in self.config["favorites"].items() if k not in keys}
        if on != self.book.starred_on_phone(numbers):
            kept.update(dict.fromkeys(keys, on))
        self._save("favorites", kept)
        self.window.show_favorites()

    def _renew_favorites(self):
        """Earlier versions kept them under the last 8 digits. Left alone if that fits several
        numbers: it is not known which one was meant."""
        keys = {number_key(c.number): digits(c.number)[-8:] for c in self.book.contacts}
        kept = {}
        for old, on in self.config["favorites"].items():
            now = [k for k, last in keys.items() if last == old] if old not in keys else []
            kept[now[0] if len(now) == 1 else old] = on
        if kept != self.config["favorites"]:
            self._save("favorites", kept)

    # Do not disturb: no ringing, windows or banners. Everything is still listed.

    def set_quiet(self, choice):
        try:
            for key, value in turned(self.config, choice, datetime.now()).items():
                self._save(key, value)
        except ValueError:  # from elsewhere, over D-Bus
            return
        if choice == "off":
            self._skip_meeting("quiet")
        self._follow_quiet()

    def _follow_quiet(self):
        self._follow_meeting(time.time())
        quiet = quiet_until(self.config, datetime.now())
        if self.meeting and self.config["meetings"] == "quiet" and quiet != FOREVER:
            quiet = max(quiet, self._meeting_end)
        if quiet != self.quiet:
            self.quiet = quiet
            self.show_tray()
            if any(self.silenced(c) for c in self.telephony.calls):
                self.sound.stop()
        self.window.show_quiet(self.quiet_text)
        if self.silent_shown != (self.is_silent, self.silent_text):
            if self.is_silent and not self.silent_shown[0]:
                self.sound.stop()
            self._show_silent()
        return GLib.SOURCE_CONTINUE

    # Meetings. They come on top of the user's own Silent and Do not disturb and never change
    # those, so whatever was on before a meeting is still on after it.

    def _follow_meeting(self, now):
        before, found = self.meeting, None
        if self.config["meetings"] and now >= self.config["meeting-skipped"]:
            found = self.meetings.now(now, self.config["meetings-others"])
        self.meeting = found
        if before and self.config["meetings"] and now >= before[1] and (
                not found or found[0] > before[0]):
            self._meeting_over(before[0])

    def _skip_meeting(self, kind):
        if self.meeting and self.config["meetings"] == kind:
            self._save("meeting-skipped", self.meeting[1])
            self.meeting = None

    @property
    def _meeting_end(self):
        return datetime.fromtimestamp(self.meeting[1]).isoformat(timespec="seconds")

    def _meeting_over(self, start):
        """Tells who called in the meantime and was not talked to since."""
        since, settled_with, people = datetime.fromtimestamp(start).isoformat(), set(), {}
        for h in self.book.history:  # the newest first
            if h.when < since:
                continue
            key = number_key(h.number)
            if h.direction != "missed":
                settled_with.add(key)
            elif key not in settled_with:
                people.setdefault(key, (
                    self.book.name_for(h.number) or h.name or h.number or "Private number",
                    h.number))
        if not people:
            return
        names = [name for name, _number in people.values()]
        note = Gio.Notification.new(
            f"{names[0]} called during your meeting" if len(names) == 1
            else f"{len(names)} people called during your meeting")
        if len(names) > 1:
            note.set_body(", ".join(names[:3]) + (
                f" and {len(names) - 3} more" if len(names) > 3 else ""))
        note.set_priority(Gio.NotificationPriority.LOW if self.quiet and quiet_until(
            self.config, datetime.now()) else Gio.NotificationPriority.HIGH)
        note.set_default_action("app.open")
        number = next(iter(people.values()))[1]
        if len(names) == 1 and number:
            note.add_button_with_target("Call back", "app.dial", GLib.Variant("s", number))
        alert = f"meeting{start}"
        self._save("missed-alerts", [*self.config["missed-alerts"][-19:], alert])
        self.send_notification(alert, note)

    # Silent: everything is shown, without a sound.

    @property
    def is_silent(self):
        return self.config["silent"] or bool(
            self.meeting and self.config["meetings"] == "silent")

    @property
    def silent_text(self):
        """Why it is on, unless the user turned it on."""
        return "" if self.config["silent"] or not self.is_silent else (
            f"Meeting until {time_text(self._meeting_end, datetime.now())}")

    def set_silent(self, on):
        if not on:
            self._skip_meeting("silent")
        self.set_option("silent", on)

    def _show_silent(self):
        self.silent_shown = self.is_silent, self.silent_text
        self.silent_action.set_state(GLib.Variant("b", self.is_silent))
        self.window.show_silent(self.silent_text)
        self.call_window.redraw()
        self.show_tray()

    @property
    def quiet_text(self):
        if not self.quiet or self.quiet == FOREVER:
            return "Do not disturb" if self.quiet else ""
        until = time_text(self.quiet, datetime.now())
        return (f"In a meeting until {until}" if self.meeting and self._meeting_end == self.quiet
                and self.config["meetings"] == "quiet" else f"Do not disturb until {until}")

    def _gets_through(self, number):
        """Whether someone may disturb now. Favorites may, from any of their numbers."""
        if not self.quiet:
            return True
        if not self.config["quiet-favorites"] or not number_key(number):
            return False
        name = self.book.name_for(number)
        return self.is_favorite([number, *(c.number for c in self.book.contacts
                                           if name and c.name == name)])

    def silenced(self, call):
        return call.ringing and not self._gets_through(call.number)

    # Calls

    def key_pressed(self, key):
        # During a call the microphone would pass the tone on to the other person.
        if self.config["key-sounds"] and not self.telephony.calls:
            self.sound.key(key)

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

        def failed():
            self.declining.pop(call.path, None)
            self.tracker.undo_decline(call.path)
        self.telephony.hang_up(call, on_error=failed)

    # Declining with a message. Allowed while locked, like rejecting, with the set replies.

    def can_decline_with_message(self, call):
        return bool(call.ringing and self.messages.state == "ready" and can_reply(call.number)
                    and (not self.locked or any(self.config["replies"])))

    def _choose_reply(self, call):
        self.call_window.present()
        self.call_window.choose_reply(call)

    def decline_with(self, call, text):
        def decline(call):
            if call.path not in self.declining and self.can_decline_with_message(call):
                self.declining[call.path] = call.number, self.display_name(call), text
                self.reject(call)
        self._with_call(call.path, decline)

    def decline_and_write(self, call):
        """The message is written on the Messages page, without keeping the caller waiting."""
        def decline(call):
            self.reject(call)
            self.window_present()
            self.window.home.write(conversation_key(call.number), call.number)
        if not self.locked:
            self._with_call(call.path, decline)

    def _send_replies(self, calls):
        states = {c.path: c for c in calls}
        for path, (number, name, text) in list(self.declining.items()):
            call = states.get(path)
            if call and call.ringing:
                continue
            del self.declining[path]
            if call:
                continue  # answered on the phone at the same moment

            def failed(error, name=name):
                note = Gio.Notification.new(f"Your message to {name} was not sent")
                note.set_body(self.plain(error))
                self.send_notification("problem", note)
            self.messages.send(number, text, failed,
                               lambda name=name: self.tell(f"Message sent to {name}"))

    def _calls_changed(self, _telephony):
        calls = self.telephony.calls
        for address in self.telephony.others.values():
            self.phones.leave(address)
        if calls and not self.audio_timer:
            self.audio_timer = GLib.timeout_add(1000, self._follow_audio)
            self._follow_audio()
        if not calls:
            self.players.resume()
        elif self.config["pause-media"] and not all(map(self.silenced, calls)):
            self.players.pause()
        # A waiting call is announced silently: the user is talking.
        if not any(c.state == "incoming" for c in calls):
            self.sound.stop()
        events = self.tracker.update(calls)
        talks = self.talks.ended(calls, GLib.get_monotonic_time() / 1e6)
        if talks and not self.config["support"].get("done"):
            self._save("support", counted(self.config["support"], talks, datetime.now()))
        self._send_replies(calls)
        talking = {number_key(c.number) for c in calls if not c.ringing} - {""}
        for key in talking:
            self.withdraw_notification("remind" + key)
        self.remove_reminders(talking)
        self._follow_recorded_call(events)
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

        if not calls:
            self.sound.set_muted(False)
        self.call_window.show_calls(calls)
        if not all(map(self.silenced, calls)) and (
                not self.call_window.is_visible()
                or any(e == "incoming" and not self.silenced(c) for e, c in events)):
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
        self._follow_absence()
        if self.messages.state != "off" and (
                self.messages.address not in self.telephony.gateways.values()):
            self.messages.close()

    # Call audio

    def _set_up_microphone(self):
        if pipewire.set_up_microphone(GLib.get_user_config_dir()):
            self.tell("Log out and back in once, so that calls start with this computer's "
                      "microphone")
        return GLib.SOURCE_REMOVE

    def _cannot_speak(self, name, audio):
        label = next((d.label for d in audio.microphones if d.name == name), "Bluetooth")
        self.tell(f"The microphone of {label} cannot be used for calls, as it shares a "
                  "Bluetooth chip with the phone. Calls use another one")

    def choose_device(self, kind, name):
        """kind is "speaker" or "microphone"; name is "" for the system's choice."""
        if kind == "microphone" and name.startswith("bluez_"):
            objects = pipewire.dump()
            if headphones.can_speak(objects, name) is False:
                return self._cannot_speak(name, pipewire.read(objects))
        self._save(kind, name)
        self._follow_audio()
        if self.recorded:
            self._link_recorder_soon()

    def _follow_audio(self):
        """Once a second during calls: the phone's streams come and go with its audio."""
        if not self.telephony.calls:
            self.audio_timer = 0
            self.routed = {}
            self.checked_speakers = self.away_since = None
            self.echo.stop()
            self.level.stop()
            self.report.end()
            self._ask_how_it_sounded()
            return GLib.SOURCE_REMOVE
        objects = pipewire.dump()
        audio = pipewire.read(objects)
        wanted = self.config["microphone"]
        microphone = headphones.call_microphone(objects, audio, wanted)
        if wanted.startswith("bluez_") and headphones.can_speak(objects, wanted) is False:
            # Chosen in an older version, or with another Bluetooth adapter
            self._save("microphone", "")
            self._cannot_speak(wanted, audio)
        targets = [(stream, self.config["speaker"]) for stream in audio.voice_out]
        if not self.config["echo-cancel"]:
            self.echo.stop()
        elif audio.voice_in and audio.speaker_name and microphone and not self.testing:
            if CLEANED not in audio.echo:
                if self.echo.ensure(microphone, audio.speaker_name,
                                    pipewire.version() >= (1, 4)):
                    self._follow_audio_soon()
            else:
                targets += [(audio.echo.get(MICROPHONE), microphone),
                            (audio.echo.get(SPEAKER), audio.speaker_name)]
                microphone = CLEANED
                boost = self.config["boost"].get(audio.microphone_name, 0)
                if (audio.cleaned_volume or 100) != boosted(boost):
                    self.sound.set_boost(audio.echo[CLEANED], boost)
        targets += [(stream, microphone) for stream in audio.voice_in]
        for stream, device in targets:
            if stream and self.routed.get(stream, "") != device:
                if pipewire.route(stream, device):
                    self.routed[stream] = device
        if self.recorded and not self.testing:
            self._link_recorder(objects)
        self.sound.keep_muted(audio.microphones_in_use)
        if audio.speakers_in_use != self.checked_speakers:
            self.checked_speakers = audio.speakers_in_use
            for speaker in audio.speakers_in_use:
                self.sound.if_silent(speaker, lambda: self.tell(
                    "The speaker for this call is muted, so you will not hear it"))
        self.call_window.show_devices(audio, self._sound_is_away(audio))
        self.report.look(objects, audio, self.telephony.calls, self.config["echo-cancel"])
        self._show_sound_problem(objects, audio)
        return GLib.SOURCE_CONTINUE

    def _sound_is_away(self, audio):
        """Whether the phone kept the sound of the call for itself."""
        now = time.monotonic()
        if self.testing or audio.voice_out or audio.voice_in or \
                not any(c.state == "active" for c in self.telephony.calls):
            self.away_since = None
            return False
        self.away_since = self.away_since or now
        return now - self.away_since >= AWAY_SECONDS

    def _show_sound_problem(self, objects, audio):
        """The most serious one, for as long as it lasts."""
        used = headphones.in_call(objects, audio.speaker_name)
        speaker = headphones.wired_speaker(audio.speakers)
        percent, microphone = audio.microphone_volume, audio.microphone_name
        boost = self.config["boost"].get(microphone, 0) if CLEANED in audio.echo else 0
        level = "" if self.testing else self.level.look(
            "" if microphone.startswith("bluez_") else microphone, percent,
            any(c.state == "active" for c in self.telephony.calls) and not self.sound.muted,
            boost)
        if self._sound_is_away(audio):
            problem = ("The sound of this call is on your phone. To move it here, choose this "
                       "computer under Audio or Bluetooth on the phone's call screen",)
        elif audio.muted and not self.sound.muted:  # not by the button of this window
            problem = ("Your microphone is muted on this computer, so the other person cannot "
                       "hear you", "Unmute", lambda: self._unmute(audio.muted))
        elif audio.turned_down and not self.sound.muted:
            problem = ("Your microphone's volume is zero, so the other person cannot hear you. "
                       "Turn it up in the sound settings",)
        elif level == LOUD and percent:
            problem = (("The boost makes your microphone too loud. " if boost else
                        f"Your microphone is too loud, at {percent}%. ") +
                       "It distorts your voice and you may sound far away", "Lower it",
                       lambda: self._lower_microphone(audio, boost))
        elif level == LOW and percent and percent < FULL:
            problem = (f"Your microphone is quiet, at {percent}%. Turn it up in the sound "
                       "settings",)
        elif level == LOW and CLEANED in audio.echo:
            problem = ("Your microphone is very quiet, so the other person may hardly hear you",
                       "Boost it", lambda: self._change_boost(microphone, self.level.boost))
        elif speaker and (text := headphones.warning(used, self.config["headphones"])):
            problem = text, "Use speakers", lambda: self.choose_device("speaker", speaker)
        else:
            problem = ("",)
        self.call_window.show_warning(*problem)
        if used and used.shared and any(c.state == "active" for c in self.telephony.calls):
            self.heard_in[used] = self.heard_in.get(used, 0) + 1

    def _unmute(self, nodes):
        if not self.sound.unmute(nodes):
            self.tell("Could not unmute the microphone. Try the system's sound settings")
        self._follow_audio_soon()

    def set_boost(self, microphone, decibels):
        """Kept for each microphone. 0 ends it."""
        others = {m: d for m, d in self.config["boost"].items() if m != microphone}
        self._save("boost", others | ({microphone: decibels} if decibels else {}))
        self.report.note(f"Microphone boost: {decibels} dB")

    def _change_boost(self, microphone, decibels):
        self.set_boost(microphone, decibels)
        self.call_window.show_warning("")
        self._follow_audio_soon()

    def _lower_microphone(self, audio, boost=0):
        if boost:
            return self._change_boost(audio.microphone_name, less(boost))
        percent = lower(audio.microphone_volume)
        if self.sound.set_volume(audio.microphones_in_use[0], percent):
            self.call_window.show_warning("")
        else:
            self.tell("Could not lower the microphone. Try the system's sound settings")
        self._follow_audio_soon()

    def _ask_how_it_sounded(self):
        """Once for each pair of headphones that share a chip with the phone."""
        used = max(self.heard_in, key=self.heard_in.get, default=None)
        seconds = self.heard_in.get(used, 0)
        self.heard_in = {}
        if seconds < headphones.ENOUGH or used.key in self.config["headphones"]:
            return
        self.asked_about = used
        note = Gio.Notification.new("Did the call sound clear?")
        note.set_body(self.plain(f"You heard it in {used.name}"))
        note.set_default_action("app.open")
        if self.quiet:
            note.set_priority(Gio.NotificationPriority.LOW)
        target = GLib.Variant("s", used.key)
        note.add_button_with_target("Yes", "app.sounded-clear", target)
        note.add_button_with_target("It broke up", "app.broke-up", target)
        self.send_notification("sound", note)

    def _sounded(self, key, clear):
        used, self.asked_about = self.asked_about, None
        self.withdraw_notification("sound")
        if not used or used.key != key:
            return  # answered already, or from before a restart
        self._save("headphones", self.config["headphones"] | {
            key: {"name": used.name, "clear": clear}})
        if clear:
            return
        speaker = headphones.wired_speaker(pipewire.read(pipewire.dump()).speakers)
        if speaker:
            self.choose_device("speaker", speaker)
            self.tell("Calls now use this computer's own speakers. "
                      "Change it in the call window")

    def forget_how_it_sounded(self):
        self._save("headphones", {})

    def _follow_audio_soon(self):
        """The echo canceller is ready in a moment; until then the call has an echo."""
        if not self.audio_soon:
            def follow():
                self.audio_soon = 0
                if self.telephony.calls:
                    self._follow_audio()
                return GLib.SOURCE_REMOVE
            self.audio_soon = GLib.timeout_add(250, follow)

    # Recording

    def start_recording(self, call):
        """Allowed while locked, like the rest of the call window. It ends with the call."""
        if not self.config["recording"] or self.recorded or call.state != "active":
            return
        recording = None
        try:
            recording = self.recordings.new(self.display_name(call), call.number)
            self.recorder.start(recording.path)
        except (OSError, ImportError, ValueError, GLib.Error) as error:
            if recording:
                self.recordings.delete(recording)
            print("Recording failed:", error, file=sys.stderr)
            return self.tell("This call could not be recorded")
        self.recorded, self.recorded_call = recording, call.path
        self._link_recorder_soon()
        self._recording_changed()

    def _link_recorder_soon(self):
        """Without waiting for the next look at the call's audio."""
        if self.testing:
            return

        def link():
            if self.recorded:
                self._link_recorder(pipewire.dump())
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(250, link)

    def _link_recorder(self, objects):
        gateway = self.recorded_call.rsplit("/", 1)[0]
        pipewire.change_links(*pipewire.recording_links(
            objects, node_name("voice"), node_name("microphone"),
            self.telephony.gateways.get(gateway, "")))

    def stop_recording(self):
        """Returns once the file is complete."""
        if not self.recorded:
            return
        recording, seconds = self.recorded, self.recorder.seconds
        self.recorder.stop()
        self.recorded = self.recorded_call = None
        self.recordings.finish(recording, seconds)
        self._recording_changed()
        self.tell("Recording saved")

    def _recorder_failed(self, _recorder, text):
        """What was recorded until now is kept."""
        self.recorded = self.recorded_call = None
        self._recording_changed()
        self.tell(f"Recording stopped: {text}")

    def _follow_recorded_call(self, events):
        if not self.recorded:
            return
        call = next((c for c in self.telephony.calls if c.path == self.recorded_call), None)
        # A new call can come on the path of one that ended.
        if not call or any(c.path == call.path and event != "incoming" for event, c in events):
            self.stop_recording()
        else:
            # On hold the phone's audio belongs to another call, or to no one.
            self.recorder.pause(call.state != "active")

    def _recording_changed(self):
        self.window.recordings.update()
        self.call_window.show_recording()
        self._show_status()

    def _announce(self, call):
        note = Gio.Notification.new(self.display_name(call))
        note.set_body("Incoming call")
        silenced = self.silenced(call)
        note.set_priority(Gio.NotificationPriority.LOW if silenced
                          else Gio.NotificationPriority.URGENT)
        target = GLib.Variant("s", call.path)
        note.add_button_with_target("Answer", "app.answer", target)
        note.add_button_with_target("Reject", "app.reject", target)
        if self.can_decline_with_message(call):
            note.add_button_with_target("Message", "app.reply", target)
        self.send_notification("call" + call.path, note)
        if not self.is_silent and call.state == "incoming" and not silenced:
            self.sound.ring(sounds.path("ringtone", self.config["ringtone"]))

    def _missed(self, call):
        now = GLib.DateTime.new_now_local()
        note = Gio.Notification.new(f"Missed call from {self.display_name(call)}")
        note.set_body(now.format("%H:%M"))
        note.set_priority(Gio.NotificationPriority.HIGH if self._gets_through(call.number)
                          else Gio.NotificationPriority.LOW)
        note.set_default_action("app.open")
        if call.number:
            note.add_button_with_target("Call back", "app.dial",
                                        GLib.Variant("s", call.number))
            note.add_button_with_target(f"Remind in {SOON} min", "app.remind",
                                        GLib.Variant("s", call.number))
        alert = f"missed{now.to_unix()}"
        self._save("missed-alerts", [*self.config["missed-alerts"][-19:], alert])
        self.send_notification(alert, note)
        # Shown at once; the next sync replaces it with the phone's own log.
        self.book.history.insert(0, HistoryEntry(
            call.name, call.number, "missed", now.format("%Y-%m-%dT%H:%M:%S")))
        self.window.show_book(self.book)

    # Reminders to call back

    def reminder(self, number):
        return self.config["reminders"].get(number_key(number))

    def set_reminder(self, number, name, at, missed=""):
        self.withdraw_notification("remind" + number_key(number))
        self._save("reminders", self.config["reminders"] | {number_key(number): {
            "number": number, "name": name, "missed": missed,
            "set": datetime.now().isoformat(timespec="seconds"),
            "at": at.isoformat(timespec="seconds")}})
        self.window.show_reminders()
        self.tell(f"Reminder set: {time_text(at.isoformat(), datetime.now())}")

    def remove_reminders(self, keys):
        kept = {k: r for k, r in self.config["reminders"].items() if k not in keys}
        if kept != self.config["reminders"]:
            self._save("reminders", kept)
            self.window.show_reminders()

    def _remind_soon(self, number):
        """From an alert."""
        call = next((h for h in self.book.history if h.direction == "missed"
                     and number_key(h.number) == number_key(number)), None)
        if number_key(number):
            self.set_reminder(number, self.book.name_for(number) or call and call.name or number,
                              datetime.now() + timedelta(minutes=SOON), call.when if call else "")

    def _check_reminders(self):
        now = datetime.now()
        if self.telephony.calls:
            return GLib.SOURCE_CONTINUE  # after the call
        for key in due(self.config["reminders"], now):
            r = self.config["reminders"][key]
            note = Gio.Notification.new(f"Call {r['name']} back")
            if r["missed"]:
                note.set_body(f"You missed their call: {time_text(r['missed'], now)}")
            note.set_priority(Gio.NotificationPriority.HIGH)
            note.set_default_action("app.open")
            target = GLib.Variant("s", r["number"])
            note.add_button_with_target("Call back", "app.dial", target)
            note.add_button_with_target(f"Remind in {SOON} min", "app.remind", target)
            self.remove_reminders([key])
            self.send_notification("remind" + key, note)
        return GLib.SOURCE_CONTINUE

    def clear_missed(self):
        """The calls were looked at: their alerts, which the dock counts, can go."""
        if self.config["missed-alerts"]:
            for alert in self.config["missed-alerts"]:
                self.withdraw_notification(alert)
            self._save("missed-alerts", [])

    def dismiss_missed(self, entry):
        """Takes a missed call off the Home page. A later one from there shows again."""
        old = (datetime.now() - timedelta(days=DAYS)).isoformat()
        kept = {k: when for k, when in self.config["returned"].items() if when > old}
        self._save("returned", kept | {number_key(entry.number): entry.when})
        self.remove_reminders([number_key(entry.number)])
        self.window.home.update()
        self.window.show_missed()

    # Text messages

    def open_messages(self, again=False):
        address = next(iter(self.telephony.gateways.values()), "")
        if address and self.config["messages"]:
            self.messages.open(address, again)

    def _forget_messages(self):
        for key in self.window.messages.fresh:
            self.withdraw_notification("message" + key)
        self.pending_message = ""
        self.window.messages.forget()
        self.messages.close(forget=True)

    def _message_arrived(self, _messages, message):
        page, key = self.window.messages, conversation_key(message.address)
        if page.open_now == key:
            return page.seen()
        page.fresh.add(key)
        page.update()
        # Not into a call: the other person would hear it too.
        if not self.is_silent and self._gets_through(
                message.address) and not self.telephony.calls:
            self.sound.play(sounds.path("message-sound", self.config["message-sound"]))
        if not self.link.connected:
            return self._show_arrived(message)

        def look():  # the phone may not send its own notification of it that way
            if key in page.fresh and not self._phone_showed(message):
                self._show_arrived(message)
            return GLib.SOURCE_REMOVE
        GLib.timeout_add_seconds(PHONE_SECONDS, look)

    def _phone_showed(self, message):
        """Whether a notification with this message came from the phone in the last minutes."""
        names = {self.book.name_for(message.address), message.name, message.address} - {""}
        text = " ".join(message.text.split())[:40]
        return any(time.monotonic() - when < 600 and (
            text in shown if text else any(n in shown for n in names))
            for when, shown in self.phone_texts)

    def _show_arrived(self, message):
        key = conversation_key(message.address)
        if self.locked and not self.config["show-text"]:
            note = Gio.Notification.new("New message")
        else:
            note = Gio.Notification.new(
                self.book.name_for(message.address) or message.name or message.address)
            note.set_body(self.plain(message.text[:300] or "Picture message"))
        note.set_default_action_and_target("app.show-message", GLib.Variant("s", key))
        if not self._gets_through(message.address):
            note.set_priority(Gio.NotificationPriority.LOW)
        self.send_notification("message" + key, note)

    def _show_message(self, key):
        self.window_present()
        if self.locked:
            self.pending_message = key
            return
        self.pending_message = ""
        if any(c.key == key for c in self.window.messages.conversations):
            self.window.stack.set_visible_child_name("messages")
            self.window.messages.show(key)

    # Phone notifications, from the KDE Connect app

    def pair_phone(self):
        if not self.locked:
            PanelDialog("Phone notifications", PairPanel(self)).present(self.window)

    def _link_changed(self, link):
        connected = link.connected
        if connected and connected is not self.link_peer:
            # The phone is about to send everything it still shows.
            self._forget_notifications(coming_back=True)
        elif not link.paired:
            self._forget_notifications()
        self.link_peer = connected
        self._follow_absence()
        self.window.notifications.update()
        self._show_phone()

    def _forget_notifications(self, coming_back=False):
        for key in self.window.notifications.rows:
            self.withdraw_notification("phone" + key)
        self.window.notifications.forget(coming_back)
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
        self.phone_texts.append((time.monotonic(), " ".join(f"{n.title} {n.text}".split())))
        if self.locked and not self.config["show-text"]:
            note = Gio.Notification.new(n.app)
            note.set_body("New notification")
        else:
            note = Gio.Notification.new(f"{n.app}: {n.title}" if n.title else n.app)
            note.set_body(self.plain(n.text))
        target = GLib.Variant("s", n.id)
        note.set_default_action_and_target("app.show-notification", target)
        if self.quiet:
            note.set_priority(Gio.NotificationPriority.LOW)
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
        self.messages.refresh()
        self.link.request_notifications()

    # Phone connection

    @property
    def phone_address(self):
        """Of the phone that is used, whether or not it is connected."""
        return next(iter(self.telephony.gateways.values()), "") or next(
            (p.address for p in self.phones.wanted), "")

    def _follow_choice(self):
        chosen, paired = self.config["phone"], self.phones.paired
        self.phones.choose(chosen)
        # One that was removed in the computer's settings must not keep the others out.
        there = not paired or any(p.address == chosen for p in paired)
        self.telephony.use(chosen if there else "")

    def use_phone(self, address, before=None):
        """From now on this phone, and not the one used before. Returns whether it is so."""
        if self.telephony.calls:
            self.tell("End the call first, to change the phone")
            return False
        before = self.phone_address if before is None else before
        if self.config["phone"] != address:
            self._save("phone", address)
        self.phones.choose(address)
        self.telephony.use(address)
        if before != address:
            self.connecting = ""
            self.link.switch(before, address)
            self._forget_phone_data()
            self._forget_notifications()
            self.phone_texts.clear()
        return True

    def switch_phone(self, address):
        if address != self.phone_address and self.use_phone(address):
            self.connect_phones(manual=True)

    def remove_phone(self, phone):
        """Unpairs it. If it was in use, another paired one takes its place."""
        if self.telephony.calls:
            return self.tell("End the call first, to remove a phone")
        used = phone.address == self.phone_address

        def done(error):
            if error:
                return self.tell(f"Could not remove {phone.name}: {error}")
            self.link.forget(phone.address)
            if used:
                self.link.unpair()
                self._forget_phone_data()
                others = [p for p in self.phones.paired if p.address != phone.address]
                if others:
                    self.use_phone(others[0].address, before="")
                else:
                    self._save("phone", "")
                    self._follow_choice()
        self.phones.forget([phone], done)

    def _phones_changed(self, _phones):
        self._follow_choice()
        self._show_status()
        self._reconnect()

    def _reconnect(self):
        if self.config["auto-connect"]:
            self.connect_phones()
        return GLib.SOURCE_CONTINUE

    def _check_blocked(self):
        if self.testing:
            return
        through_ofono = isinstance(self.telephony, OFono)

        def show(blocked):
            self.blocked = "" if self.telephony.gateways else blocked
            if self.blocked:
                self.connecting = ""
            self._show_status()
        threading.Thread(target=lambda: GLib.idle_add(show, hindrance(through_ofono)),
                         daemon=True).start()

    def _reached(self, _phones, name):
        """Bluetooth connected the phone's calls, so the calling service should have it soon."""
        if not self.arriving:
            self.arriving = GLib.timeout_add_seconds(ARRIVE_SECONDS, self._not_arrived, name)

    def _not_arrived(self, name):
        self.arriving = 0
        if self.telephony.gateways or self.phones.attempts:
            return
        self._check_blocked()
        if self.connecting:
            self.connecting = ""
            self.emit("state-changed")
            self.tell(f"Bluetooth connected to {name}, but its calls did not come to this computer")

    def connect_phones(self, manual=False):
        if self.telephony.gateways or not self.telephony.available:
            return
        if manual and self.blocked:
            self.tell(self.blocked)
            manual = False
        def not_there(_text):
            self.starting = False
            self.emit("state-changed")

        def failed(text, phone):
            if phone not in self.phones.wanted:
                return  # another one was chosen meanwhile
            self.connecting = ""
            self.emit("state-changed")
            if phone.address in self.phones.forgotten:
                self.connect_phone_dialog()
            elif not self.bluetooth.running:  # the pairing window tries again itself
                self.tell(f"Could not connect to {phone.name}: {text}")
        for phone in self.phones.wanted:
            if manual:
                self.connecting = phone.name
            elif phone.address in self.phones.forgotten:
                continue  # it would answer with a pairing request each time
            self.phones.connect_phone(
                phone, on_error=(lambda text, p=phone: failed(text, p)) if manual else not_there)
        self.emit("state-changed")

    def waiting_for(self, what):
        """What still has to happen before the "calls" or "messages" can be shown the first
        time, or "". Later on they are refreshed quietly."""
        messages = what == "messages"
        if messages and not self.config["messages"] or (
                self.messages.found if messages else self.book.history):
            return ""
        if not self.telephony.gateways:
            if self.blocked:
                return ""
            if self.connecting:
                return f"Connecting to {self.connecting}…"
            if self.starting and self.phones.attempts:
                return f"Connecting to {self.phones.paired[0].name}…"
            return ""
        if self.syncing:
            return ("Your messages load after the contacts and calls…" if messages
                    else "Loading contacts and calls from your phone…")
        if messages and self.messages.state == "loading":
            return "Loading messages from your phone…"
        return ""

    def connect_phone_dialog(self, another=False):
        """another: to use one instead of the phone that is paired already"""
        if not self.locked and not (  # there already, or the setup is showing one
                isinstance(self.window.get_visible_dialog(), PanelDialog)
                or self.bluetooth.running):
            PanelDialog("Use another phone" if another else "Connect phone",
                        ConnectPanel(self, another)).present(self.window)

    def _phone_asked(self, _bluetooth, phone):
        """The phone removed the pairing and, as the two connected, offers a new one."""
        if self.window.is_visible() and not self.locked:
            self.connect_phone_dialog()
            return
        self.bluetooth.cancel()
        note = Gio.Notification.new(f"{phone.name} has to be paired again")
        note.set_body("Open Deskring to pair it. Until then it cannot announce calls.")
        note.set_default_action("app.open")
        self.send_notification("pair-again", note)

    def banner_clicked(self):
        if self.telephony.calls:
            self.call_window.present()
        elif self.phones.paired and not self._forgotten():
            self.connect_phones(manual=True)
        else:
            self.connect_phone_dialog()

    def _forgotten(self):
        """Whether the phone, or none of them, knows this computer any more."""
        return {p.address for p in self.phones.wanted} <= self.phones.forgotten

    def _show_status(self):
        self.show_tray()
        self._show_phone()
        if self.telephony.calls:
            self.window.show_status("Call in progress" if not self.recorded else
                                    "Recording paused" if self.recorder.paused
                                    else "Recording this call", "Show")
        elif not self.telephony.available:
            self.window.show_status("The computer's Bluetooth calling service is not running")
        elif self.telephony.gateways:
            self.phones.forgotten -= set(self.telephony.gateways.values())
            self.withdraw_notification("pair-again")
            self.window.show_status("")
        elif self.blocked:
            self.window.show_status(self.blocked)
        elif self.phones.paired and self._forgotten():
            self.window.show_status(f"{self.phones.paired[0].name} has to be paired again",
                                    "Pair again")
        elif self.phones.paired:
            self.window.show_status(f"{self.phones.paired[0].name} is not connected",
                                    "Connect")
        else:
            self.window.show_status("No phone connected", "Connect phone")

    def _keep_batteries(self):
        """A phone that stays connected does not tell its level again to a Deskring that was
        closed and opened."""
        if self.phones.batteries:
            self._save("batteries", {"at": time.time(), "levels": self.phones.batteries})

    def _recall_batteries(self):
        kept = self.config["batteries"]
        if 0 <= time.time() - kept.get("at", 0) < BATTERY_SECONDS:
            self.phones.batteries.update(kept["levels"])

    def battery(self):
        """The phone's (percentage, whether it is charging, whether that is exact), or None."""
        peer = self.link.connected
        if peer and peer.battery:
            return (*peer.battery, True)
        address = next(iter(self.telephony.gateways.values()), "")
        level = self.telephony.batteries.get(address, self.phones.battery(address))
        return None if not address or level is None else (level, False, False)

    def _show_phone(self):
        address = next(iter(self.telephony.gateways.values()), "")
        link = self.link
        name = (self.phones.name_for(address) if address
                else self.phones.paired[0].name if self.phones.paired
                else link.paired["name"] if link.paired else "No phone")
        self.window.show_phone(name, bool(address),
                               bool(link.connected) if link.paired else None, self.battery())
        self.window.show_greeting()  # follows the time of day
        if address:
            self.connecting, self.starting, self.blocked = "", False, ""
        self.emit("state-changed")

    def show_tray(self):
        calls, connected = self.telephony.calls, bool(self.telephony.gateways)
        items = [("Phone connected" if connected else "Phone not connected", None), None]
        if calls:
            items.append(("Show call", self.call_window.present))
        if self.recorded:
            items.append(("Stop recording", self.stop_recording))
        items.append((f"Open {NAME}", self.window_present))
        favorites = [] if self.locked or calls else self.window.favorite_people()
        if favorites:
            items.append(("Favorites", [line for p in favorites
                                        for line in self._call_lines(p, connected)]))
        items.append(("Turn off Do not disturb", lambda: self.set_quiet("off")) if self.quiet
                     else ("Do not disturb", lambda: self.set_quiet(FOREVER)))
        silent = self.is_silent
        items.append(("Turn off Silent" if silent else "Silent",
                      lambda: self.set_silent(not silent)))
        if self.passcode.is_set and not self.locked:
            items.append(("Lock now", self.lock))
        items += [None, ("Quit and stop call alerts", self._quit)]
        self.tray.set_items(items)

    def _support(self):
        self.window_present()
        if not self.locked and self.config["setup"]:
            self.window.show_support()

    @property
    def asks_support(self):
        return is_time(self.config["support"], datetime.now())

    def support_asked(self):
        """Never to be asked again."""
        if not self.config["support"].get("done"):
            self._save("support", {"done": True})
            self.window.home.update()

    def _donate(self):
        self.support_asked()

        def opened(launcher, result):
            try:
                launcher.launch_finish(result)
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.tell(f"Could not open the browser. The page is {DONATIONS}")
        Gtk.UriLauncher.new(DONATIONS).launch(self.window, None, opened)

    def _call_lines(self, person, connected):
        """For the panel menu: the name, or a line for each of several numbers. Not a further
        menu: GNOME's panel is not made for menus that deep."""
        several = len(person.numbers) > 1
        return [(" · ".join(filter(None, (person.name, kind, number))) if several
                 else person.name, (lambda n=number: self.dial(n)) if connected else None)
                for number, kind in person.numbers]

    def sync_contacts(self, manual=False):
        address = next(iter(self.telephony.gateways.values()), "")
        if self.syncing or self.testing:
            return
        if not address:
            if manual:
                self.tell("Your phone is not connected")
            return
        self.syncing = True
        self.emit("state-changed")
        clears = self.clears

        def done(contacts, history, starred, error):
            self.syncing = False
            if clears != self.clears:
                self.emit("state-changed")
                return self.sync_contacts()  # if the phone is back, it was not asked yet
            self.sync_result = ("The phone did not share its contacts" if error else
                                f"{len(contacts)} phone numbers loaded")
            self.open_messages()  # after the contacts: one question at a time on the phone
            GLib.idle_add(lambda: self.emit("state-changed"))
            if error:
                if manual:
                    self.tell("Could not read contacts. Allow contact access for this "
                              "computer in the phone's Bluetooth settings.")
                print("Contact sync failed:", error, file=sys.stderr)
                if self.sync_retries:
                    self.sync_retries -= 1
                    GLib.timeout_add_seconds(30, lambda: self.sync_contacts() and False)
                return
            self.synced_at = datetime.now()
            self.book.set(contacts, self.book.history if history is None else history,
                          self.book.starred if starred is None else starred)
            self._renew_favorites()
            self.remove_reminders(settled(self.config["reminders"], self.book.history))
            self.window.show_book(self.book)
            self.call_window.show_calls(self.telephony.calls)
            if manual:
                self.tell(f"Loaded {len(contacts)} phone numbers")
        sync(Gio.bus_get_sync(Gio.BusType.SESSION), address, done)


def main():
    GLib.set_application_name(NAME)
    testing = os.environ.get("DESKRING_TEST") == "1"
    session = Gio.bus_get_sync(Gio.BusType.SESSION)
    took_over = take_over(session, lambda: phone_service(
        session, None if testing else Gio.bus_get_sync(Gio.BusType.SYSTEM)))
    if took_over is None:
        return 1
    app = App()
    app.took_over = took_over
    try:
        return app.run(sys.argv)
    finally:
        if DEV and app.took_over:
            bring_back()
