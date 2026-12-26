import os
import sys
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from gi.repository import GLib  # noqa: E402
from deskring.ui.tray import Tray  # noqa: E402


class TrayTest(unittest.TestCase):
    def setUp(self):
        self.bus, self.called = mock.Mock(), []
        with mock.patch("deskring.ui.tray.Gio.bus_watch_name_on_connection"):
            self.tray = Tray(self.bus, "id", "Title", "icon", lambda: None)

    def ask(self, method, args):
        invocation = mock.Mock()
        self.tray._call(None, None, None, None, method, args, invocation)
        answer = invocation.return_value.call_args[0][0]
        return answer and answer.unpack()

    def layout(self, parent=0, depth=-1):
        return self.ask("GetLayout", GLib.Variant("(iias)", (parent, depth, [])))[1][2]

    def click(self, i):
        self.ask("Event", GLib.Variant("(isvu)", (i, "clicked", GLib.Variant("i", 0), 0)))
        while GLib.MainContext.default().iteration(False):
            pass

    def person(self, name):
        return f"Call {name}", lambda: self.called.append(name)

    def test_menu_inside_the_menu(self):
        self.tray.set_items([("Off", None), None, ("Call Ann", [self.person("home"),
                                                                self.person("work")])])
        off, line, ann = self.layout()
        self.assertFalse(off[1]["enabled"])
        self.assertEqual(line[1], {"type": "separator"})
        self.assertEqual(ann[1]["children-display"], "submenu")
        self.assertEqual([c[1]["label"] for c in ann[2]], ["Call home", "Call work"])
        self.assertEqual(self.layout(depth=1)[2][2], [])
        self.assertEqual(self.layout(ann[0]), ann[2])
        self.click(ann[0])
        self.click(off[0])
        self.assertEqual(self.called, [])
        self.click(ann[2][1][0])
        self.assertEqual(self.called, ["work"])

    def test_a_late_click_never_calls_someone_else(self):
        self.tray.set_items([self.person("Ann"), self.person("Bob")])
        ann, bob = [i[0] for i in self.layout()]
        self.tray.set_items([self.person("Bob"), self.person("Cat")])
        self.click(ann)
        self.assertEqual(self.called, [])
        self.click(bob)
        self.assertEqual(self.called, ["Bob"])

    def test_tells_the_panel_only_of_changes(self):
        self.tray.set_items([self.person("Ann")])
        self.tray.set_items([self.person("Ann")])
        self.assertEqual(self.bus.emit_signal.call_count, 1)
        self.tray.set_items([("Call Ann", None)])
        self.assertEqual(self.bus.emit_signal.call_count, 2)


if __name__ == "__main__":
    unittest.main()
