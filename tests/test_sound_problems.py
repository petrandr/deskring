"""Which microphone a call gets, and what the call window says about its sound."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deskring.app import AWAY_SECONDS, App  # noqa: E402
from deskring.audio.echo import CLEANED  # noqa: E402
from deskring.audio.level import GOOD, LOUD, LOW  # noqa: E402
from deskring.audio.pipewire import read  # noqa: E402
from deskring.phone.tracker import Call  # noqa: E402

PHONE = {"api.bluez5.profile": "headset-audio-gateway", "api.bluez5.address": "02:01"}
MIC, USB, BUDS = "alsa_input.a", "alsa_input.usb-headset", "bluez_input.buds"


def objects(chosen="", in_use=MIC, muted=(), volume=1.0, voice=True, buds_on="hci1",
            without=()):
    """muted: node ids. without: names of microphones that are not there. The microphones are 2, 3 and 4, our voice's stream is 6."""
    nodes = {1: ("speaker", "Audio/Sink", {}), 2: (MIC, "Audio/Source", {}),
             3: (USB, "Audio/Source", {}), 4: (BUDS, "Audio/Source", {"device.id": 11})}
    links = []
    if voice:
        nodes |= {5: ("voice", "Stream/Output/Audio", PHONE),
                  6: ("ours", "Stream/Input/Audio", PHONE | {"target.object": MIC})}
        links = [(5, 1), ({MIC: 2, USB: 3, BUDS: 4}[in_use], 6)]
    return [{"id": i, "type": "PipeWire:Interface:Node", "info": {
                "params": {"Props": [{"mute": i in muted, "channelVolumes": [volume]}]},
                "props": {"node.name": name, "media.class": media, **props}}}
            for i, (name, media, props) in nodes.items() if name not in without] + [
        {"id": i, "type": "PipeWire:Interface:Device", "info": {"props": {
            "api.bluez5.address": address, "api.bluez5.connection": "connected",
            "api.bluez5.path": f"/org/bluez/{adapter}/dev_{i}"}}}
        for i, address, adapter in ((10, "02:01", "hci0"), (11, "02:02", buds_on))] + [
        {"id": 100 + i, "type": "PipeWire:Interface:Link", "info": {
            "output-node-id": a, "input-node-id": b}} for i, (a, b) in enumerate(links)] + [
        {"id": 200, "type": "PipeWire:Interface:Metadata",
         "props": {"metadata.name": "default"}, "metadata": [
             {"key": "default.audio.sink", "value": {"name": "speaker"}},
             {"key": "default.audio.source", "value": {"name": chosen}}]}]


class SoundProblemsTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.app = mock.Mock(
            testing=False, routed={}, recorded=None, away_since=None,
            sound=mock.Mock(muted=False), level=mock.Mock(**{"look.return_value": GOOD}),
            config={"speaker": "", "microphone": "", "echo-cancel": False, "headphones": {},
                    "boost": {}})
        for name in ("_sound_is_away", "_show_sound_problem", "_unmute", "_lower_microphone",
                     "_change_boost", "set_boost"):
            setattr(self.app, name, getattr(App, name).__get__(self.app))

    def follow(self, found, state="active"):
        """Returns what the call window warns about, or ""."""
        self.app.telephony.calls = [Call("/1", "/", state=state)]
        with mock.patch("deskring.audio.pipewire.dump", lambda: found), \
                mock.patch("deskring.audio.pipewire.route", return_value=True), \
                mock.patch("deskring.app.time.monotonic", lambda: self.now):
            App._follow_audio(self.app)
        return self.app.call_window.show_warning.call_args[0][0]

    def test_the_microphone_chosen_in_the_system(self):
        self.follow(objects(USB))
        self.assertEqual(self.app.routed, {6: USB})
        self.follow(objects(MIC))  # changed during the call
        self.assertEqual(self.app.routed, {6: MIC})

    def test_not_a_bluetooth_one_nor_one_that_is_gone(self):
        for chosen in (BUDS, "alsa_input.gone", ""):
            self.assertEqual(read(objects(chosen)).system_microphone, "")
            self.follow(objects(chosen))
            self.assertEqual(self.app.routed, {6: MIC})  # the computer's own

    def test_the_microphone_that_calls_start_with_was_unplugged(self):
        self.app.config["microphone"] = USB
        self.follow(objects(USB, without=[USB]))
        self.assertEqual(self.app.routed, {6: MIC})
        self.app.routed.clear()
        self.app.config["microphone"] = ""
        self.follow(objects(BUDS, in_use=USB, without=[MIC]))
        self.assertEqual(self.app.routed, {6: USB})
        self.app.routed.clear()
        self.follow(objects(BUDS, in_use=BUDS, without=[MIC, USB], buds_on="hci0"))
        self.assertEqual(self.app.routed, {})  # rather no microphone than no sound

    def test_the_call_windows_choice_comes_first(self):
        self.app.config["microphone"] = BUDS
        self.follow(objects(USB))
        self.assertEqual(self.app.routed, {6: BUDS})

    def test_no_bluetooth_microphone_on_the_phones_chip(self):
        self.app._cannot_speak = App._cannot_speak.__get__(self.app)
        self.app.config["microphone"] = BUDS  # from an older version
        self.follow(objects(BUDS, buds_on="hci0"))
        self.assertEqual(self.app.routed, {6: MIC})
        self.app._save.assert_called_once_with("microphone", "")
        self.assertIn("shares a Bluetooth chip", self.app.tell.call_args[0][0])
        self.app._save.reset_mock()
        for buds_on, saved in (("hci0", False), ("hci1", True)):
            with mock.patch("deskring.audio.pipewire.dump", lambda: objects(buds_on=buds_on)):
                App.choose_device(self.app, "microphone", BUDS)
            self.assertEqual(self.app._save.called, saved)

    def test_muted_in_the_system(self):
        self.assertEqual(self.follow(objects()), "")
        for node in (2, 6):  # the microphone, or only what the call gets of it
            self.assertIn("microphone is muted", self.follow(objects(muted=[node])))
            self.app.call_window.show_warning.call_args[0][2]()
            self.app.sound.unmute.assert_called_with([node])
        self.assertEqual(self.follow(objects(muted=[3])), "")  # not used by the call
        self.assertIn("volume is zero", self.follow(objects(volume=0)))
        self.app.sound.muted = True  # the user knows
        self.assertEqual(self.follow(objects(muted=[2])), "")
        self.assertEqual(self.follow(objects(volume=0)), "")

    def test_too_loud(self):
        self.app.level.look.return_value = LOUD
        self.assertIn("too loud, at 100%", self.follow(objects()))
        self.app.level.look.assert_called_with(MIC, 100, True, 0)
        self.app.call_window.show_warning.call_args[0][2]()
        self.app.sound.set_volume.assert_called_once_with(2, 65)
        self.assertIn("is muted", self.follow(objects(muted=[2])))  # that matters more
        self.follow(objects(), "held")
        self.app.level.look.assert_called_with(MIC, 100, False, 0)
        self.app.config["microphone"] = BUDS
        self.follow(objects(in_use=BUDS))  # a headset sets its own level
        self.assertEqual(self.app.level.look.call_args[0][0], "")

    def test_too_quiet(self):
        self.app.config["echo-cancel"] = True
        self.app._save = self.app.config.__setitem__
        self.app.level.look.return_value, self.app.level.boost = LOW, 24
        cleaning = objects() + [
            {"id": 9, "type": "PipeWire:Interface:Node", "info": {
                "params": {"Props": [{"channelVolumes": [1.0]}]},
                "props": {"node.name": CLEANED, "media.class": "Audio/Source"}}}]
        self.assertIn("very quiet", self.follow(cleaning))
        self.app.sound.set_boost.assert_not_called()
        self.app.call_window.show_warning.call_args[0][2]()
        self.assertEqual(self.app.config["boost"], {MIC: 24})
        self.app.level.look.return_value = LOUD
        self.assertIn("boost makes", self.follow(cleaning))
        self.app.sound.set_boost.assert_called_once_with(9, 24)
        self.app.level.look.assert_called_with(MIC, 100, True, 24)
        self.app.call_window.show_warning.call_args[0][2]()
        self.assertEqual(self.app.config["boost"], {MIC: 16})
        self.app.sound.set_volume.assert_not_called()  # other apps use that one
        self.app.config["boost"] = {}
        self.app.level.look.return_value = LOW
        self.assertIn("Turn it up", self.follow(objects(volume=.125)))  # 50%
        self.assertEqual(self.follow(objects()), "")  # nothing there that could boost it

    def test_the_phone_keeps_the_sound(self):
        away = objects(voice=False)
        self.assertEqual(self.follow(away), "")  # it may still come
        self.now += AWAY_SECONDS
        self.assertIn("is on your phone", self.follow(away))
        self.assertTrue(self.app.call_window.show_devices.call_args[0][1])
        self.assertEqual(self.follow(objects()), "")
        self.assertEqual(self.follow(away), "")
        self.now += AWAY_SECONDS
        self.assertEqual(self.follow(away, "alerting"), "")
        self.assertEqual(self.follow(away, "held"), "")


if __name__ == "__main__":
    unittest.main()
