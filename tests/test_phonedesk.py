import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import date

from gi.repository import Gio, GLib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from fake_phone import FakePhone  # noqa: E402
from phonedesk.contacts import (Contact, ContactBook, clean_number,  # noqa: E402
                                HistoryEntry, contacts_from, history_from)
from phonedesk import pipewire  # noqa: E402
from phonedesk.passcode import Passcode  # noqa: E402
from phonedesk.pipewire import Device, read  # noqa: E402
from phonedesk.sound import is_silent  # noqa: E402
from phonedesk.telephony import Telephony  # noqa: E402
from phonedesk.tracker import Call, CallTracker  # noqa: E402


def call(state, path="/ag1/call1"):
    return Call(path, "/ag1", "+35799123456", "", state)


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.t = CallTracker(lambda: self.now)

    def events(self, *calls):
        return [e for e, _ in self.t.update(calls)]

    def test_missed(self):
        self.assertEqual(self.events(call("incoming")), ["incoming"])
        self.assertEqual(self.events(call("incoming")), [])
        self.assertEqual(self.events(), ["missed"])

    def test_answered_is_not_missed_and_is_timed(self):
        self.events(call("incoming"))
        self.events(call("active"))
        self.now = 65
        self.assertEqual(self.t.duration("/ag1/call1"), 65)
        self.assertEqual(self.events(), ["ended"])

    def test_rejected_is_not_missed(self):
        self.events(call("incoming"))
        self.t.decline("/ag1/call1")
        self.assertEqual(self.events(), ["ended"])

    def test_failed_reject_is_missed(self):
        self.events(call("incoming"))
        self.t.decline("/ag1/call1")
        self.t.undo_decline("/ag1/call1")
        self.assertEqual(self.events(), ["missed"])

    def test_path_reused_by_a_new_call(self):
        self.events(call("active"))
        self.assertEqual(self.events(call("incoming")), ["ended", "incoming"])

    def test_outgoing_unanswered_is_not_missed(self):
        self.assertEqual(self.events(call("dialing")), [])
        self.assertEqual(self.events(), ["ended"])

    def test_disconnected_state_ends_the_call(self):
        self.events(call("incoming"))
        self.assertEqual(self.events(call("disconnected")), ["missed"])


class ContactsTest(unittest.TestCase):
    CARDS = ("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Smith\\, Anna\r\nTEL;TYPE=CELL:+357 99 123456\r\n"
             "TEL;TYPE=WORK:22 000\r\n 111\r\nEND:VCARD\r\n"
             "BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:"
             "=CE=91;=CE=92\r\nTEL;CELL:112\r\nEND:VCARD\r\n")

    def test_vcards(self):
        self.assertEqual(contacts_from(self.CARDS), [
            Contact("Smith, Anna", "+357 99 123456", "Mobile"),
            Contact("Smith, Anna", "22 000111", "Work"),
            Contact("Β Α", "112", "Mobile")])

    def test_history(self):
        text = "".join(
            f"BEGIN:VCARD\nVERSION:3.0\nFN:\nTEL:99{i}\n"
            f"X-IRMC-CALL-DATETIME;TYPE={kind}:2026122{i}T101500\nEND:VCARD\n"
            for i, kind in enumerate(("MISSED", "DIALED")))
        self.assertEqual([(h.direction, h.when) for h in history_from(text)], [
            ("dialed", "2026-12-21T10:15:00"), ("missed", "2026-12-20T10:15:00")])

    def test_name_lookup(self):
        book = ContactBook()
        self.assertEqual(book.name_for("99123456"), "")
        book.set(contacts_from(self.CARDS), [])
        self.assertEqual(book.name_for("99123456"), "Smith, Anna")
        self.assertEqual(book.name_for("0035799123456"), "Smith, Anna")
        self.assertEqual(book.name_for("112"), "Β Α")
        self.assertEqual(book.name_for("5112"), "")
        self.assertEqual(book.name_for(""), "")

    def test_clean_number(self):
        self.assertEqual(clean_number("+357 (99) 12-34 56"), "+35799123456")
        self.assertEqual(clean_number("99+1"), "991")
        self.assertEqual(clean_number("hello"), "")


class MicrophoneRuleTest(unittest.TestCase):
    def test_written_once_for_the_built_in_microphone(self):
        def node(i, name):
            return {"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {
                "node.name": name, "media.class": "Audio/Source"}}}
        with tempfile.TemporaryDirectory() as folder, mock.patch(
                "phonedesk.pipewire.dump", return_value=[]) as dump:
            self.assertEqual(pipewire.set_up_microphone(folder), "")
            self.assertEqual(os.listdir(folder), [])  # try again next time
            dump.return_value = [node(1, "bluez_input.x"), node(2, "alsa_input.pci")]
            self.assertEqual(pipewire.set_up_microphone(folder), "alsa_input.pci")
            path = os.path.join(folder, "wireplumber/wireplumber.conf.d/51-phonedesk.conf")
            with open(path) as f:
                self.assertIn('target.object = "alsa_input.pci"', f.read())
            self.assertEqual(pipewire.set_up_microphone(folder), "")


class PasscodeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "sub", "passcode.json")
        self.now = 1000
        self.code = self.load()

    def load(self):
        return Passcode(self.path, lambda: self.now)

    def test_set_check_remove(self):
        self.assertFalse(self.code.is_set)
        with self.assertRaises(ValueError):
            self.code.set("123")
        self.code.set("2468")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        with open(self.path) as f:
            self.assertNotIn("2468", f.read())
        code = self.load()
        self.assertTrue(code.is_set)
        self.assertFalse(code.check("0000"))
        self.assertTrue(code.check("2468"))
        code.remove()
        self.assertFalse(self.load().is_set)

    def test_waits_after_failures_even_across_restarts(self):
        self.code.set("2468")
        for _ in range(5):
            self.assertEqual(self.code.wait(), 0)
            self.code.check("0000")
        code = self.load()
        self.assertEqual(code.wait(), 30)
        self.assertFalse(code.check("2468"))
        self.now += 30
        self.assertFalse(code.check("0000"))
        self.assertEqual(code.wait(), 60)
        self.now += 60
        self.assertTrue(code.check("2468"))
        self.assertFalse(code.check("0000"))
        self.assertEqual(code.wait(), 0)

    def test_damaged_file_stays_locked(self):
        self.code.set("2468")
        with open(self.path, "w") as f:
            f.write("{}")
        code = self.load()
        self.assertTrue(code.is_set)
        self.assertFalse(code.check(""))


class SoundTest(unittest.TestCase):
    def test_devices(self):
        def node(i, **props):
            return {"id": i, "type": "PipeWire:Interface:Node",
                    "info": {"props": {k.replace("__", "."): v for k, v in props.items()}}}

        def link(i, source, sink):
            return {"id": i, "type": "PipeWire:Interface:Link",
                    "info": {"output-node-id": source, "input-node-id": sink}}
        phone = {"api__bluez5__profile": "headset-audio-gateway"}
        audio = read([
            node(1, media__class="Audio/Source", node__name="bluez_input.buds",
                 node__description="Buds"),
            node(2, media__class="Audio/Source", node__name="alsa_input.a",
                 node__description="Built-in"),
            node(3, media__class="Stream/Input/Audio", **phone),
            node(4, media__class="Stream/Input/Audio"),
            node(5, media__class="Stream/Output/Audio", **phone),
            node(6, media__class="Audio/Sink", node__name="alsa_output.a",
                 node__description="Same"),
            node(7, media__class="Audio/Sink", node__name="alsa_output.b",
                 node__description="Same"),
            link(8, 1, 4), link(9, 2, 3), link(10, 2, 3), link(11, 5, 7)])
        self.assertEqual(audio.microphones, [Device("alsa_input.a", "Built-in"),
                                             Device("bluez_input.buds", "Buds", True)])
        self.assertEqual([d.label for d in audio.speakers],
                         ["Same (alsa_output.a)", "Same (alsa_output.b)"])
        self.assertEqual((audio.voice_in, audio.voice_out), ([3], [5]))
        self.assertEqual((audio.microphones_in_use, audio.speakers_in_use), ([2], [7]))

    def test_is_silent(self):
        for text, silent in (("Volume: 0.50", False), ("Volume: 0.50 [MUTED]", True),
                             ("Volume: 0.00", True), ("", False)):
            self.assertEqual(is_silent(text), silent, text)


class TelephonyTest(unittest.TestCase):
    """The D-Bus client against a fake phone, on a private bus."""
    def setUp(self):
        self.dbus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        self.dbus.up()
        flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                 | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
        address = self.dbus.get_bus_address()
        self.buses = [Gio.DBusConnection.new_for_address_sync(address, flags)
                      for _ in range(2)]
        self.phone = FakePhone(self.buses[0])
        self.t = Telephony(self.buses[1])
        self.errors = []
        self.t.connect("failed", lambda _t, text: self.errors.append(text))
        self.until(lambda: self.t.gateways)

    def tearDown(self):
        for bus in self.buses:
            bus.set_exit_on_close(False)
            bus.close_sync()
        self.dbus.down()

    def until(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    def states(self, *expected):
        self.until(lambda: [c.state for c in self.t.calls] == list(expected))

    def test_answer_and_hang_up(self):
        self.phone.add("+35799123456", "incoming")
        self.states("incoming")
        self.assertEqual(self.t.calls[0].number, "+35799123456")
        self.t.answer(self.t.calls[0])
        self.states("active")
        self.t.send_tone(self.t.calls[0], "5")
        self.until(lambda: ("SendTones", "5") in self.phone.log)
        self.t.hang_up(self.t.calls[0])
        self.states()

    def test_dial_and_error(self):
        self.t.dial("99123456")
        self.states("dialing")
        self.t.dial("000")
        self.until(lambda: self.errors)
        self.assertEqual(self.errors, ["Call refused"])

    def test_waiting_call_holds_the_first(self):
        self.phone.add("1111", "active")
        self.phone.add("2222", "waiting")
        self.states("active", "waiting")
        self.t.answer(self.t.calls[1])
        self.states("held", "active")
        self.t.swap(self.t.calls[1])
        self.states("active", "held")

    def test_phone_leaves_and_returns(self):
        self.phone.add("1111", "incoming")
        self.states("incoming")
        self.phone.set_connected(False)
        self.until(lambda: not self.t.gateways and not self.t.calls)
        self.t.dial("1")
        self.assertEqual(self.errors, ["Your phone is not connected"])
        self.phone.set_connected(True)
        self.until(lambda: self.t.gateways)


if __name__ == "__main__":
    unittest.main()
