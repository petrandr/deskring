"""Meetings from the calendar, and that they leave the user's own choices alone."""
from datetime import datetime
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

from gi.repository import GLib  # noqa: E402
from deskring.app import App  # noqa: E402
from deskring.meetings import MISSING, Meetings, join, judge  # noqa: E402
from deskring.phone.contacts import HistoryEntry  # noqa: E402
from deskring.phone.tracker import Call  # noqa: E402
from deskring.quiet import FOREVER  # noqa: E402

DAY = datetime(2026, 12, 28)


def at(hour, minute=0):
    return DAY.replace(hour=hour, minute=minute).timestamp()


class JudgeTest(unittest.TestCase):
    def judge(self, *lines, start="DTSTART;TZID=Europe/Nicosia:20261228T100000"):
        return judge("\r\n".join(("BEGIN:VEVENT", start, *lines, "END:VEVENT")),
                     "me@example.com")

    def test_what_keeps_busy(self):
        self.assertEqual(self.judge(), (True, False))
        self.assertEqual(self.judge(start="DTSTART:20261228T100000Z"), (True, False))
        for line in ("TRANSP:TRANSPARENT", "STATUS:CANCELLED",
                     "X-MICROSOFT-CDO-BUSYSTATUS:FREE"):
            self.assertFalse(self.judge(line)[0])
        for start in ("DTSTART;VALUE=DATE:20261228", "DTSTART:20261228"):
            self.assertFalse(self.judge(start=start)[0])
        self.assertTrue(self.judge("BEGIN:VALARM", "STATUS:CANCELLED", "END:VALARM")[0])

    def test_others_and_the_answer(self):
        other = "ATTENDEE;PARTSTAT=DECLINED:mailto:x@example.com"
        me = "ATTENDEE;CN=Me;PART\r\n STAT={}:mailto:Me@Example.com"
        self.assertEqual(self.judge(other), (True, True))
        self.assertEqual(self.judge(me.format("ACCEPTED")), (True, False))
        self.assertEqual(self.judge(other, me.format("TENTATIVE")), (True, True))
        self.assertEqual(self.judge(other, me.format("DECLINED")), (False, True))
        self.assertEqual(self.judge("ATTENDEE;CUTYPE=ROOM:mailto:r@example.com"), (True, False))

    def test_join(self):
        self.assertEqual(join([(5, 7), (1, 3), (3, 4), (2, 3), (8, 8)]), [(1, 4), (5, 7)])


