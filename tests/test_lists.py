"""How calls and contacts are grouped. Apart from the other tests because GTK, once
loaded, keeps the test bus open and makes closing it wait half a minute."""
from datetime import date, datetime, timedelta
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.app import App, DEFAULTS  # noqa: E402
from deskring.away import Absence  # noqa: E402
from deskring.phone.ofono import OFono  # noqa: E402
from deskring.phone.telephony import Telephony  # noqa: E402
from deskring.phone.contacts import Contact, ContactBook, HistoryEntry  # noqa: E402
from deskring.ui.homepage import calls_to_return, headline  # noqa: E402
from deskring.ui.mainwindow import call_items, contact_items  # noqa: E402
from deskring.phone.messages import Message  # noqa: E402
from deskring.ui.messagespage import arrange  # noqa: E402
from deskring.quiet import quiet_until, turned  # noqa: E402
from deskring.reminders import choices, due, settled, time_text  # noqa: E402
from deskring.phone.tracker import Call  # noqa: E402
from deskring.words import battery_text  # noqa: E402


class ListTest(unittest.TestCase):
    def test_calls_fold_by_day_and_person(self):
        book = ContactBook()
        calls = [("99123456", "missed", "2026-12-23T10:00:00"),
                 ("+35799123456", "missed", "2026-12-23T09:00:00"),
                 ("99123456", "dialed", "2026-12-23T08:00:00"),
                 ("99123456", "dialed", "2026-12-22T08:00:00"),
                 ("", "received", "2026-12-19T08:00:00"), ("1", "received", "")]
        book.set([Contact("Anna", "+357 99 123456")],
                 [HistoryEntry("", n, d, w) for n, d, w in calls])
        items = call_items(book, date(2026, 12, 23))
        self.assertEqual([(i.title, i.section[1], i.trailing, i.missed) for i in items], [
            ("Anna (2)", "Today", "10:00", True), ("Anna", "Today", "08:00", False),
            ("Anna", "Yesterday", "08:00", False), ("Private number", "Saturday", "08:00", False),
            ("1", "Earlier", "", False)])

    def test_one_row_per_person(self):
        book = ContactBook()
        book.set([Contact("Anna", "+357 99 123456", "Mobile"), Contact("Anna", "99123456"),
                  Contact("Anna", "22000111", "Work"), Contact("Όλγα", "1"),
                  Contact("7Eleven", "2", "Work")], [])
        items = contact_items(book)
        self.assertEqual([(i.title, i.subtitle, i.section[1]) for i in items], [
            ("Anna", "2 numbers", "A"), ("Όλγα", "1", "Ο"), ("7Eleven", "Work · 2", "#")])
        self.assertEqual(items[0].numbers, [("+357 99 123456", "Mobile"), ("22000111", "Work")])

    def test_contacts_by_letter(self):
        book = ContactBook()
        book.set([Contact(n, str(i)) for i, n in enumerate(
            ("+1 shop", "Zoe", "émile", "Eva", "Ωμέγα", "Όλγα", "Οδυσσέας", "😀", "ßen"))], [])
        self.assertEqual([(i.title, i.section[1]) for i in contact_items(book)], [
            ("émile", "E"), ("Eva", "E"), ("ßen", "S"), ("Zoe", "Z"), ("Οδυσσέας", "Ο"),
            ("Όλγα", "Ο"), ("Ωμέγα", "Ω"), ("+1 shop", "#"), ("😀", "#")])


