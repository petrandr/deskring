import os
import sys
import time
import unittest
from unittest import mock

from gi.repository import Gio, GLib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from fake_ofono import PHONE, FakeOFono  # noqa: E402
from deskring.phone.ofono import LEFT_OUT, OFono, phone_service, restart_needed  # noqa: E402
from deskring.audio.recording import pw_record  # noqa: E402
from deskring.phone.telephony import Telephony  # noqa: E402


class OFonoTest(unittest.TestCase):
    def setUp(self):
        self.dbus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        self.dbus.up()
        flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                 | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
        self.buses = [Gio.DBusConnection.new_for_address_sync(self.dbus.get_bus_address(), flags)
                      for _ in range(2)]
        self.phone, self.t = FakeOFono(self.buses[0]), OFono(self.buses[1])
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

    def test_the_phone_and_not_the_mobile_modem(self):
        self.assertEqual(self.t.gateways, {PHONE: "02:00:00:00:00:01"})

    def test_battery(self):
        self.until(lambda: self.t.batteries == {"02:00:00:00:00:01": 80})
        self.phone.set_battery(1)
        self.until(lambda: self.t.batteries == {"02:00:00:00:00:01": 20})

    def test_answer_and_hang_up(self):
        self.phone.add("+35799123456", "incoming")
        self.states("incoming")
        call = self.t.calls[0]
        self.assertEqual((call.number, call.gateway, call.ringing), ("+35799123456", PHONE, True))
        self.t.answer(call)
        self.states("active")
        self.t.hang_up(self.t.calls[0])
        self.states()
        self.assertEqual(self.phone.log, [("Answer",), ("Hangup",)])

    def test_hidden_number(self):
        self.phone.add("withheld", "incoming")
        self.states("incoming")
        self.assertEqual(self.t.calls[0].number, "")

    def test_two_calls(self):
        self.phone.add("99123456", "active")
        self.phone.add("99777888", "waiting")
        self.states("active", "waiting")
        self.t.answer(self.t.calls[1])
        self.states("held", "active")
        self.t.swap(self.t.calls[0])
        self.states("active", "held")

    def test_dial(self):
        self.t.dial("99123456")
        self.states("dialing")
        self.t.send_tone(self.t.calls[0], "5")
        self.until(lambda: len(self.phone.log) == 2)
        self.assertEqual(self.phone.log, [("Dial", "99123456", ""), ("SendTones", "5")])
        self.t.dial("000")
        self.until(lambda: self.errors)
        self.assertEqual(self.errors, ["Call refused"])

    def test_the_phone_leaves_and_returns(self):
        self.phone.add("99123456", "active")
        self.states("active")
        self.phone.set_connected(False)
        self.until(lambda: not self.t.gateways)
        self.assertEqual((self.t.calls, self.t.available), ([], True))
        self.t.dial("99123456")
        self.assertEqual(self.errors, ["Your phone is not connected"])
        self.phone.set_connected(True)
        self.until(lambda: self.t.gateways)
        Gio.bus_unown_name(self.phone.owner)
        self.until(lambda: not self.t.available)
        self.assertEqual(self.t.gateways, {})


class RestartTest(unittest.TestCase):
    def test_what_the_running_sound_system_said(self):
        for pid, log, needed in (("41\n", f"a\n{LEFT_OUT}: it may interfere\n", True),
                                 ("41\n", "a\n", False), ("0\n", LEFT_OUT, False),
                                 ("", LEFT_OUT, False)):
            asked = []

            def output(*command):
                asked.append(command)
                return pid if command[0] == "systemctl" else log
            with mock.patch("deskring.phone.ofono._output", output):
                self.assertEqual(restart_needed(), needed)
            if len(asked) > 1:
                self.assertIn("_PID=41", asked[1])  # not what an earlier one said


class VersionTest(unittest.TestCase):
    def test_what_each_ubuntu_uses(self):
        for version, service, raw in (((1, 0), OFono, False), ((1, 6), Telephony, True)):
            with mock.patch("deskring.audio.pipewire.version", return_value=version), \
                    mock.patch("deskring.audio.recording.version", return_value=version), \
                    mock.patch.object(Telephony, "__init__", return_value=None):
                self.assertIs(type(phone_service("session", "system")), service)
                self.assertIs(type(phone_service("session", None)), Telephony)
                self.assertEqual("--raw" in pw_record("voice"), raw)


if __name__ == "__main__":
    unittest.main()
