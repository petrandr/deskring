"""How calls and contacts are grouped. Apart from the other tests because GTK, once
loaded, keeps the test bus open and makes closing it wait half a minute."""
from datetime import date, datetime, timedelta
import os
import sys
import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phonedesk.app import App, DEFAULTS  # noqa: E402
from phonedesk.contacts import Contact, ContactBook, HistoryEntry  # noqa: E402
from phonedesk.homepage import calls_to_return, headline  # noqa: E402
from phonedesk.mainwindow import call_items, contact_items  # noqa: E402
from phonedesk.quiet import quiet_until, turned  # noqa: E402
from phonedesk.reminders import choices, due, settled, time_text  # noqa: E402
from phonedesk.tracker import Call  # noqa: E402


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
            ("Anna", "2 numbers", "A"), ("Όλγα", "1", "Ό"), ("7Eleven", "Work · 2", "#")])
        self.assertEqual(items[0].numbers, [("+357 99 123456", "Mobile"), ("22000111", "Work")])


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
            for name in ("PhoneDesk", "Desk", ""):
                App.set_bluetooth_name(app, name, errors.append)
            self.assertEqual((asked, now[0]), (["PhoneDesk", "Desk", before], original))
            self.assertEqual((app.config["bluetooth-name"], errors), ("", [""] * 3))

            app.bluetooth.rename = lambda _name, on_done: on_done("No", original, own)
            App.set_bluetooth_name(app, "PhoneDesk", errors.append)
            self.assertEqual((app.config["bluetooth-name"], errors[-1]), ("", "No"))


if __name__ == "__main__":
    unittest.main()