class HomeTest(unittest.TestCase):
    def test_calls_to_return(self):
        history = [HistoryEntry("", n, d, w) for n, d, w in (
            ("99123456", "missed", "2026-12-23T10:00:00"),
            ("+35799123456", "missed", "2026-12-23T09:00:00"),
            ("99123456", "dialed", "2026-12-23T08:00:00"),
            ("99123456", "missed", "2026-12-23T07:00:00"),
            ("22000111", "received", "2026-12-22T09:00:00"),
            ("22000111", "missed", "2026-12-22T08:00:00"),
            ("", "missed", "2026-12-22T07:00:00"), ("25000111", "missed", ""),
            ("24000111", "missed", "2026-12-20T08:00:00"),
            ("23000111", "missed", "2026-12-01T08:00:00"))]
        now = datetime(2026, 12, 23, 12)

        def numbers(dismissed):
            return [(h.number, n) for h, n in calls_to_return(history, dismissed, now)]
        self.assertEqual(numbers({}), [("99123456", 2), ("24000111", 1)])
        self.assertEqual(numbers({"99123456": "2026-12-23T09:00:00",
                                  "24000111": "2026-12-20T08:00:00"}), [("99123456", 1)])

    def test_headline(self):
        self.assertEqual([headline(*n) for n in ((0, 0), (1, 0), (2, 1), (0, 3))], [
            "You're all caught up", "1 missed call", "2 missed calls and 1 new message",
            "3 new messages"])


class DeclineTest(unittest.TestCase):
    """A message goes out once the declined call is over, and only then."""
    def replies(self, *calls):
        app = mock.Mock(declining={"/ag1/call1": ("99123456", "Anna", "Later")})
        App._send_replies(app, [Call(p, "/ag1", "99123456", "", s) for p, s in calls])
        return [c.args[:2] for c in app.messages.send.call_args_list], len(app.declining)

    def test_sending(self):
        self.assertEqual(self.replies(("/ag1/call1", "incoming")), ([], 1))
        self.assertEqual(self.replies(("/ag1/call2", "active")), ([("99123456", "Later")], 0))
        self.assertEqual(self.replies(("/ag1/call1", "active")), ([], 0))  # answered there


class SettingsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = mock.Mock(config=dict(DEFAULTS), save_failed=False,
                             config_path=os.path.join(folder.name, "sub", "config.json"))
        self.app._save = lambda *args: App._save(self.app, *args)

    def saved(self):
        with open(self.app.config_path) as f:
            return json.load(f)

    def test_full_disk(self):
        self.app._save("name", "Anna")
        self.assertEqual(os.stat(self.app.config_path).st_mode & 0o777, 0o600)
        with mock.patch("deskring.app.os.fsync", side_effect=OSError("full")), mock.patch(
                "sys.stderr"):
            self.app._save("name", "Eva")
            self.app._save("name", "Eva")
        self.assertEqual((self.saved()["name"], self.app.config["name"]), ("Anna", "Eva"))
        self.app.tell.assert_called_once()
        self.assertEqual(os.listdir(os.path.dirname(self.app.config_path)), ["config.json"])
        self.app._save("silent", True)
        self.assertEqual(self.saved()["name"], "Eva")

    def test_favorites_from_earlier_versions(self):
        self.app.book = ContactBook()
        self.app.book.set([Contact("Anna", "+12125550123"), Contact("Eva", "+35799123456"),
                           Contact("Bob", "+12025550199"), Contact("Zoe", "+13025550199")], [])
        self.app.config["favorites"] = {"25550123": True, "99123456": True, "25550199": True}
        App._renew_favorites(self.app)
        self.assertEqual(self.saved()["favorites"],
                         {"2125550123": True, "99123456": True, "25550199": True})


class AwayTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.absence = Absence(lambda: self.now)

    def after(self, seconds, here=False, limit=60):
        self.now += seconds
        return self.absence.due(here, limit)

    def test_once_each_time_the_phone_leaves(self):
        self.assertFalse(self.after(900))  # it was never here
        self.after(5, here=True)
        self.assertEqual([self.after(5) for _ in range(14)], [False] * 11 + [True, False, False])
        self.after(5, here=True)
        self.assertFalse(self.after(5))
        self.assertTrue(self.after(60))

    def test_a_short_dropout(self):
        self.after(0, here=True)
        self.assertFalse(self.after(50))
        self.after(5, here=True)
        self.assertFalse(self.after(50))

    def test_sleep_counts(self):
        self.after(0, here=True)
        self.assertTrue(self.after(8 * 3600))

    def test_choosing_while_the_phone_is_away(self):
        self.after(0, here=True)
        self.assertFalse(self.after(900, limit=0))
        self.absence.restart()
        self.assertFalse(self.after(50))
        self.assertTrue(self.after(10))

    def app(self, **config):
        app = mock.Mock(config=DEFAULTS | config, phone_texts=["Anna Hello"],
                        away={k: Absence(lambda: self.now)
                              for k in ("lock", "clear", "notifications")})
        self.follow(app, 0, True, True)
        return app

    def follow(self, app, seconds, phone, link):
        self.now += seconds
        app.telephony.gateways = {"/ag1": "00:00:00:00:00:01"} if phone else {}
        app.link.connected = link
        App._follow_absence(app)
        return (app.lock.call_count, app._forget_phone_data.call_count,
                app._forget_notifications.call_count)

    def test_what_happens_when(self):
        self.assertEqual(self.follow(self.app(), 9000, False, False), (0, 0, 0))
        app = self.app(**{"away-lock": True, "away-clear": 5})
        self.assertEqual(self.follow(app, 60, False, False), (1, 0, 0))
        self.assertEqual(self.follow(app, 240, False, False), (1, 1, 1))
        self.assertEqual(app.phone_texts, [])
        self.assertEqual(self.follow(app, 9000, False, False), (1, 1, 1))

    def test_notifications_stay_while_the_phone_is_reachable(self):
        app = self.app(**{"away-clear": 1})
        self.assertEqual(self.follow(app, 9000, True, False), (0, 0, 0))
        self.assertEqual(self.follow(app, 9000, False, True), (0, 1, 0))
        self.assertEqual(self.follow(app, 60, False, False), (0, 1, 1))

    def test_a_contact_download_that_ends_after_clearing(self):
        app = mock.Mock(testing=False, syncing=False, clears=0, resets=0)
        app.telephony.gateways = {"/ag1": "00:00:00:00:00:01"}
        with mock.patch("deskring.app.sync") as sync, mock.patch("deskring.app.Gio"):
            App.sync_contacts(app)
            app.clears += 1
            sync.call_args.args[2]([Contact("Anna", "99123456")], [], [], "")
        app.book.set.assert_not_called()
        app.sync_contacts.assert_called_once()  # the phone may be back by now


class BatteryTest(unittest.TestCase):
    def test_the_exact_level_comes_first(self):
        app = mock.Mock()
        app.telephony.gateways, app.telephony.batteries = {"/ag1": "00:01"}, {}
        app.link.connected.battery = (43, True)
        app.phones.battery.return_value = 40
        self.assertEqual(App.battery(app), (43, True, True))
        app.link.connected = None
        self.assertEqual(App.battery(app), (40, False, False))
        app.telephony.batteries = {"00:01": 60}
        self.assertEqual(App.battery(app), (60, False, False))
        app.telephony.gateways = {}
        self.assertIsNone(App.battery(app))

    def test_kept_while_deskring_is_closed(self):
        app = mock.Mock(config=dict(DEFAULTS))
        app.phones.batteries = {"/dev": 40}
        app._save = app.config.__setitem__
        App._keep_batteries(app)
        for passed, known in ((60, {"/dev": 40}), (4000, {}), (-60, {})):
            app.phones.batteries = {}
            with mock.patch("deskring.app.time.time", return_value=time.time() + passed):
                App._recall_batteries(app)
            self.assertEqual(app.phones.batteries, known)
        app.config = dict(DEFAULTS)
        App._recall_batteries(app)  # the first start
        self.assertEqual(app.phones.batteries, {})

    def test_text(self):
        self.assertEqual([battery_text(*a) for a in ((43, True), (40, False), (0, False),
                                                     (0, True))],
                         ["43%", "about 40%", "below 20%", "0%"])


