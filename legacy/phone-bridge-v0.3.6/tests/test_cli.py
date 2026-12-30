import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from phone_bridge import cli
from phone_bridge.config import AudioEndpointConfig, BridgeProfile, PhoneConfig


PROFILE = BridgeProfile(
    name="mobile-shokz",
    phone=PhoneConfig("02:00:00:00:00:01"),
    audio=AudioEndpointConfig(type="bluetooth", device="02:00:00:00:00:02"),
).validate()


class CliTests(unittest.TestCase):
    def test_staged_dual_sco_result_does_not_use_legacy_capture_valid_key(self):
        payload = {
            "result": "SECOND_SCO_NOT_REQUESTED",
            "btmon": {"phase_headset": {"capture_valid": True}, "phase_second_sco": {"capture_valid": True}},
        }
        with patch.object(cli, "_profile", return_value=PROFILE), patch.object(cli, "dual_sco_test", return_value=payload), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["dual-sco-test", "mobile-shokz"]), 4)

    def test_staged_invalid_capture_exit_code(self):
        payload = {"result": "INVALID_CAPTURE", "btmon": {"phase_headset": {"capture_valid": False}}}
        with patch.object(cli, "_profile", return_value=PROFILE), patch.object(cli, "dual_sco_test", return_value=payload), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["dual-sco-test", "mobile-shokz"]), 5)

    def test_staged_pass_exit_code(self):
        payload = {"result": "DOUBLE_SCO_PASS", "btmon": {"phase_headset": {"capture_valid": True}}}
        with patch.object(cli, "_profile", return_value=PROFILE), patch.object(cli, "dual_sco_test", return_value=payload), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["dual-sco-test", "mobile-shokz"]), 0)

    def test_cvsd_only_flag_is_forwarded(self):
        payload = {"result": "SECOND_SCO_NOT_REQUESTED", "btmon": {"phase_headset": {"capture_valid": True}}}
        with patch.object(cli, "_profile", return_value=PROFILE), patch.object(cli, "dual_sco_test", return_value=payload) as test, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["dual-sco-test", "mobile-shokz", "--cvsd-only"]), 4)
        self.assertTrue(test.call_args.kwargs["cvsd_only"])


if __name__ == "__main__":
    unittest.main()
