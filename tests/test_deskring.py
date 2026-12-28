import base64
import json
import math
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

from fake_bluez import ADDRESSES, BUDS, OTHER, PHONE, FakeBluez  # noqa: E402
from fake_phone import FakePhone  # noqa: E402
from deskring.phone.bluetooth import AGENT_PATH, Bluetooth  # noqa: E402
from deskring.phone.contacts import (Contact, ContactBook, clean_number,  # noqa: E402
                                     HistoryEntry, contacts_from, history_from, number_key,
                                     same_number)
from deskring.audio import pipewire  # noqa: E402
from deskring.passcode import Passcode  # noqa: E402
from deskring.phone.phones import CALLS_PROFILE, MEDIA_PROFILE, Phones  # noqa: E402
from deskring.audio.pipewire import Device, read  # noqa: E402
from deskring.audio.sound import RATE, TONES, is_silent, tone  # noqa: E402
from deskring.phone.telephony import Telephony  # noqa: E402
from deskring.phone.tracker import Call, CallTracker  # noqa: E402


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

    def test_photos(self):
        jpeg = b"\xff\xd8\xff" + bytes(range(256)) * 4
        coded = base64.b64encode(jpeg).decode()
        folded = "\r\n ".join(coded[i:i + 74] for i in range(0, len(coded), 74))

        def card(name, tel, photo=""):
            return f"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:{name}\r\nTEL:{tel}\r\n{photo}END:VCARD\r\n"
        found = contacts_from(
            card("Anna", "99123456", f"PHOTO;ENCODING=B;TYPE=JPEG:{folded}\r\n\r\n")
            + card("Anna", "99123456") + card("Anna", "22000111")
            + card("Bob", "22000111") + card("Eva", "99111111", "PHOTO;VALUE=URI:http://a/b\r\n")
            + card("Zoe", "99222222", "PHOTO;ENCODING=B:R0lGODlh\r\n")
            + card("Zed", "99333333", "PHOTO;ENCODING=B:abc\r\n"))
        self.assertEqual([c.name for c in found], ["Anna", "Anna", "Bob", "Eva", "Zed", "Zoe"])
        self.assertNotIn("xff", repr(found))
        book = ContactBook()
        book.set(found, [])
        self.assertEqual(book.photo_for("Anna", "+35799123456"), jpeg)
        self.assertEqual(book.photo_for("Anna", "22000111"), jpeg)
        for name, number in (("Bob", "22000111"), ("Anna", "99111111"), ("Anna", "Anna"),
                             ("Anna", ""), ("Eva", "99111111"), ("Zoe", "99222222")):
            self.assertEqual(book.photo_for(name, number), b"")
        book.set([], [])
        self.assertEqual(book.photo_for("Anna", "99123456"), b"")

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
        for extension in (";ext=42", " ext. 42", " x42", "x 42"):
            self.assertEqual(clean_number("+1-201-555-0123" + extension), "+12015550123")

    def test_one_number_written_differently(self):
        for forms in (("+357 99 123456", "0035799123456", "35799123456", "99123456"),
                      ("+1 212 555 0123", "1 (212) 555-0123", "2125550123", "12125550123"),
                      ("+44 7700 900123", "+44 (0)7700 900123", "07700 900123", "447700900123"),
                      ("+49 1512 3456789", "01512 3456789"), ("+39 06 12345678", "0612345678"),
                      ("+7 912 345-67-89", "8 912 345-67-89"), ("+33 6 12 34 56 78", "0612345678",
                                                               "33612345678"),
                      ("+55 35 91234-5678", "35912345678", "035 91234-5678"),
                      ("+86 139 1234 5678", "13912345678"), ("112", "112"),
                      ("22000111", "22000111,5")):
            self.assertEqual(len({number_key(n) for n in forms}), 1, forms)
            self.assertTrue(all(same_number(forms[0], n) for n in forms), forms)

    def test_different_numbers_with_the_same_end(self):
        self.assertEqual(len({number_key(n) for n in (
            "+1 212 555 0123", "+1 312 555 0123", "4125550123", "555 0123")}), 4)
        self.assertNotEqual(number_key("5112"), number_key("112"))
        self.assertFalse(same_number("+357 99123456", "+965 99123456"))
        book = ContactBook()
        book.set([Contact("Anna", "+1 212 555 0123"), Contact("Eva", "+357 99123456")], [])
        self.assertEqual([book.name_for(n) for n in (
            "+13125550123", "2125550123", "+96599123456", "99123456")], ["", "Anna", "", "Eva"])


