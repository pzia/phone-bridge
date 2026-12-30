from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CLI = ROOT / "phone-bridge"


class CliIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.env = os.environ.copy()
        self.env.update({
            "HOME": str(self.base / "home"),
            "XDG_CONFIG_HOME": str(self.base / "config"),
            "XDG_DATA_HOME": str(self.base / "data"),
            "XDG_STATE_HOME": str(self.base / "state"),
            "PHONE_BRIDGE_STATE_DIR": str(self.base / "runtime"),
            "PATH": "",
        })

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str, backend: str | None = "mock", env: dict[str, str] | None = None):
        command = [sys.executable, str(CLI)]
        if backend:
            command.extend(["--backend", backend])
        command.extend(arguments)
        return subprocess.run(command, text=True, capture_output=True, env=env or self.env, timeout=30)

    def test_help_and_version(self) -> None:
        help_result = self.run_cli("--help", backend=None)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("start", help_result.stdout)
        self.assertIn("--backend", help_result.stdout)
        version_result = self.run_cli("--version", backend=None)
        self.assertEqual(version_result.returncode, 0, version_result.stderr)
        self.assertIn("phone-bridge 0.1.0", version_result.stdout)

    def test_mock_lifecycle_toggle_and_stop(self) -> None:
        started = self.run_cli("start", "demo")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertTrue(json.loads(started.stdout)["active"])
        status = self.run_cli("status")
        self.assertTrue(json.loads(status.stdout)["active"])
        toggled_off = self.run_cli("toggle", "demo")
        self.assertEqual(toggled_off.returncode, 0, toggled_off.stderr)
        self.assertFalse(json.loads(toggled_off.stdout)["active"])
        toggled_on = self.run_cli("toggle", "demo")
        self.assertTrue(json.loads(toggled_on.stdout)["active"])
        stopped = self.run_cli("stop")
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertFalse(json.loads(stopped.stdout)["active"])
        self.assertFalse(json.loads(self.run_cli("status").stdout)["active"])

    def test_profiles_probe_and_doctor_mock_without_path_tools(self) -> None:
        profiles = self.run_cli("profiles")
        self.assertEqual(profiles.returncode, 0, profiles.stderr)
        self.assertIn("demo", json.loads(profiles.stdout))
        probe = self.run_cli("probe", "demo")
        self.assertEqual(probe.returncode, 0, probe.stderr)
        self.assertTrue(json.loads(probe.stdout)["ok_for_live_attempt"])
        doctor = self.run_cli("doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        self.assertTrue(json.loads(doctor.stdout)["ok"])

    def test_configuration_is_isolated_and_not_rewritten(self) -> None:
        config = Path(self.env["XDG_CONFIG_HOME"]) / "phone-bridge" / "profiles.toml"
        config.parent.mkdir(parents=True)
        config.write_text(
            '[profiles.custom]\nphone="02:00:00:00:00:40"\nheadset="02:00:00:00:00:41"\n',
            encoding="utf-8",
        )
        before = config.read_bytes()
        profiles = self.run_cli("profiles")
        self.assertIn("custom", json.loads(profiles.stdout))
        started = self.run_cli("start", "custom")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(config.read_bytes(), before)
        other = self.env.copy()
        other.update({
            "XDG_CONFIG_HOME": str(self.base / "other-config"),
            "XDG_DATA_HOME": str(self.base / "other-data"),
            "XDG_STATE_HOME": str(self.base / "other-state"),
            "PHONE_BRIDGE_STATE_DIR": str(self.base / "other-runtime"),
        })
        other_status = self.run_cli("status", env=other)
        self.assertFalse(json.loads(other_status.stdout)["active"])
        other_profiles = self.run_cli("profiles", env=other)
        self.assertNotIn("custom", json.loads(other_profiles.stdout))

    def test_errors_are_clear_and_real_start_does_not_touch_state(self) -> None:
        unknown = self.run_cli("start", "unknown")
        self.assertEqual(unknown.returncode, 10)
        self.assertIn("introuvable", unknown.stderr)
        config = Path(self.env["XDG_CONFIG_HOME"]) / "phone-bridge" / "profiles.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(
            '[profiles.custom]\nphone="02:00:00:00:00:40"\nheadset="02:00:00:00:00:41"\n',
            encoding="utf-8",
        )
        real = self.run_cli("start", "custom", backend="auto")
        self.assertEqual(real.returncode, 10)
        self.assertIn("Outils Ubuntu requis absents", real.stderr)
        self.assertIn("aucune modification", real.stderr)
        self.assertFalse((Path(self.env["PHONE_BRIDGE_STATE_DIR"]) / "state.json").exists())


if __name__ == "__main__":
    unittest.main()
