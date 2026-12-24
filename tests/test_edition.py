"""Deskring and Deskring Dev next to each other."""
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
from gi.repository import GLib  # noqa: E402
from deskring import edition  # noqa: E402
from deskring.app import App  # noqa: E402


class Bus:
    """Has the names of the apps that run, and closes those that are asked to."""
    def __init__(self, *names, stubborn=False):
        self.names, self.stubborn, self.asked, self.notes = set(names), stubborn, [], []

    def call_sync(self, name, _path, _interface, method, args, *_):
        if method == "Notify":
            self.notes.append(args.unpack()[3])
            return None
        return SimpleNamespace(unpack=lambda: (args.unpack()[0] in self.names,))

    def call(self, name, _path, _interface, _method, args, *_):
        self.asked.append((name, args.unpack()[0]))
        if not self.stubborn:
            self.names.discard(name)


def service(*calls, answers=True):
    return lambda: SimpleNamespace(
        _read=lambda done: answers and GLib.idle_add(lambda: done({}, list(calls)) and False))


class TakeOverTest(unittest.TestCase):
    def take_over(self, bus, calls=service(), **options):
        with mock.patch("sys.stderr"):
            return edition.take_over(bus, calls, **options)

    def test_alone(self):
        bus = Bus()
        self.assertIs(self.take_over(bus), False)
        # Opened a second time: only its window is shown.
        bus = Bus(edition.APP_ID, edition.OTHER_ID)
        self.assertIs(self.take_over(bus), False)
        self.assertEqual(bus.asked, [])

    def test_closes_the_other_one(self):
        bus = Bus(edition.OTHER_ID)
        self.assertIs(self.take_over(bus), True)
        self.assertEqual([name for name, _action in bus.asked], [edition.OTHER_ID])

    def test_never_during_a_call(self):
        bus = Bus(edition.OTHER_ID)
        self.assertIsNone(self.take_over(bus, service("a call")))
        self.assertEqual(bus.asked, [])
        self.assertEqual(len(bus.notes), 1)

    def test_the_other_one_does_not_close(self):
        bus = Bus(edition.OTHER_ID, stubborn=True)
        self.assertIsNone(self.take_over(bus, patience=0.1))
        self.assertEqual(len(bus.notes), 1)

    def test_only_dev_can_step_aside(self):
        bus = Bus()
        edition.ask_to_quit(bus, edition.STABLE_ID)
        edition.ask_to_quit(bus, edition.DEV_ID)
        self.assertEqual([action for _name, action in bus.asked], ["quit", "step-aside"])

    def test_the_other_one_appears(self):
        def appears(calls=(), seconds=60):
            app = mock.Mock(started=0, took_over=False,
                            telephony=SimpleNamespace(calls=calls))
            with mock.patch("deskring.app.ask_to_quit") as ask, \
                    mock.patch("deskring.app.time.monotonic", return_value=seconds):
                App._other_appeared(app, None)
            return ask.called, app.took_over, app._step_aside.called
        self.assertEqual(appears(), (False, False, True))
        self.assertEqual(appears(seconds=1), (True, True, False))  # started at once
        self.assertEqual(appears(calls=["a call"]), (True, True, False))


class EditionTest(unittest.TestCase):
    def ask(self, what, **env):
        env = {k: v for k, v in os.environ.items() if not k.startswith("DESKRING")} | env
        return subprocess.run(
            [sys.executable, "-c", f"from deskring import edition as e; print({what})"],
            cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()

    def test_which_one(self):
        what = "(e.NAME, e.APP_ID, e.FOLDER, e.ICON.rsplit('/')[-1])"
        dev = str(("Deskring Dev", edition.DEV_ID, "deskring-dev", "icon-dev.svg"))
        stable = str(("Deskring", edition.STABLE_ID, "deskring", "icon.svg"))
        self.assertEqual(self.ask(what), dev)  # this is the source
        self.assertEqual(self.ask(what, DESKRING_TEST="1"), stable)
        self.assertEqual(self.ask(what, DESKRING_TEST="1", DESKRING_DEV="1"), dev)
        self.assertEqual(self.ask(what, DESKRING_DEV="0"), stable)

    def test_packages_are_never_dev(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run([os.path.join(ROOT, "packaging/files.sh"), root], check=True)
            found = {f for _d, _s, files in os.walk(root) for f in files}
            self.assertIn("edition.py", found)
            self.assertFalse(found & {"install.sh", "icon-dev.svg"})

    def test_install_and_remove(self):
        with tempfile.TemporaryDirectory() as home:
            apps, config = (os.path.join(home, n) for n in ("data/applications", "config"))
            os.makedirs(apps)
            former = os.path.join(apps, edition.STABLE_ID + ".desktop")

            def write(command):
                with open(former, "w") as f:
                    f.write(f"[Desktop Entry]\nExec={command}\n")

            def run(*args):
                subprocess.run([os.path.join(ROOT, "install.sh"), *args], check=True,
                               capture_output=True, env=os.environ | {
                                   "XDG_DATA_HOME": home + "/data", "XDG_CONFIG_HOME": config})
                return {f for f in os.listdir(apps) if f.endswith(".desktop")}
            write(f'"{ROOT}/deskring.sh" %u')
            self.assertEqual(run(), {edition.DEV_ID + ".desktop"})
            with open(os.path.join(apps, edition.DEV_ID + ".desktop")) as f:
                icon = next(line for line in f if line.startswith("Icon=")).strip()[5:]
            self.assertTrue(os.path.isfile(icon))
            write("deskring %u")  # somebody's own: not touched
            self.assertEqual(run("--remove"), {edition.STABLE_ID + ".desktop"})


if __name__ == "__main__":
    unittest.main()
