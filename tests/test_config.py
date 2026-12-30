from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from phone_bridge.config import demo_profile, get_profile, load_profiles
from phone_bridge.errors import ConfigError


class ConfigTests(unittest.TestCase):
    def test_nested_and_legacy_profiles_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.toml"
            path.write_text(
                """
[profiles.nested]
latency_msec = 60
[profiles.nested.phone]
device = "02:00:00:00:00:10"
[profiles.nested.audio]
type = "pipewire"
input = "alsa_input.usb-example"
output = "alsa_output.usb-example"
[profiles.legacy]
phone = "02:00:00:00:00:11"
headset = "02:00:00:00:00:12"
""",
                encoding="utf-8",
            )
            profiles = load_profiles(path)
            self.assertEqual(profiles["nested"].mode, "bluetooth-pipewire")
            self.assertEqual(profiles["nested"].latency_msec, 60)
            self.assertEqual(profiles["legacy"].audio.device, "02:00:00:00:00:12")

    def test_invalid_profile_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.toml"
            path.write_text(
                """
[profiles.bad]
phone = "02:00:00:00:00:20"
headset = "02:00:00:00:00:20"
""",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_profiles(path)

    def test_mock_demo_is_explicit_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.toml"
            with self.assertRaises(ConfigError):
                get_profile("demo", path)
            self.assertEqual(get_profile("demo", path, mock=True).name, "demo")
            self.assertEqual(demo_profile().phone.device, "02:00:00:00:00:01")

    def test_xdg_configuration_is_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            first_path = Path(first) / "phone-bridge" / "profiles.toml"
            second_path = Path(second) / "phone-bridge" / "profiles.toml"
            first_path.parent.mkdir(parents=True)
            second_path.parent.mkdir(parents=True)
            first_path.write_text(
                '[profiles.one]\nphone="02:00:00:00:00:30"\nheadset="02:00:00:00:00:31"\n',
                encoding="utf-8",
            )
            second_path.write_text(
                '[profiles.two]\nphone="02:00:00:00:00:32"\nheadset="02:00:00:00:00:33"\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": first}):
                self.assertEqual(list(load_profiles()), ["one"])
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": second}):
                self.assertEqual(list(load_profiles()), ["two"])


if __name__ == "__main__":
    unittest.main()