class ToneTest(unittest.TestCase):
    def test_every_key_has_its_two_notes(self):
        self.assertEqual("".join(TONES), "123456789*0#")
        self.assertEqual((TONES["5"], TONES["#"]), ((770, 1336), (941, 1477)))

        def strength(samples, note):
            turn = [2 * math.pi * note * i / RATE for i in range(len(samples))]
            return math.hypot(sum(s * math.cos(t) for s, t in zip(samples, turn)),
                              sum(s * math.sin(t) for s, t in zip(samples, turn)))
        notes = sorted({n for pair in TONES.values() for n in pair})
        for key in "15#":
            samples = tone(key)
            loudest = sorted(notes, key=lambda n: strength(samples, n))[-2:]
            self.assertEqual(sorted(loudest), sorted(TONES[key]))
            self.assertLess(max(samples), 32767 * 0.25)
            self.assertLess(abs(samples[0]) + abs(samples[-1]), 200)  # no click


class MicrophoneRuleTest(unittest.TestCase):
    def test_kept_right_and_built_in_if_possible(self):
        def nodes(*names):
            return [{"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {
                "node.name": name, "media.class": "Audio/Source",
                "priority.session": 1000 + i}}} for i, name in enumerate(names)]
        buds, jack, mic, usb, usb2 = ("bluez_input.x", "alsa_input.pci-jack", "alsa_input.pci-mic",
                                      "alsa_input.usb-a", "alsa_input.usb-b")
        with tempfile.TemporaryDirectory() as folder, mock.patch(
                "deskring.audio.pipewire.dump") as dump, mock.patch(
                "deskring.audio.pipewire.version", return_value=(1, 6)) as version:
            path = os.path.join(folder, "wireplumber/wireplumber.conf.d/51-deskring.conf")

            def written(*names):
                dump.return_value = nodes(*names)
                return pipewire.set_up_microphone(folder)
            self.assertEqual((written(), written(buds)), ("", ""))
            self.assertEqual(os.listdir(folder), [])  # try again next time
            for there, new in (((buds, usb), usb), ((usb, usb2), ""), ((usb2,), usb2),
                               ((jack, mic, usb2), mic), ((jack, mic), ""), ((jack,), jack),
                               ((jack, mic), ""), ((), "")):
                self.assertEqual(written(*there), new, there)
            with open(path) as f:
                text = f.read()
            self.assertIn(f'target.object = "{jack}"', text)
            waits = ", node.dont-fallback = true, node.linger = true"
            self.assertIn(waits, text)
            with open(path, "w") as f:  # as version 0.1.8 wrote it
                f.write(text.replace(waits, ""))
            self.assertEqual((written(jack, mic), written(jack, mic)), (jack, ""))
            version.return_value = 1, 0
            self.assertEqual(written(buds, mic), mic)
            with open(os.path.join(folder, "wireplumber/bluetooth.lua.d/51-deskring.lua")) as f:
                self.assertIn(f'["target.object"] = "{mic}"', f.read())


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

    def test_a_restart_begins_the_wait_again(self):
        self.code.set("2468")
        for _ in range(5):
            self.code.check("0000")
        self.now = 10  # seconds since the computer started
        code = Passcode(self.path, lambda: self.now, "another start")
        self.assertEqual(code.wait(), 20)
        self.now = 30
        self.assertTrue(code.check("2468"))

    def test_a_file_from_an_earlier_version(self):
        self.code.set("2468")
        with open(self.path) as f:
            data = json.load(f)
        del data["wait"], data["boot"]
        with open(self.path, "w") as f:
            json.dump(data | {"until": 1.8e9, "failures": 5}, f)
        self.assertTrue(self.load().check("2468"))

    def test_full_disk(self):
        self.code.set("2468")
        self.code.check("0000")
        with mock.patch("deskring.passcode.json.dump", side_effect=OSError):
            self.assertTrue(self.code.check("2468"))
            with self.assertRaises(OSError):
                self.code.set("1357")
        self.assertTrue(self.code.check("2468"))
        self.assertTrue(self.load().check("2468"))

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

    def bluetooth(self, **options):
        bluez, found = FakeBluez(self.buses[0], paired=False, **options), Bluetooth(self.buses[1])
        found.events = []
        for name in ("paired", "failed"):
            found.connect(name, lambda _b, value, n=name: found.events.append((n, value)))
        found.start()
        self.until(lambda: found.known)
        return bluez, found

    def test_finding_and_pairing_a_phone(self):
        bluez, found = self.bluetooth()
        self.until(lambda: bluez.searching)
        self.assertEqual(found.phones, [])  # the earbuds are not offered
        bluez.appear()
        self.until(lambda: found.phones)
        for yes in (False, True):
            found.pair(found.phones[0])
            self.until(lambda: found.code)
            self.assertEqual((found.code, bluez.searching), ("012345", False))
            found.answer(yes)
            self.until(lambda: found.events)
            kind, value = found.events.pop()
            self.assertEqual(kind, "paired" if yes else "failed")
        self.assertEqual((value.name, bluez.answers), ("Test phone", [False, True]))
        self.until(lambda: bluez.trusted and found.phones[0].paired)
        found.stop()
        self.until(lambda: not bluez.agent and not bluez.searching)

    def test_leaving_cancels_pairing(self):
        bluez, found = self.bluetooth()
        bluez.appear()
        self.until(lambda: found.phones)
        found.pair(found.phones[0])
        self.until(lambda: found.code)
        found.stop()
        self.until(lambda: not bluez.agent and not bluez.pairing)
        self.assertEqual((found.events, found.pairing, found.code), ([], None, None))
        self.assertFalse(bluez.devices[PHONE][3])

    def test_bluetooth_off(self):
        bluez, found = self.bluetooth(powered=False)
        self.assertTrue(found.adapter and not found.powered and not bluez.searching)
        found.turn_on()
        self.until(lambda: found.powered and bluez.searching)
        found.stop()

    def test_only_the_phone_being_paired_may_ask(self):
        _bluez, found = self.bluetooth()
        with self.assertRaises(GLib.Error):
            answer = []
            self.buses[0].call(
                self.buses[1].get_unique_name(), AGENT_PATH, "org.bluez.Agent1",
                "RequestAuthorization", GLib.Variant("(o)", ("/other",)), None,
                Gio.DBusCallFlags.NONE, 3000, None, lambda b, r: answer.append((b, r)))
            self.until(lambda: answer)
            answer[0][0].call_finish(answer[0][1])
        self.assertIsNone(found.code)
        found.stop()

    def test_the_phones_media_stays_on_the_phone(self):
        bluez = FakeBluez(self.buses[0])
        bluez.media = {PHONE + "/fd0": PHONE, BUDS + "/fd1": BUDS}  # connected already
        phones = Phones(self.buses[1])
        self.until(lambda: bluez.closed)
        bluez.open_media(PHONE)  # at once again, under the same name
        self.until(lambda: len(bluez.closed) == 2)
        self.assertEqual(bluez.closed, [(PHONE, MEDIA_PROFILE)] * 2)
        self.assertEqual(bluez.media, {BUDS + "/fd1": BUDS})
        phones.set_media(True, [phones.paired[0].address])
        self.until(lambda: PHONE + "/fd0" in bluez.media)
        waited = time.monotonic() + 0.7
        self.until(lambda: time.monotonic() > waited)
        self.assertEqual(len(bluez.closed), 2)
        phones.set_media(False)
        self.until(lambda: len(bluez.closed) == 3)

    def test_a_phone_that_removed_the_pairing(self):
        bluez, found = self.bluetooth()
        phones, errors = Phones(self.buses[1]), []
        bluez.appear()
        bluez.devices[PHONE][3] = True
        bluez.changed()
        self.until(lambda: phones.paired and found.phones and found.phones[0].paired)
        phone = phones.paired[0]

        def connect(error):
            bluez.error, bluez.message = "org.bluez.Error.Failed", error
            phones.connect_phone(phone, errors.append)
            self.until(lambda: errors)
            bluez.error = ""
            return errors.pop()
        self.assertIn("out of range", connect("br-connection-page-timeout"))
        self.assertEqual(phones.forgotten, set())
        connect("br-connection-key-missing")
        self.assertEqual(phones.forgotten, {phone.address})
        connect("br-connection-page-timeout")  # says nothing about the pairing
        self.assertEqual(phones.forgotten, {phone.address})

        found.pair_again(found.phones[0])
        self.until(lambda: not found.phones and not phones.paired)
        self.assertEqual((phones.forgotten, found.pairing, found.again.address),
                         (set(), None, phone.address))
        bluez.devices[PHONE] = ["Test phone", "phone", [CALLS_PROFILE], False]
        bluez.changed()  # its Bluetooth settings were opened
        self.until(lambda: found.code)
        found.answer(True)
        self.until(lambda: found.events and phones.paired)
        self.assertEqual((found.events[0][0], found.again), ("paired", None))
        found.stop()

    def test_battery(self):
        bluez, phones = FakeBluez(self.buses[0]), Phones(self.buses[1])
        self.until(lambda: phones.paired)
        address = phones.paired[0].address
        self.assertIsNone(phones.battery(address))
        bluez.battery(90, new=True, device=BUDS)
        bluez.battery(40, new=True)
        self.until(lambda: phones.battery(address) == 40)
        bluez.battery(20)
        self.until(lambda: phones.battery(address) == 20)
        bluez.battery(None)  # its media channel was closed
        bluez.battery(60, new=True)
        self.until(lambda: phones.battery(address) != 20)
        self.assertEqual(phones.battery(address), 60)
        self.assertIsNone(phones.battery(""))

    def test_bluetooth_stuck_on_an_earlier_attempt(self):
        joined, errors = [], []
        bluez = FakeBluez(self.buses[0], on_connect=lambda: joined.append(True))
        phones = Phones(self.buses[1])
        self.until(lambda: phones.paired)

        def connect(seconds, on_ask=lambda: None):
            bluez.asked.clear(), joined.clear(), errors.clear()
            with mock.patch("deskring.phone.phones.BUSY_SECONDS", seconds), mock.patch(
                    "deskring.phone.phones.BUSY_PAUSE", 0.02), mock.patch("sys.stderr"):
                phones.connect_phone(phones.paired[0], errors.append)

                def over():
                    on_ask()
                    return not phones.attempts
                self.until(over)
            return bluez.asked.count("Disconnect"), len(joined), len(errors)

        reached = []
        phones.connect("reached", lambda _p, name: reached.append(name))
        bluez.busy = True
        self.assertEqual(connect(0.2), (1, 1, 0))
        self.assertEqual(reached, [phones.paired[0].name])
        self.assertGreater(len(bluez.asked), 4)  # it was given time to end by itself

        def end():
            bluez.busy = len(bluez.asked) < 3
        bluez.busy = True
        self.assertEqual(connect(4, end), (0, 1, 0))  # a real attempt that ended

        bluez.busy = bluez.connected = True  # the phone is here: nothing is cut off
        reached.clear()
        self.assertEqual(connect(0.1), (0, 0, 1))
        self.assertEqual(reached, [])
        self.assertIn("Try again", errors[0])

    def test_a_known_phone_begins_a_new_pairing(self):
        bluez, answers, events = FakeBluez(self.buses[0]), [], []
        phones, bluetooth = Phones(self.buses[1]), Bluetooth(self.buses[1])
        for name in ("asked", "paired", "lost"):
            bluetooth.connect(name, lambda _b, phone, n=name: events.append((n, phone.path)))
        bluetooth.listen(lambda: phones.paired)
        self.until(lambda: phones.paired and bluez.default_agent)

        def ask(path):
            bluez.ask_again(path, answers.append)
            self.until(lambda: events or answers)
        ask(BUDS)  # not a phone
        self.assertEqual((answers.pop(), events), (False, []))
        for yes in (True, False):
            ask(PHONE)
            self.assertEqual((events, bluetooth.code), ([("asked", PHONE)], "012345"))
            bluetooth.start()  # the window with the code opens, and closes
            bluetooth.answer(yes) if yes else bluetooth.stop()
            self.until(lambda: answers)
            self.assertEqual((answers.pop(), events.pop()[0]),
                             (yes, "paired" if yes else "lost"))
            self.assertIsNone(bluetooth.pairing)
            bluetooth.stop()
            events.clear()
        self.assertTrue(bluez.agent)  # still listening

    def test_bluetooth_name(self):
        bluez, bluetooth = FakeBluez(self.buses[0]), Bluetooth(self.buses[1])
        answers = []

        def rename(*args, **options):
            bluetooth.rename(*args, lambda *answer: answers.append(answer), **options)
            self.until(lambda: answers)
            return answers.pop(), bluez.alias
        self.assertEqual(rename("Deskring"), (("", "laptop", True), "Deskring"))
        self.assertEqual(rename("Desk"), (("", "Deskring", False), "Desk"))
        self.assertEqual(rename("", only_if="Deskring")[1], "Desk")  # changed elsewhere
        self.assertEqual(rename("", only_if="Desk")[1], "laptop")
        bluez.error = "org.bluez.Error.Failed"
        self.assertEqual(rename("Deskring"), (("Not today", "laptop", True), "laptop"))

    def test_two_phones_paired(self):
        bluez, answers, reached = FakeBluez(self.buses[0]), [], []
        bluez.add_other()
        phones = Phones(self.buses[1])
        phones.connect("reached", lambda _p, name: reached.append(name))
        self.until(lambda: len(phones.paired) == 2)
        self.assertEqual(phones.wanted, phones.paired)  # as long as none was chosen
        phones.choose(ADDRESSES[OTHER])
        self.assertEqual([p.path for p in phones.paired], [OTHER, PHONE])
        self.assertEqual([p.path for p in phones.wanted], [OTHER])
        for phone in phones.paired:
            phones.connect_phone(phone)
        self.until(lambda: not phones.attempts)
        self.assertEqual(reached, ["Other phone"])
        phones.leave(ADDRESSES[PHONE])
        phones.leave(ADDRESSES[PHONE])  # once is enough
        phones.leave("00:00:00:00:00:09")
        self.until(lambda: not phones._leaving)
        self.assertEqual(bluez.closed, [(PHONE, CALLS_PROFILE)])
        phones.forget([phones.paired[0]], answers.append)
        self.until(lambda: answers and len(phones.paired) == 1)
        self.assertEqual((answers, set(bluez.devices)), ([""], {PHONE, BUDS}))
        self.assertEqual([p.path for p in phones.wanted], [PHONE])  # the chosen one is gone

    def test_only_the_chosen_phone_calls(self):
        one, other = "00:00:00:00:00:01", "00:00:00:00:00:03"
        found = ({"/ag1": one, "/ag2": other},
                 [Call("/ag1/call1", "/ag1", "1", "", "active"),
                  Call("/ag2/call1", "/ag2", "2", "", "incoming")])
        self.t._read = lambda done: done(*found)
        self.t.refresh()
        self.assertEqual((len(self.t.calls), self.t.others), (2, {}))
        self.t.use(other)
        self.assertEqual([c.number for c in self.t.calls], ["2"])
        self.assertEqual((self.t.gateways, self.t.others), ({"/ag2": other}, {"/ag1": one}))
        self.t.refresh()
        self.assertEqual(self.t.gateways, {"/ag2": other})
        self.t.use("")
        self.assertEqual((self.t.gateways, self.t.others), (found[0], {}))

    def test_forgetting_the_phone(self):
        bluez, answers = FakeBluez(self.buses[0]), []
        phones = Phones(self.buses[1])
        self.until(lambda: phones.paired)
        bluez.error = "org.bluez.Error.Failed"
        phones.forget_all(answers.append)
        self.until(lambda: answers)
        self.assertEqual(answers.pop(), "Not today")
        bluez.error = "org.bluez.Error.DoesNotExist"  # removed in Settings meanwhile
        phones.forget_all(answers.append)
        self.until(lambda: answers)
        self.assertEqual(answers.pop(), "")
        self.assertIn(PHONE, bluez.devices)
        bluez.error = ""
        phones.forget_all(answers.append)
        self.until(lambda: answers and not phones.paired)
        self.assertEqual((answers, list(bluez.devices)), ([""], [BUDS]))
        phones.forget_all(answers.append)  # nothing left to forget
        self.assertEqual(answers, ["", ""])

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

    def test_a_service_that_does_not_answer(self):
        self.phone.add("1111", "incoming")
        self.states("incoming")
        with mock.patch("deskring.phone.telephony.TIMEOUT", 100), mock.patch(
                "deskring.phone.telephony.AGAIN", 50):
            self.phone.silent = 2
            seen = []
            self.t.connect("changed", lambda t: seen.append(len(t.calls)))
            self.t.refresh()
            self.until(lambda: seen)
            self.assertEqual((seen[0], self.phone.silent), (1, 0))
            self.phone.silent = 99
            self.t.refresh()
            self.until(lambda: not self.t.calls)  # but not for ever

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
