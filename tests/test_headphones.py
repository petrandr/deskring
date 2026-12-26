import os
import sys
import unittest

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from deskring.audio.headphones import (connected, in_call, summary, warning,  # noqa: E402
                                       wired_speaker)
from deskring.audio.pipewire import Device, read  # noqa: E402

PHONE, BUDS = "02:00:00:00:00:01", "02:00:00:00:00:02"


def objects(buds_on="hci0", speaker=1):
    def device(i, address, adapter):
        return {"id": i, "type": "PipeWire:Interface:Device", "info": {"props": {
            "api.bluez5.address": address, "api.bluez5.connection": "connected",
            "api.bluez5.path": f"/org/bluez/{adapter}/dev_{address.replace(':', '_')}"}}}

    def node(i, name, media, **props):
        return {"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {
            "node.name": name, "node.description": name.title(), "media.class": media, **props}}}
    return [device(10, PHONE, "hci0"), device(11, BUDS, buds_on),
            node(1, "bluez_output.buds", "Audio/Sink", **{"device.id": 11}),
            node(2, "alsa_output.pci", "Audio/Sink"),
            node(3, "voice", "Stream/Output/Audio", **{
                "api.bluez5.profile": "headset-audio-gateway", "api.bluez5.address": PHONE}),
            {"id": 20, "type": "PipeWire:Interface:Link",
             "info": {"output-node-id": 3, "input-node-id": speaker}}]


def used(chip="1111:2222", **where):
    found = objects(**where)
    return in_call(found, read(found).speaker_name, lambda _adapter: chip)


class HeadphonesTest(unittest.TestCase):
    def test_same_chip(self):
        h = used()
        self.assertTrue(h.shared)
        self.assertEqual(h.key, f"1111:2222 {BUDS}")
        self.assertIn("may break up", warning(h, {}))
        self.assertIn("often breaks up", warning(used("8087:0a2b"), {}))
        self.assertIn("before", warning(h, {h.key: {"name": "", "clear": False}}))
        self.assertEqual(warning(h, {h.key: {"name": "", "clear": True}}), "")

    def test_no_reason_to_warn(self):
        self.assertFalse(used(buds_on="hci1").shared)
        self.assertEqual(warning(used("8087:0a2b", buds_on="hci1"), {}), "")
        self.assertIsNone(used(speaker=2))
        self.assertEqual(warning(None, {}), "")

    def test_own_speakers(self):
        buds, screen, own = (Device("bluez_output.x", "Buds", True),
                             Device("alsa_output.hdmi", "A screen"), Device("alsa_output.pci", "Own"))
        self.assertEqual(wired_speaker([screen, own, buds]), own.name)
        self.assertEqual(wired_speaker([screen, buds]), screen.name)
        self.assertEqual(wired_speaker([buds]), "")

    def test_summary(self):
        found = connected(objects(), PHONE, lambda _a: "").values()
        self.assertIn("not known yet", summary(found, {}, True))
        self.assertIn("connect the phone", summary(found, {}, False))
        self.assertIn("sound clear", summary(found, {BUDS: {"name": "", "clear": True}}, True))
        unknown = connected(objects(), "02:00:00:00:00:99", lambda _a: "").values()
        self.assertTrue(summary(unknown, {}, True).endswith(": not known yet"))
        own = connected(objects("hci1"), PHONE, lambda _a: "").values()
        self.assertIn("of their own", summary(own, {}, True))
        self.assertEqual(summary([], {}, True), "No Bluetooth headphones connected")


if __name__ == "__main__":
    unittest.main()