class ArrivalTest(unittest.TestCase):
    """Bluetooth connected the phone, and the calling service does not have it."""
    def app(self, **values):
        app = mock.Mock(**{"connecting": "Phone", "blocked": "", "testing": False, "starting": True, **values})
        app.telephony.gateways, app.phones.attempts = {}, False
        return app

    def test_connecting_ends(self):
        app = self.app()
        App._not_arrived(app, "Phone")
        self.assertEqual(app.connecting, "")
        app.tell.assert_called_once()
        app = self.app(connecting="")  # nobody waits for it
        App._not_arrived(app, "Phone")
        app.tell.assert_not_called()

    def test_not_when_it_arrived_or_is_tried_again(self):
        for gateways, attempts in (({"/ag1": "00:01"}, False), ({}, True)):
            app = self.app()
            app.telephony.gateways, app.phones.attempts = gateways, attempts
            App._not_arrived(app, "Phone")
            self.assertEqual(app.connecting, "Phone")
            app._check_blocked.assert_not_called()

    def test_blocked(self):
        for service, text, gateways, shown in (
                (OFono, "Restart", {}, "Restart"), (Telephony, "Remove", {}, "Remove"),
                (OFono, "", {}, ""), (Telephony, "Remove", {"/ag1": "00:01"}, "")):
            app = self.app()
            app.telephony = mock.Mock(spec=service, gateways=gateways)
            with mock.patch("deskring.app.hindrance", return_value=text) as look, \
                    mock.patch("deskring.app.threading.Thread") as thread, \
                    mock.patch("deskring.app.GLib.idle_add", lambda run, *a: run(*a)):
                App._check_blocked(app)
                thread.call_args[1]["target"]()
            look.assert_called_once_with(service is OFono)
            self.assertEqual((app.blocked, app.connecting), (shown, "" if shown else "Phone"))
        self.assertEqual(App.waiting_for(self.app(blocked="Restart", config={"messages": True},
                                                  messages=mock.Mock(found={})), "messages"), "")


class SilentTest(unittest.TestCase):
    def test_calls_and_messages_make_no_sound(self):
        for silent in (False, True):
            app = mock.Mock(config=dict(DEFAULTS), is_silent=silent)
            app.telephony.calls, app.silenced.return_value = [], False
            app.display_name.return_value = "Anna"
            app.window.messages.open_now = ""
            App._announce(app, Call("/c", "/ag1", "99123456", "", "incoming"))
            with mock.patch("deskring.app.GLib.timeout_add_seconds"):
                App._message_arrived(app, None, mock.Mock(address="99123456"))
            self.assertEqual((app.sound.ring.called, app.sound.play.called),
                             (not silent, not silent))
            app.send_notification.assert_called_once()  # the call is still shown

    def test_turned_on_while_it_rings(self):
        app = mock.Mock(config=dict(DEFAULTS))
        App.set_option(app, "silent", True)
        app.sound.stop.assert_called_once()
        app._show_silent.assert_called_once()

    def test_the_setting_it_replaced(self):
        for saved, silent in (({"ring": False}, True), ({"ring": True}, False), ({}, False)):
            with tempfile.TemporaryDirectory() as folder:
                os.mkdir(folder + "/deskring")
                with open(folder + "/deskring/config.json", "w") as f:
                    json.dump(saved, f)
                with mock.patch("deskring.app.GLib.get_user_config_dir", return_value=folder), \
                        mock.patch("deskring.app.FOLDER", "deskring"), \
                        mock.patch("deskring.app.move_over", return_value=False):
                    app = App()
            self.assertEqual((app.config["silent"], "ring" in app.config), (silent, False))


