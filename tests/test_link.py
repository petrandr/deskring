import os
import socket
import sys
import tempfile
import time
import unittest

from gi.repository import GLib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from fake_kdeconnect import FakeKdeConnect  # noqa: E402
from deskring.phone.link import PhoneLink, notification_from, parse, verification_key  # noqa: E402


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LinkTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.udp = free_udp_port()
        self.phones, self.links = [], []
        self.link = self.new_link()

    def new_link(self):
        link = PhoneLink(os.path.join(self.folder, "pc"), "Deskring (test)", self.udp,
                         ["127.0.0.2"])
        link.events = []
        for name in ("notification", "removed", "pairing-failed"):
            link.connect(name, lambda _l, value, n=name: link.events.append((n, value)))
        self.links.append(link)
        return link

    def tearDown(self):
        for phone in self.phones:
            phone.close()
        for link in self.links:
            link.look(False)
            link._stop()
        self.spin(0.05)

    def phone(self, name="phone", **options):
        phone = FakeKdeConnect(os.path.join(self.folder, name), self.link.tcp_port,
                               self.link.certificate, **options)
        self.phones.append(phone)
        return phone

    def spin(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    def until(self, condition):
        deadline = time.monotonic() + 8
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            self.spin(0.01)

    def next(self, phone, kind):
        self.until(lambda: not phone.packets.empty())
        received = phone.packets.get()
        self.assertEqual(received["type"], kind)
        return received["body"]

    def pair(self):
        self.link.look(True)
        phone = self.phone()
        self.until(lambda: self.link.found)
        self.next(phone, "kdeconnect.identity")
        self.link.request_pairing(self.link.found[0])
        self.assertTrue(self.next(phone, "kdeconnect.pair")["pair"])
        phone.send("kdeconnect.pair", pair=True)
        self.until(lambda: self.link.connected)
        self.assertEqual(self.next(phone, "kdeconnect.notification.request"), {"request": True})
        return phone

    def test_each_phone_keeps_its_pairing(self):
        one, other = "00:00:00:00:00:01", "00:00:00:00:00:03"
        self.pair()
        first = self.link.paired
        self.link.switch(one, other)
        self.assertEqual((self.link.paired, self.link.connected, self.link._service),
                         (None, None, None))
        self.link.switch(other, one)
        self.assertEqual((self.link.paired, bool(self.link._service)), (first, True))
        self.phone()  # it is let in again, without a new pairing
        self.until(lambda: self.link.connected)
        self.link.switch("", other)  # a first choice: the pairing there is stays
        self.assertEqual(self.link.paired, first)
        self.link.switch(one, other)
        self.link.forget(one)
        self.link.switch(other, one)
        self.assertIsNone(self.link.paired)
        self.assertEqual([f for f in os.listdir(self.link.folder) if f.startswith("phone")], [])

    def test_closed_until_asked(self):
        self.assertIsNone(self.link._service)
        self.link.look(True)
        port = self.link.tcp_port
        self.link.look(False)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), 1)

    def test_pair_from_computer_then_notifications(self):
        phone = self.pair()
        self.assertEqual(os.stat(os.path.join(self.folder, "pc", "identity.json")).st_mode
                         & 0o777, 0o600)
        phone.send("kdeconnect.notification", id="0|com.chat|1|null|10", appName="Chat",
                   title="Anna", text="Γεια 👋", time="1798000000000", silent=False,
                   isClearable=True, requestReplyId="r1", actions=["Mark as read"])
        self.until(lambda: self.link.events)
        n = self.link.events.pop()[1]
        self.assertEqual((n.app, n.title, n.text, n.package, n.reply_id, n.actions, n.silent),
                         ("Chat", "Anna", "Γεια 👋", "com.chat", "r1", ("Mark as read",), False))
        self.link.reply(n, "ok\nthanks")
        self.assertEqual(self.next(phone, "kdeconnect.notification.reply"),
                         {"requestReplyId": "r1", "message": "ok\nthanks"})
        self.link.act(n, "Mark as read")
        self.assertEqual(self.next(phone, "kdeconnect.notification.action"),
                         {"key": n.id, "action": "Mark as read"})
        self.link.dismiss(n)
        self.assertEqual(self.next(phone, "kdeconnect.notification.request"), {"cancel": n.id})
        phone.send("kdeconnect.notification", id=n.id, isCancel=True)
        self.until(lambda: self.link.events)
        self.assertEqual(self.link.events, [("removed", n.id)])

    def test_battery(self):
        phone = self.pair()
        self.assertIsNone(self.link.connected.battery)
        for sent, shown in (((43, True), (43, True)), ((42, False), (42, False)),
                            ((-1, False), None), ((7, False), (7, False)), (("9", 1), None)):
            phone.send("kdeconnect.battery", currentCharge=sent[0], isCharging=sent[1],
                       thresholdEvent=0)
            self.until(lambda: self.link.connected.battery == shown)

    def test_pair_from_phone(self):
        self.link.look(True)
        phone = self.phone()
        self.until(lambda: self.link.found)
        self.next(phone, "kdeconnect.identity")
        now = int(time.time())
        phone.send("kdeconnect.pair", pair=True, timestamp=now)
        self.until(lambda: self.link.pairing)
        self.assertEqual(self.link.pairing[2],
                         verification_key(phone.certificate, self.link.certificate, now))
        self.assertIsNone(self.link.connected)
        self.link.accept_pairing()
        self.assertTrue(self.next(phone, "kdeconnect.pair")["pair"])
        self.assertTrue(self.link.connected)

    def test_unpaired_phone_cannot_send_notifications(self):
        self.link.look(True)
        phone = self.phone()
        self.until(lambda: self.link.found)
        phone.send("kdeconnect.notification", id="1", appName="x", title="spam")
        self.spin(0.3)
        self.assertEqual(self.link.events, [])

    def test_declined_and_wrong_clock(self):
        self.link.look(True)
        phone = self.phone()
        self.until(lambda: self.link.found)
        self.link.request_pairing(self.link.found[0])
        phone.send("kdeconnect.pair", pair=False)
        self.until(lambda: self.link.events)
        self.assertIn("Declined", self.link.events.pop()[1])
        phone.send("kdeconnect.pair", pair=True, timestamp=1000)
        self.until(lambda: self.link.events)
        self.assertIn("clock", self.link.events.pop()[1])
        self.assertIsNone(self.link.paired)

    def test_reconnects_after_restart_and_refuses_impostors(self):
        phone = self.pair()
        real = phone.id
        phone.close()
        self.until(lambda: not self.link.connected)
        self.link._stop()
        self.link = self.new_link()  # as after restarting the app
        self.until(lambda: self.link.tcp_port)
        stranger = self.phone("stranger")
        self.until(stranger.closed.is_set)
        impostor = self.phone("impostor", device=real)  # right id, wrong certificate
        self.until(impostor.closed.is_set)
        self.assertIsNone(self.link.connected)
        self.assertTrue(impostor.packets.empty())  # not even our identity was sent
        self.phone()
        self.until(lambda: self.link.connected)

    def answering_phone(self):
        """Like the real app: connects anew each time it hears this computer."""
        heard = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(heard.close)
        heard.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        heard.bind(("127.0.0.2", self.udp))
        heard.setblocking(False)

        def listen():
            try:
                heard.recv(65536)
            except OSError:
                return True
            old = self.phones[-1:]
            self.phone()
            for phone in old:  # it moves to the new connection
                GLib.timeout_add(100, lambda p=phone: p.close())
            return True
        watch = GLib.timeout_add(20, listen)
        self.addCleanup(GLib.source_remove, watch)

    def test_searching_does_not_disturb_pairing(self):
        self.answering_phone()
        self.link.look(True)
        self.until(lambda: self.link.found)
        self.link.request_pairing(self.link.found[0])
        for _ in range(3):  # as every five seconds
            self.link._tick()
            self.spin(0.4)
        self.assertEqual(self.link.events, [])
        self.assertTrue(self.link.pairing)
        self.phones[-1].send("kdeconnect.pair", pair=True)
        self.until(lambda: self.link.connected)

    def test_pairing_follows_the_phone_to_a_new_connection(self):
        self.link.look(True)
        old = self.phone()
        self.until(lambda: self.link.found)
        self.link.request_pairing(self.link.found[0])
        key = self.link.pairing[2]
        new = self.phone()
        self.until(old.closed.is_set)
        self.assertEqual((self.link.events, self.link.pairing[2]), ([], key))
        new.send("kdeconnect.pair", pair=True)
        self.until(lambda: self.link.connected)

    def test_reset(self):
        phone, old = self.pair(), self.link.id
        self.link.reset()
        self.assertFalse(self.next(phone, "kdeconnect.pair")["pair"])
        self.assertEqual(os.listdir(os.path.join(self.folder, "pc")), [])
        self.assertIsNone(self.link._service)
        self.link.look(True)
        self.assertNotEqual(self.link.id, old)

    def test_unpaired_on_the_phone(self):
        phone = self.pair()
        phone.send("kdeconnect.pair", pair=False)
        self.until(lambda: not self.link.paired)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "pc", "phone.json")))
        self.assertIsNone(self.link._service)

    def test_old_protocol_and_garbage_are_dropped(self):
        self.link.look(True)
        self.until(self.phone(version=7).closed.is_set)
        for data in (b"garbage\n", b"x" * 70000):
            with socket.create_connection(("127.0.0.1", self.link.tcp_port), 5) as raw:
                raw.sendall(data)
                raw.settimeout(0)

                def hung_up():
                    try:
                        return raw.recv(1) == b""
                    except BlockingIOError:
                        return False
                    except ConnectionResetError:
                        return True
                self.until(hung_up)

    def test_idle_connections_do_not_keep_the_phone_out(self):
        self.pair().close()
        self.until(lambda: not self.link.connected)
        idle = []
        for _ in range(15):
            idle.append(socket.create_connection(("127.0.0.1", self.link.tcp_port), 5))
            self.addCleanup(idle[-1].close)
            self.spin(0.02)
        self.assertLessEqual(len(self.link.peers), 10)
        self.phone()
        self.until(lambda: self.link.connected)

    def test_answers_an_announcement(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.3", self.udp))
            s.settimeout(0)
            self.link.look(True)
            s.sendto(FakeKdeConnect.packet("kdeconnect.identity", deviceId="p" * 32,
                                           deviceName="Test"), ("127.0.0.1", self.udp))
            self.spin(0.3)
            kind, body = parse(s.recv(65536))
        self.assertEqual((kind, body["tcpPort"], body["deviceName"]),
                         ("kdeconnect.identity", self.link.tcp_port, "Deskring  test "))

    def test_odd_notifications(self):
        n = notification_from({"id": "1", "title": 5, "ticker": "t", "time": "x",
                               "actions": "no", "silent": "true"})
        self.assertEqual((n.app, n.title, n.text, n.silent, n.actions),
                         ("Phone", "", "t", True, ()))
        for bad in (b"[]", b"{}", b"\xff", b'{"type":1,"body":{}}', b"[" * 100000):
            self.assertIsNone(parse(bad))


if __name__ == "__main__":
    unittest.main()
