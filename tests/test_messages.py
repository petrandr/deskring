import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from gi.repository import Gio, GLib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from fake_obex import FakeObex  # noqa: E402
from deskring.phone.messages import (Message, Messages, bmessage, can_reply,  # noqa: E402
                                     conversation_key, conversations_from, text_of)


class FormatTest(unittest.TestCase):
    def test_what_is_sent(self):
        text = "Γεια!\nEND:MSG\n/END:MSG\nend"
        data = bmessage("+35799123456", text)
        body = data[data.index(b"BEGIN:MSG"):data.index(b"END:BBODY")]
        self.assertIn(b"\r\nLENGTH:%d\r\n" % len(body), data)
        self.assertIn(b"\r\nTEL:+35799123456\r\n", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertEqual(text_of(data), text)

    def test_conversations(self):
        def message(i, address, mine=False, name="", read=True):
            return Message(str(i), address, name, f"text {i}", f"2026-12-24T10:00:0{i}", mine,
                           read)
        found = conversations_from([
            message(1, "+357 99 123456", name="Anna"), message(3, "99123456", True),
            message(2, "3 Bank", read=False), message(4, "BANK 3"), message(0, "")])
        self.assertEqual([(c.key, [m.id for m in c.messages]) for c in found],
                         [("bank 3", ["4"]), ("99123456", ["1", "3"]), ("3 bank", ["2"])])
        self.assertEqual((found[1].name, len(found[2].unread)), ("Anna", 1))
        self.assertEqual(conversation_key("+35799123456"), conversation_key("99 123456"))
        self.assertEqual([can_reply(a) for a in ("+35799123456", "1212", "Bank", "a@b.c",
                                                 "99123456;99111111", "")],
                         [True, True, False, False, False, False])


class MessagesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        patch = mock.patch("deskring.phone.messages.GLib.get_user_runtime_dir", lambda: self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        bus = Gio.TestDBus()
        bus.up()
        self.addCleanup(bus.stop)
        self.buses = [Gio.DBusConnection.new_for_address_sync(
            bus.get_bus_address(), Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION) for _ in range(2)]
        for connection in self.buses:
            connection.set_exit_on_close(False)
        self.obex = FakeObex(self.buses[0])
        self.long = "Καλημέρα\n" + "x" * 300
        self.first = self.obex.add("inbox", "+35799123456", self.long, "20261224T090000", "Anna")
        self.obex.add("inbox", "Bank", "Your code", "20261224T091000", read=False)
        self.obex.add("sent", "99123456", "Hello", "20261224T092000")
        self.obex.add("inbox", "99123456", "", "20261224T080000", kind="mms")
        self.messages = Messages(self.buses[1])
        self.arrived, self.errors = [], []
        self.messages.connect("arrived", lambda _m, message: self.arrived.append(message.text))

    def until(self, condition):
        deadline = time.monotonic() + 8
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    def spin(self, seconds):
        end = time.monotonic() + seconds
        self.until(lambda: time.monotonic() > end)

    def open(self):
        self.messages.open("AA")
        self.until(lambda: self.messages._complete_list)  # the older ones too

    def test_loading_and_reading(self):
        self.open()
        anna, bank = self.messages.conversations
        self.assertEqual([m.text[:5] for m in anna.messages], ["", "Καλημ", "Hello"])
        self.assertTrue(anna.messages[0].picture and anna.messages[1].cut)
        self.messages.read(anna)
        self.until(lambda: self.messages.found[self.first].text == self.long)
        self.messages.read(bank)
        self.assertFalse(self.messages.conversations[1].unread)
        self.until(lambda: all(m[5] for m in self.obex.messages.values()))  # on the phone too
        self.messages.refresh()
        self.until(lambda: not self.messages._refreshing)
        self.assertEqual(self.messages.found[self.first].text, self.long)  # still whole
        self.assertEqual((self.arrived, os.listdir(self.folder + "/deskring")), ([], []))

    def test_newest_first_and_then_the_rest_in_one_go(self):
        for i in range(130):
            self.obex.add("inbox", "99777888", f"Old {i}", f"20261223T{i // 60:02}{i % 60:02}00",
                          read=i % 10 > 0)
        seen = []
        self.messages.connect("changed", lambda m: seen.append(
            (m.state, len(m.found), sum(x.mine for x in m.found.values()))))
        self.open()
        self.spin(0.5)
        first = next(s for s in seen if s[1])
        self.assertEqual(first, ("ready", 26, 1))  # never those received without those sent
        self.assertEqual({s[1] for s in seen}, {0, 26, 134})
        self.assertEqual(self.arrived, [])  # old ones that are unread are not news

    def test_a_message_that_comes_while_the_rest_loads(self):
        for i in range(130):
            self.obex.add("inbox", "99777888", f"Old {i}", f"20261223T{i // 60:02}{i % 60:02}00")
        self.messages.open("AA")
        self.until(lambda: self.messages.state == "ready")
        self.obex.add("inbox", "99777888", "News", "20261224T100000", read=False, report=True)
        self.until(lambda: self.arrived)
        self.until(lambda: self.messages._complete_list)
        self.spin(1)
        self.assertEqual((self.arrived, len(self.messages.found)), (["News"], 135))

    def test_reading_all(self):
        self.obex.add("inbox", "Shop", "Sale", "20261224T070000", read=False)
        self.open()

        def unread():
            return sum(len(c.unread) for c in self.messages.conversations)
        done = []
        self.obex.broken = True
        self.messages.read_all(done.append)
        self.assertEqual(unread(), 0)
        self.until(lambda: done)
        self.assertEqual((done, unread()), ([2], 2))  # the phone still has them as unread
        self.obex.broken = False
        self.messages.read_all(done.append)
        self.until(lambda: len(done) == 2)
        self.assertEqual((done[1], unread()), (0, 0))
        self.assertTrue(all(m[5] for m in self.obex.messages.values()))

    def test_new_and_deleted_messages(self):
        self.open()
        self.obex.add("inbox", "99123456", "News", "20261224T100000", read=False, report=True)
        self.until(lambda: self.arrived)
        lists = [e for e in self.obex.log if e[0] == "ListMessages"]
        self.spin(1)  # listing them announces nothing new
        self.assertEqual(len([e for e in self.obex.log if e[0] == "ListMessages"]), len(lists))
        self.assertEqual(self.arrived, ["News"])
        gone = next(p for p, m in self.obex.messages.items() if m[1] == "Bank")
        self.obex.messages.pop(gone)
        self.messages.refresh()
        self.until(lambda: gone not in self.messages.found)

    def test_sending(self):
        self.open()
        self.messages.send("+357 99-123456", "On my\nway", self.errors.append)
        states = lambda: [m.state for m in self.messages.found.values() if m.state]  # noqa: E731
        self.assertEqual(states(), ["sending"])
        self.until(lambda: states() == ["passed"])
        folder, data = self.obex.pushed[0]
        self.assertEqual((folder, text_of(data)), ("outbox", "On my\nway"))
        self.assertIn(b"TEL:+35799123456\r\n", data)
        self.obex.deliver("20261224T110000")
        self.until(lambda: not states())  # the phone's own takes its place
        self.until(lambda: [m.text for m in self.messages.conversations[0].messages][-2:]
                   == ["Hello", "On my\nway"])
        self.obex.broken = True
        self.messages.send("99123456", "Again", self.errors.append)
        self.until(lambda: self.errors)
        self.assertEqual((states(), len(self.obex.pushed)), ([], 1))
        self.assertEqual(os.listdir(self.folder + "/deskring"), [])

    def test_phone_leaves_while_sending(self):
        self.open()
        self.messages.send("99123456", "x", self.errors.append)
        self.messages.close()
        self.assertEqual(len(self.errors), 1)
        self.spin(0.3)
        self.assertEqual((len(self.errors), len(self.messages.found)), (1, 4))

    def test_a_lost_session_and_a_phone_that_leaves(self):
        self.open()
        self.obex.session = False
        self.messages.refresh()
        self.until(lambda: not self.messages._refreshing)
        self.assertEqual(self.messages.state, "ready")
        self.messages.close()
        self.assertEqual((self.messages.state, len(self.messages.found)), ("off", 4))
        self.messages.send("99123456", "x", self.errors.append)
        self.assertEqual(self.errors, ["Your phone is not connected"])
        self.messages.close(forget=True)
        self.assertEqual(self.messages.conversations, [])

    def test_emojis(self):
        """The phone's list leaves them out."""
        self.obex.add("inbox", "Shop", "Sale \U0001f389\nnow", "20261224T080000")
        self.obex.add("inbox", "99777888", "Old \U0001f602", "20261224T070000")
        self.obex.add("inbox", "99777888", "New", "20261224T071000")
        self.open()

        def texts(key):
            return [m.text for c in self.messages.conversations if c.key == key
                    for m in c.messages]
        self.until(lambda: texts("shop") == ["Sale \U0001f389\nnow"])  # without opening it
        self.until(lambda: texts("99777888") == ["Old \U0001f602", "New"])
        self.obex.add("inbox", "99777888", "\U0001f499\U0001f602", "20261224T100000", read=False,
                      report=True)
        self.until(lambda: self.arrived)
        self.assertEqual(self.arrived, ["\U0001f499\U0001f602"])
        self.messages.refresh()
        self.until(lambda: not self.messages._refreshing)
        self.spin(0.2)
        self.assertEqual(texts("99777888")[-1], "\U0001f499\U0001f602")

    def test_sending_emojis(self):
        self.open()
        self.messages.send("99123456", "On my way \U0001f697\nSoon", self.errors.append)
        self.until(lambda: self.obex.pushed and "passed" in [
            m.state for m in self.messages.found.values()])
        self.obex.deliver("20261224T110000")
        self.until(lambda: not any(m.state for m in self.messages.found.values()))
        self.until(lambda: [m.text for m in self.messages.found.values()
                            if "way" in m.text] == ["On my way \U0001f697\nSoon"])

    def test_a_phone_that_does_not_answer_for_a_while(self):
        self.open()
        self.obex.deaf = True
        for failures in (1, 2, 3):
            self.messages.refresh()
            self.until(lambda: not self.messages._refreshing)
            self.assertEqual((self.messages.state, self.messages._failures), ("ready", failures))
        self.obex.deaf = False
        self.obex.add("inbox", "99123456", "News", "20261224T100000", read=False)
        self.messages._last = time.monotonic() - 400
        self.messages._poll()  # not yet
        self.assertFalse(self.messages._refreshing)
        self.messages._last = time.monotonic() - 500
        self.messages._poll()
        self.until(lambda: self.arrived)
        self.assertEqual((self.arrived, self.messages._failures), (["News"], 0))

    def test_a_message_without_a_time_hides_no_others(self):
        self.open()
        before = set(self.messages.found)
        with mock.patch("deskring.phone.messages.LATER", 2):
            self.obex.add("inbox", "99123456", "Odd", "", read=False)
            self.obex.messages[list(self.obex.messages)[-1]][4] = "9"  # listed first
            self.messages.refresh()
            self.until(lambda: self.arrived)
        self.assertEqual(before - set(self.messages.found), set())

    def test_no_permission(self):
        self.obex.refuse = True
        self.messages.open("AA")
        self.until(lambda: self.messages.state == "failed")
        self.messages.open("AA")  # does not bother the owner again by itself
        self.assertEqual(self.messages.state, "failed")
        self.obex.refuse = False
        self.messages.open("AA", again=True)
        self.until(lambda: self.messages.state == "ready")


if __name__ == "__main__":
    unittest.main()