class NotificationTest(unittest.TestCase):
    def test_no_disguised_links(self):
        link = '<a href="https://example.com">Your bank</a> & co'
        for answers, shown in (((True,), link), ((False, ["body"]), link), (
                (False, ["body", "body-markup"]),
                '&lt;a href="https://example.com"&gt;Your bank&lt;/a&gt; &amp; co')):
            app = mock.Mock(markup=None)
            app.get_dbus_connection().call_sync.return_value.unpack.side_effect = [
                (a,) for a in answers]
            self.assertEqual([App.plain(app, link) for _ in range(2)], [shown] * 2)

    def test_whether_the_phone_showed_a_message(self):
        app = mock.Mock(phone_texts=[(time.monotonic(), "Anna On my way, see you"),
                                     (time.monotonic() - 900, "Eva Old news")])
        app.book.name_for.return_value = "Anna"
        for text, shown in (("On my\nway", True), ("Old news", False), ("Other", False),
                            ("", True)):
            self.assertEqual(App._phone_showed(app, Message(
                "1", "99123456", "", text, "", False)), shown, text)

    def test_banner_when_the_phone_sends_none(self):
        for fresh, came, expected in (({"99123456"}, False, 1), ({"99123456"}, True, 0),
                                      (set(), False, 0)):
            app = mock.Mock(telephony=mock.Mock(calls=[]), config=dict(DEFAULTS))
            app.window.messages.open_now = ""
            app._phone_showed.return_value = came
            with mock.patch("deskring.app.GLib.timeout_add_seconds") as later:
                App._message_arrived(app, None, mock.Mock(address="99123456"))
            app._show_arrived.assert_not_called()
            app.window.messages.fresh = fresh
            later.call_args.args[1]()
            self.assertEqual(app._show_arrived.call_count, expected)


class FakeBox:
    """Of Gtk.Box, what arrange() uses. The real one needs a screen."""
    def __init__(self):
        self.children = []

    def _place(self, child, before):
        self.children.insert(self.children.index(before) + 1 if before else 0, child)

    insert_child_after = _place

    def reorder_child_after(self, child, before):
        self.children.remove(child)
        self._place(child, before)

    def remove(self, child):
        self.children.remove(child)


class ArrangeTest(unittest.TestCase):
    def test_what_is_there_stays(self):
        box, built, widgets = FakeBox(), [], {}

        def build(key):
            child = mock.Mock(key=key)
            child.get_prev_sibling = lambda: (
                [None] + box.children)[box.children.index(child)]
            built.append(key)
            return child
        for wanted, new in (("cd", "cd"), ("cde", "e"), ("abcde", "ab"), ("abcxe", "x"),
                            ("ecb", ""), ("", "")):
            built.clear()
            widgets = arrange(box, widgets, list(wanted), build)
            self.assertEqual(("".join(c.key for c in box.children), "".join(built)),
                             (wanted, new))
            self.assertEqual(list(widgets), list(wanted))


class ReminderTest(unittest.TestCase):
    now = datetime(2026, 12, 31, 22, 30)

    def test_times(self):
        at = [a for _label, a in choices(self.now)]
        self.assertEqual(at[0] - self.now, timedelta(minutes=10))
        self.assertEqual(at[-1], datetime(2027, 1, 1, 9))
        self.assertEqual([time_text(t, self.now) for t in (
            "2026-12-31T23:00:00", "2027-01-01T09:00:00", "2026-12-30T08:05:00")],
            ["23:00", "tomorrow at 09:00", "Yesterday, 08:05"])

    def test_due_and_settled(self):
        reminders = {k: {"set": "2026-12-31T20:00:00", "at": at} for k, at in (
            ("99123456", "2026-12-31T22:30:00"), ("99777888", "2026-12-31T22:31:00"))}
        self.assertEqual(due(reminders, self.now), ["99123456"])
        history = [HistoryEntry("", n, d, w) for n, d, w in (
            ("+35799123456", "dialed", "2026-12-31T21:00:00"),
            ("99777888", "missed", "2026-12-31T21:00:00"),
            ("99777888", "received", "2026-12-31T19:00:00"),
            ("1", "received", "2026-12-31T21:00:00"))]
        self.assertEqual(settled(reminders, history), {"99123456"})


