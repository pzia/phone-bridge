import tempfile
import unittest
from pathlib import Path

from phone_bridge.config import AudioEndpointConfig, BridgeProfile, PhoneConfig, load_profiles, save_profiles
from phone_bridge.util import normalize_mac


class ConfigTests(unittest.TestCase):
    def test_normalize_mac(self):
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        with self.assertRaises(ValueError): normalize_mac("bad")

    def test_bluetooth_profile_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "profiles.toml"
            p = BridgeProfile(
                "x", PhoneConfig("AA:BB:CC:DD:EE:FF"),
                AudioEndpointConfig(type="bluetooth", device="11:22:33:44:55:66"), latency_msec=95,
            ).validate()
            save_profiles({"x": p}, path)
            loaded = load_profiles(path)["x"]
            self.assertEqual(loaded.phone.device, p.phone.device)
            self.assertEqual(loaded.audio.device, p.audio.device)
            self.assertEqual(loaded.audio.type, "bluetooth")
            self.assertEqual(loaded.latency_msec, 95)

    def test_pipewire_profile_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "profiles.toml"
            p = BridgeProfile(
                "usb", PhoneConfig("AA:BB:CC:DD:EE:FF"),
                AudioEndpointConfig(type="pipewire", input="alsa_input.usb.test", output="alsa_output.usb.test"),
            ).validate()
            save_profiles({"usb": p}, path)
            loaded = load_profiles(path)["usb"]
            self.assertEqual(loaded.audio.type, "pipewire")
            self.assertEqual(loaded.audio.input, "alsa_input.usb.test")
            self.assertEqual(loaded.audio.output, "alsa_output.usb.test")

    def test_legacy_01_profile_loads(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "profiles.toml"
            path.write_text('''[profiles.old]\nphone = "AA:BB:CC:DD:EE:FF"\nheadset = "11:22:33:44:55:66"\nheadset_controller = "hci1"\n''')
            loaded = load_profiles(path)["old"]
            self.assertEqual(loaded.audio.type, "bluetooth")
            self.assertEqual(loaded.audio.device, "11:22:33:44:55:66")
            self.assertEqual(loaded.audio.controller, "hci1")

    def test_same_bluetooth_device_rejected(self):
        with self.assertRaises(ValueError):
            BridgeProfile(
                "x", PhoneConfig("AA:BB:CC:DD:EE:FF"),
                AudioEndpointConfig(type="bluetooth", device="AA:BB:CC:DD:EE:FF"),
            ).validate()

    def test_pipewire_requires_both_ends(self):
        with self.assertRaises(ValueError):
            AudioEndpointConfig(type="pipewire", input="src", output=None).validate()
