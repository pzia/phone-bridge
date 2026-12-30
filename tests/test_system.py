from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from phone_bridge.errors import BackendError
from phone_bridge.system import SystemBackend


class SystemBackendTests(unittest.TestCase):
    def test_missing_tools_fail_before_commands(self) -> None:
        backend = SystemBackend(which=lambda _name: None)
        with self.assertRaisesRegex(BackendError, "Outils Ubuntu requis absents"):
            backend.require_tools()

    def test_status_and_stop_also_require_tools(self) -> None:
        backend = SystemBackend(which=lambda _name: None)
        with self.assertRaises(BackendError):
            backend.status()
        with self.assertRaises(BackendError):
            backend.stop()

    def test_doctor_reports_missing_tools_without_running_them(self) -> None:
        backend = SystemBackend(which=lambda _name: None)
        report = backend.doctor()
        self.assertFalse(report["ok"])
        self.assertTrue(any(check["id"] == "CMD-pw-link" and not check["ok"] for check in report["checks"]))


if __name__ == "__main__":
    unittest.main()
