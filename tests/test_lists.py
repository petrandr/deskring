"""How calls and contacts are grouped. Apart from the other tests because GTK, once
loaded, keeps the test bus open and makes closing it wait half a minute."""
from datetime import date
import os
import sys
import unittest

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phonedesk.contacts import Contact, ContactBook, HistoryEntry  # noqa: E402
from phonedesk.mainwindow import call_items, contact_items  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