class QuietTest(unittest.TestCase):
    def until(self, now, **changes):
        return quiet_until(dict(DEFAULTS) | {k.replace("_", "-"): v for k, v in changes.items()},
                           datetime.fromisoformat(now))

    def test_daily(self):
        for now, ends in (("2026-12-24T21:59:59", ""), ("2026-12-24T22:00:00", "2026-12-25"),
                          ("2026-12-25T06:59:00", "2026-12-25"), ("2026-12-25T07:00:00", "")):
            self.assertEqual(self.until(now, quiet_daily=True), ends and ends + "T07:00:00")
        work = {"quiet_daily": True, "quiet_from": "09:00", "quiet_to": "11:30"}
        self.assertEqual(self.until("2026-12-24T10:00:00", **work), "2026-12-24T11:30:00")
        self.assertEqual(self.until("2026-12-24T23:00:00", **work), "")
        self.assertEqual(self.until("2026-12-24T09:00:00", **work | {"quiet_to": "09:00"}), "")
        self.assertEqual(self.until("2026-12-24T23:00:00"), "")  # not turned on

    def test_choices(self):
        now, config = datetime(2026, 12, 24, 23), dict(DEFAULTS) | {"quiet-daily": True}

        def choose(choice, at=now):
            config.update(turned(config, choice, at))
            return quiet_until(config, at)
        self.assertEqual(choose("30"), "2026-12-25T07:00:00")  # the daily one is longer
        self.assertEqual(choose("morning"), "2026-12-25T08:00:00")
        self.assertEqual(choose("on"), "on")
        self.assertEqual(choose("off"), "")
        self.assertEqual(quiet_until(config, datetime(2026, 12, 25, 6)), "")
        self.assertEqual(quiet_until(config, datetime(2026, 12, 25, 23)), "2026-12-26T07:00:00")
        self.assertEqual(choose("60", datetime(2026, 12, 25, 12)), "2026-12-25T13:00:00")
        self.assertRaises(ValueError, turned, config, "nonsense", now)


class FavoriteTest(unittest.TestCase):
    def test_the_phones_stars_unless_changed_here(self):
        saved = {}
        app = mock.Mock(book=ContactBook(), config={"favorites": saved})
        app._save = lambda key, value: app.config.__setitem__(key, value)
        app.book.set([], [], ["+357 99 123456"])

        def favorite(*numbers):
            return App.is_favorite(app, numbers)

        def star(on, *numbers):
            App.set_favorite(app, numbers, on)
        self.assertTrue(favorite("22000111", "99123456"))  # any number of the person
        self.assertFalse(favorite("22000111"))
        star(True, "+35777000000")
        self.assertTrue(favorite("77 000 000"))
        self.assertEqual(app.config["favorites"], {"77000000": True})
        star(False, "99123456")
        self.assertFalse(favorite("99123456"))
        star(True, "99123456")   # as on the phone again: nothing to remember
        star(False, "77000000")
        self.assertEqual((app.config["favorites"], saved), ({}, {}))


class BluetoothNameTest(unittest.TestCase):
    def test_remembers_the_name_from_before(self):
        for original, own, before in (("laptop", True, ""), ("My own", False, "My own")):
            app = mock.Mock(config={"bluetooth-name": "", "bluetooth-name-before": ""})
            app._save = app.config.__setitem__
            now, asked, errors = [original, own], [], []

            def rename(name, on_done):
                asked.append(name)
                found, now[:] = tuple(now), [name or "laptop", not name]
                on_done("", *found)
            app.bluetooth.rename = rename
            for name in ("Deskring", "Desk", ""):
                App.set_bluetooth_name(app, name, errors.append)
            self.assertEqual((asked, now[0]), (["Deskring", "Desk", before], original))
            self.assertEqual((app.config["bluetooth-name"], errors), ("", [""] * 3))

            app.bluetooth.rename = lambda _name, on_done: on_done("No", original, own)
            App.set_bluetooth_name(app, "Deskring", errors.append)
            self.assertEqual((app.config["bluetooth-name"], errors[-1]), ("", "No"))


if __name__ == "__main__":
    unittest.main()
