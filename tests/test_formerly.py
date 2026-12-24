import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from deskring.formerly import move_over  # noqa: E402


class FormerlyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config, self.data = (os.path.join(folder.name, n) for n in ("config", "data"))
        self.bus = mock.Mock()
        self.bus.call_sync.return_value.unpack.return_value = (False,)

    def write(self, *path):
        path = os.path.join(*path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(path)
        os.chmod(path, 0o600)
        return path

    def move(self):
        return move_over("deskring", self.config, self.data, self.bus)

    def test_everything_moves_once(self):
        for path in ("phonedesk/config.json", "phonedesk/passcode.json",
                     "autostart/local.phonedesk.PhoneDesk.desktop",
                     "wireplumber/wireplumber.conf.d/51-phonedesk.conf",
                     "wireplumber/bluetooth.lua.d/51-phonedesk.lua"):
            self.write(self.config, path)
        self.write(self.data, "phonedesk/recordings/a.ogg")
        self.assertTrue(self.move())
        found = {os.path.relpath(os.path.join(d, f), top) for top in (self.config, self.data)
                 for d, _s, files in os.walk(top) for f in files}
        self.assertEqual(found, {
            "deskring/config.json", "deskring/passcode.json", "deskring/recordings/a.ogg",
            "wireplumber/wireplumber.conf.d/51-deskring.conf",
            "wireplumber/bluetooth.lua.d/51-deskring.lua"})
        self.assertEqual(os.stat(os.path.join(self.config, "deskring/passcode.json")).st_mode
                         & 0o777, 0o600)
        self.assertFalse(self.move())

    def test_never_replaces_newer_settings(self):
        self.write(self.config, "phonedesk/config.json")
        new = self.write(self.config, "deskring/config.json")
        self.assertFalse(self.move())
        with open(new) as f:
            self.assertEqual(f.read(), new)
        self.assertTrue(os.path.exists(os.path.join(self.config, "phonedesk/config.json")))

    def test_nothing_to_move(self):
        self.assertFalse(self.move())
        self.bus.call_sync.assert_not_called()


if __name__ == "__main__":
    unittest.main()