class MeetingTest(unittest.TestCase):
    """A real App that was not started, at chosen times of one day."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.start_app()

    def start_app(self):
        for name, value in (("GLib.get_user_config_dir", mock.Mock(return_value=self.folder)),
                            ("move_over", mock.Mock(return_value=False))):
            patch = mock.patch("deskring.app." + name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.app = app = App()
        app.window, app.call_window, app.sound = mock.Mock(), mock.Mock(), mock.Mock()
        app.silent_action, app.book = mock.Mock(), mock.Mock(history=[])
        app.book.name_for.side_effect = {"99000001": "Anna"}.get
        app.book.contacts = []
        app.telephony = mock.Mock(calls=[])
        app.show_tray, app.send_notification = mock.Mock(), mock.Mock()
        app.meetings = Meetings("/")
        app.meetings.start = app.meetings.stop = mock.Mock()
        app.meetings.times = [(at(10), at(11), True), (at(14), at(15), False)]

    def pass_to(self, hour, minute=0, app=None):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return DAY.replace(hour=hour, minute=minute)
        with mock.patch("deskring.app.time.time", return_value=at(hour, minute)), \
                mock.patch("deskring.app.datetime", Clock):
            self.app._follow_quiet()
            if app:
                app()
        return self.app.is_silent, self.app.quiet

    def end(self, hour):
        return DAY.replace(hour=hour).isoformat(timespec="seconds")

    def test_silent_during_one(self):
        self.app.config["meetings"] = "silent"
        self.assertEqual(self.pass_to(9, 59), (False, ""))
        self.assertEqual(self.pass_to(10), (True, ""))
        self.assertIn("11:00", self.app.silent_text)
        self.assertEqual(self.pass_to(11), (False, ""))
        self.assertFalse(self.app.config["silent"])
        self.assertEqual(self.pass_to(14, 30), (False, ""))  # nobody else is in that one
        self.app.config["meetings-others"] = False
        self.assertEqual(self.pass_to(14, 30), (True, ""))

    def test_do_not_disturb_during_one(self):
        self.app.config["meetings"] = "quiet"
        self.assertEqual(self.pass_to(10, 30), (False, self.end(11)))
        self.assertEqual(self.pass_to(11), (False, ""))
        self.assertEqual(self.app.config["quiet"], "")

    def test_nothing_unless_chosen(self):
        self.assertEqual(self.pass_to(10, 30), (False, ""))

    def test_what_was_on_before_is_on_afterwards(self):
        for mode in ("silent", "quiet"):
            for silent in (False, True):
                for quiet, during, after in (
                        ("", "", ""), (FOREVER, FOREVER, FOREVER),
                        (self.end(12), self.end(12), self.end(12)),  # ends later than the meeting
                        (DAY.replace(hour=10, minute=30).isoformat(), None, "")):  # within it
                    with self.subTest(mode=mode, silent=silent, quiet=quiet):
                        self.start_app()
                        own = {"silent": silent, "quiet": quiet}
                        self.app.config.update(own, meetings=mode)
                        before = self.pass_to(9)
                        self.assertEqual(before, (silent, quiet))
                        now = self.pass_to(10, 45)
                        self.assertEqual(now[0], silent or mode == "silent")
                        if mode == "quiet":
                            self.assertEqual(now[1], during or self.end(11))
                        self.assertEqual(self.pass_to(11), (silent, after))
                        self.assertEqual({k: self.app.config[k] for k in own}, own)

    def test_also_after_a_restart_in_the_middle(self):
        self.app._save("meetings", "silent")
        self.app._save("silent", True)
        self.assertEqual(self.pass_to(10, 30), (True, ""))
        self.start_app()
        self.assertEqual(self.pass_to(10, 40), (True, ""))
        self.assertEqual(self.pass_to(11), (True, ""))

    def test_turned_on_by_hand_after_being_turned_off_in_one(self):
        self.app.config["meetings"] = "silent"
        self.assertEqual(self.pass_to(10, 10, lambda: self.app.set_silent(False)), (False, ""))
        self.assertEqual(self.pass_to(10, 30), (False, ""))  # and stays off for this meeting
        self.app.set_silent(True)
        self.assertEqual(self.pass_to(11), (True, ""))  # that was the user
        self.app.set_silent(False)
        self.app.config["meetings-others"] = False
        self.assertEqual(self.pass_to(14), (True, ""))  # the next one counts again

    def test_do_not_disturb_turned_off_in_one(self):
        self.app.config["meetings"] = "quiet"
        self.pass_to(10, 10, lambda: self.app.set_quiet("off"))
        self.assertEqual(self.pass_to(10, 20), (False, ""))

    def test_the_switch_follows_a_change_of_the_setting_in_one(self):
        def shown():
            return self.app.silent_action.set_state.call_args[0][0].unpack()
        for mode, on in (("silent", True), ("quiet", False), ("silent", True), ("", False)):
            self.pass_to(10, 30, lambda m=mode: self.app.set_option("meetings", m))
            self.assertEqual((shown(), self.app.is_silent), (on, on))

    def test_it_ends_the_ringing(self):
        self.app.config.update({"meetings": "quiet", "quiet-favorites": False})
        self.app.telephony.calls = [Call("/c", "/ag1", "99123456", "", "incoming")]
        self.pass_to(9, 59)
        self.app.sound.stop.assert_not_called()
        self.pass_to(10)
        self.app.sound.stop.assert_called()

    def test_who_called(self):
        self.app.config["meetings"] = "silent"

        def called(number, minute, way="missed", hour=10):
            return HistoryEntry("", number, way, DAY.replace(
                hour=hour, minute=minute).isoformat())
        self.pass_to(10, 5)
        self.app.book.history = [
            called("99000003", 50, "dialed"), called("99000003", 40), called("99000001", 30),
            called("99000001", 20), called("99000002", 59, hour=9)]
        self.pass_to(11)
        (alert, note), _ = self.app.send_notification.call_args
        self.assertIn(alert, self.app.config["missed-alerts"])  # cleared with the others
        with mock.patch("deskring.app.Gio.Notification.new") as new:
            self.app._meeting_over(at(10))
            new.assert_called_with("Anna called during your meeting")
            self.app.book.history.insert(0, called("99000004", 55))
            self.app._meeting_over(at(10))
            new.assert_called_with("2 people called during your meeting")
        self.app.send_notification.reset_mock()
        self.app.book.history = []
        self.app._meeting_over(at(10))
        self.app.send_notification.assert_not_called()


class ReaderTest(unittest.TestCase):
    def read(self, program):
        meetings, changes = Meetings("/"), []
        meetings.connect("changed", lambda *_: changes.append((meetings.state, meetings.times)))
        with mock.patch("deskring.meetings.sys.executable", "/bin/sh"), mock.patch(
                "deskring.meetings.subprocess.Popen", side_effect=lambda _c, **options: POPEN(
                    ["sh", "-c", program], **options)):
            meetings.start()
            until = time.monotonic() + 5
            while meetings._reading and time.monotonic() < until:
                GLib.MainContext.default().iteration(False)
                time.sleep(0.005)
        meetings.stop()
        return changes

    def test_what_it_tells(self):
        said = json.dumps({"calendars": True, "times": [[1, 2, True]]})
        self.assertEqual(self.read(f"echo '{said}'; echo nonsense"), [("ready", [(1, 2, True)])])
        self.assertEqual(self.read('echo \'{"calendars": false, "times": []}\''), [("none", [])])
        self.assertEqual(self.read(f"exit {MISSING}"), [("missing", [])])
        self.assertEqual(self.read("exit 1"), [])  # what was known still counts


POPEN = __import__("subprocess").Popen

if __name__ == "__main__":
    unittest.main()
