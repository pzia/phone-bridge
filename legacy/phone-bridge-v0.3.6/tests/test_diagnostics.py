import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from phone_bridge.diagnostics import (
    _allocate_btmon_capture, _capture_valid, _cleanup_capture_dir, _interpret,
    _interpret_sequential, _phone_stage_summary, _read_text_quiet, _sudo_prefix,
    _apply_cvsd_only_override, _restore_cvsd_only_override, _collect_audio_journal,
    summarize_btmon, summarize_phone_control,
)


PHONE = "02:00:00:00:00:01"
AUDIO = "02:00:00:00:00:02"


class DiagnosticsTests(unittest.TestCase):
    def test_simultaneous_sco_detected(self):
        text = f'''
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Success (0x00)
      Handle: 266
      Address: {PHONE} (Google)
      Link type: eSCO (0x02)
> SCO Data RX: Handle 266 flags 0x00 dlen 60
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Success (0x00)
      Handle: 267
      Address: {AUDIO} (Shokz)
      Link type: eSCO (0x02)
< SCO Data TX: Handle 267 flags 0x00 dlen 60
> HCI Event: Disconnect Complete (0x05)
      Status: Success (0x00)
      Handle: 266 Address: {PHONE} (Google)
      Reason: Remote User Terminated Connection (0x13)
'''
        result = summarize_btmon(text, PHONE, AUDIO)
        self.assertTrue(result["simultaneous_sco_observed"])
        self.assertEqual(result["sco_packets_by_address"][PHONE]["rx"], 1)
        self.assertEqual(result["sco_packets_by_address"][AUDIO]["tx"], 1)
        self.assertEqual(set(result["successful_sync_addresses"]), {PHONE, AUDIO})

    def test_single_sco_is_not_success(self):
        text = f'''
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Success (0x00)
      Handle: 266
      Address: {PHONE} (Google)
      Link type: eSCO (0x02)
'''
        result = summarize_btmon(text, PHONE, AUDIO)
        self.assertFalse(result["simultaneous_sco_observed"])
        code, message = _interpret(result, True)
        self.assertEqual(code, "FAIL")
        self.assertIn("un seul côté", message)

    def test_failed_second_esco_is_reported(self):
        text = f'''
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Success (0x00)
      Handle: 266
      Address: {PHONE} (Google)
      Link type: eSCO (0x02)
> HCI Event: Connect Request (0x04) plen 10
      Address: {AUDIO} (Shokz)
      Link type: eSCO (0x02)
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Connection Rejected due to Limited Resources (0x0d)
      Handle: 267
      Address: {AUDIO} (Shokz)
      Link type: eSCO (0x02)
'''
        result = summarize_btmon(text, PHONE, AUDIO)
        self.assertFalse(result["simultaneous_sco_observed"])
        self.assertEqual(result["sync_requests"][0]["address"], AUDIO)
        self.assertTrue(result["controller_failures"])
        self.assertIn("Limited Resources", result["sync_events"][1]["status"])
        code, _ = _interpret(result, True)
        self.assertEqual(code, "FAIL")

    def test_event_blocks_do_not_borrow_address_from_next_event(self):
        text = f'''
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Connection Timeout (0x08)
> HCI Event: Synchronous Connect Complete (0x2c)
      Status: Success (0x00)
      Handle: 266
      Address: {PHONE} (Google)
      Link type: eSCO (0x02)
'''
        result = summarize_btmon(text, PHONE, AUDIO)
        self.assertIsNone(result["sync_events"][0]["address"])
        self.assertEqual(result["sync_events"][1]["address"], PHONE)

    def test_invalid_capture_never_claims_failure_or_pass(self):
        summary = summarize_btmon("", PHONE, AUDIO)
        code, message = _interpret(summary, False)
        self.assertEqual(code, "INVALID_CAPTURE")
        self.assertIn("aucun verdict", message)

    def test_btmon_capture_uses_private_tmp_directory(self):
        capture_dir, raw_path, stderr_path = _allocate_btmon_capture()
        try:
            self.assertEqual(capture_dir.parent, Path("/tmp"))
            self.assertEqual(capture_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(raw_path.parent, capture_dir)
            self.assertEqual(stderr_path.parent, capture_dir)
        finally:
            _cleanup_capture_dir(capture_dir)

    def test_btmon_stderr_can_be_reported(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "btmon.stderr"
            path.write_text("Failed to open monitor socket\n", encoding="utf-8")
            self.assertEqual(_read_text_quiet(path), "Failed to open monitor socket")

    def test_capture_requires_more_than_btsnoop_header_and_decoded_event(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "capture.btsnoop"
            path.write_bytes(b"btsnoop\0" + b"\0" * 8)
            valid, size = _capture_valid(path, "> HCI Event: Test\n", 0)
            self.assertFalse(valid)
            self.assertEqual(size, 16)
            path.write_bytes(path.read_bytes() + b"x")
            valid, _ = _capture_valid(path, "> HCI Event: Test\n", 0)
            self.assertTrue(valid)
            valid, _ = _capture_valid(path, "Bluetooth monitor\n", 0)
            self.assertFalse(valid)

    def test_sudo_noninteractive_prefix_after_validation(self):
        import os
        from unittest.mock import patch
        with patch.object(os, "geteuid", return_value=1000):
            self.assertEqual(_sudo_prefix(), ["sudo"])
            self.assertEqual(_sudo_prefix(non_interactive=True), ["sudo", "-n"])

    def test_python_supports_process_group_without_new_session(self):
        # Regression guard for 0.3.2: process_group=0 preserves the controlling TTY
        # while isolating btmon for killpg(). Python >=3.11 is required by the project.
        import inspect
        import subprocess
        self.assertIn("process_group", inspect.signature(subprocess.Popen).parameters)
        source = Path(__file__).parents[1] / "src" / "phone_bridge" / "diagnostics.py"
        text = source.read_text(encoding="utf-8")
        self.assertIn("process_group=0", text)
        self.assertNotIn("start_new_session=True", text)

    def test_local_setup_sync_request_is_parsed(self):
        text = f'''\n< HCI Command: Setup Synchronous Connection (0x01|0x0028) plen 17\n      Handle: 256 Address: {AUDIO} (Shokz)\n      Transmit bandwidth: 8000\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 267\n      Address: {AUDIO} (Shokz)\n      Link type: eSCO (0x02)\n'''
        result = summarize_btmon(text, PHONE, AUDIO)
        self.assertEqual(result["sync_requests"][0]["address"], AUDIO)
        self.assertEqual(result["sync_requests"][0]["kind"], "local_setup_command")

    def test_initial_headset_sco_plus_phone_success_is_pass(self):
        stage1 = summarize_btmon(f'''\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 267\n      Address: {AUDIO} (Shokz)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO)
        stage2 = summarize_btmon(f'''\n> HCI Event: Connect Request (0x04) plen 10\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 522\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO, initial_active_addresses={AUDIO}, initial_handle_to_addr={267: AUDIO})
        self.assertTrue(stage2["simultaneous_sco_observed"])
        code, _ = _interpret_sequential(stage1, True, stage2, True)
        self.assertEqual(code, "DOUBLE_SCO_PASS")

    def test_headset_drop_before_phone_success_is_distinguished(self):
        stage1 = summarize_btmon(f'''\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 267\n      Address: {AUDIO} (Shokz)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO)
        stage2 = summarize_btmon(f'''\n> HCI Event: Disconnect Complete (0x05)\n      Status: Success (0x00)\n      Handle: 267 Address: {AUDIO} (Shokz)\n      Reason: Connection Terminated By Local Host (0x16)\n> HCI Event: Connect Request (0x04) plen 10\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 522\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO, initial_active_addresses={AUDIO}, initial_handle_to_addr={267: AUDIO})
        self.assertFalse(stage2["simultaneous_sco_observed"])
        code, _ = _interpret_sequential(stage1, True, stage2, True)
        self.assertEqual(code, "SECOND_SCO_DROPPED_FIRST")

    def test_no_phone_request_is_not_called_controller_failure(self):
        stage1 = summarize_btmon(f'''\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 267\n      Address: {AUDIO} (Shokz)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO)
        stage2 = summarize_btmon('', PHONE, AUDIO, initial_active_addresses={AUDIO}, initial_handle_to_addr={267: AUDIO})
        code, _ = _interpret_sequential(stage1, True, stage2, True)
        self.assertEqual(code, "SECOND_SCO_NOT_REQUESTED")

    def test_rejected_phone_second_sco_is_distinguished(self):
        stage1 = summarize_btmon(f'''\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Success (0x00)\n      Handle: 267\n      Address: {AUDIO} (Shokz)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO)
        stage2 = summarize_btmon(f'''\n> HCI Event: Connect Request (0x04) plen 10\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n> HCI Event: Synchronous Connect Complete (0x2c)\n      Status: Connection Rejected due to Limited Resources (0x0d)\n      Handle: 522\n      Address: {PHONE} (Google)\n      Link type: eSCO (0x02)\n''', PHONE, AUDIO, initial_active_addresses={AUDIO}, initial_handle_to_addr={267: AUDIO})
        code, _ = _interpret_sequential(stage1, True, stage2, True)
        self.assertEqual(code, "SECOND_SCO_REJECTED")

    def test_headset_bt_connection_is_not_equated_with_sco(self):
        stage1 = summarize_btmon('', PHONE, AUDIO)
        code, message = _interpret_sequential(stage1, True, None, None)
        self.assertEqual(code, "HEADSET_SCO_NOT_ESTABLISHED")
        self.assertIn("Bluetooth PC↔casque", message)

    def test_phone_control_detects_hfp_and_msbc(self):
        text = f'''
> HCI Event: Connect Complete (0x03) plen 11
      Status: Success (0x00)
      Handle: 64
      Address: {PHONE} (Google)
      Link type: ACL (0x01)
      41 54 2b 42 52 53 46 3d 31 34 34 0d  AT+BRSF=144.
      0d 0a 2b 42 43 53 3a 20 32 0d 0a     ..+BCS: 2..
      41 54 2b 42 43 53 3d 32 0d           AT+BCS=2.
'''
        result = summarize_phone_control(text, PHONE)
        self.assertTrue(result["hfp_control_observed_in_phase"])
        self.assertTrue(result["codec_negotiation_observed"])
        self.assertEqual(result["codec_selected"], "mSBC")
        self.assertEqual(result["phone_acl_connect_events"][0]["address"], PHONE)

    def test_phone_stage_pinpoints_missing_pipewire_card_after_codec(self):
        probe = {
            "bluez_device_before": {"connected": True},
            "bluez_device_after": {"connected": True},
            "audio_state_history": [
                {"card_visible": False, "active_profile": None, "downlink": None, "uplink": None}
            ],
            "phone_streams_seen": False,
        }
        control = {
            "hfp_control_observed_in_phase": True,
            "rfcomm_observed_in_phase": True,
            "codec_negotiation_observed": True,
            "codec_selected": "mSBC",
        }
        second = summarize_btmon('', PHONE, AUDIO, initial_active_addresses={AUDIO})
        stage = _phone_stage_summary(probe, control, second)
        self.assertEqual(stage["blocking_stage"], "PIPEWIRE_BLUEZ_CARD_NOT_MATERIALIZED_AFTER_HFP_CODEC")
        self.assertTrue(stage["bluez_acl_connected_before"])

    def test_phone_stage_pinpoints_streams_without_sco_request(self):
        probe = {
            "bluez_device_before": {"connected": True},
            "bluez_device_after": {"connected": True},
            "audio_state_history": [
                {"card_visible": True, "active_profile": "audio-gateway", "downlink": "bluez_input.phone", "uplink": "bluez_output.phone"}
            ],
            "phone_streams_seen": True,
        }
        second = summarize_btmon('', PHONE, AUDIO, initial_active_addresses={AUDIO})
        stage = _phone_stage_summary(probe, {}, second)
        self.assertEqual(stage["blocking_stage"], "SCO_NOT_REQUESTED_AFTER_PHONE_STREAMS")

    def test_phone_control_records_full_codec_switch_sequence(self):
        text = '''
RFCOMM: UIH
0d 0a 2b 42 43 53 3a 20 32 0d 0a  ..+BCS: 2..
41 54 2b 42 43 53 3d 32 0d        AT+BCS=2.
0d 0a 2b 42 43 53 3a 20 31 0d 0a  ..+BCS: 1..
41 54 2b 42 43 53 3d 31 0d        AT+BCS=1.
'''
        result = summarize_phone_control(text, PHONE)
        self.assertEqual([item["codec_id"] for item in result["codec_sequence"]], [2, 2, 1, 1])
        self.assertEqual(result["codec_selected_initial"], "mSBC")
        self.assertEqual(result["codec_selected_final"], "CVSD")
        self.assertEqual(result["codec_selected"], "CVSD")
        self.assertTrue(result["codec_switch_observed"])

    def test_phone_control_single_cvsd_has_no_switch(self):
        result = summarize_phone_control("+BCS: 1\nAT+BCS=1\n", PHONE)
        self.assertEqual(result["codec_selected_final"], "CVSD")
        self.assertFalse(result["codec_switch_observed"])

    def test_cvsd_override_uses_wireplumber_04_user_lua_and_restores(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            with patch("phone_bridge.diagnostics.xdg_config_home", return_value=base), \
                 patch("phone_bridge.diagnostics._wireplumber_version", return_value={"raw": "0.4.17", "major": 0, "minor": 4, "patch": 17}), \
                 patch("phone_bridge.diagnostics._restart_wireplumber", return_value={"returncode": 0}):
                state = _apply_cvsd_only_override()
                path = Path(state["path"])
                self.assertIn("bluetooth.lua.d", str(path))
                self.assertIn('bluez5.enable-msbc"] = false', path.read_text())
                restored = _restore_cvsd_only_override(state)
                self.assertTrue(restored["restored"])
                self.assertFalse(path.exists())

    def test_cvsd_override_preserves_preexisting_file(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            path = base / "wireplumber" / "bluetooth.lua.d" / "99-phone-bridge-cvsd-only.lua"
            path.parent.mkdir(parents=True)
            path.write_text("-- existing\n", encoding="utf-8")
            with patch("phone_bridge.diagnostics.xdg_config_home", return_value=base), \
                 patch("phone_bridge.diagnostics._wireplumber_version", return_value={"raw": "0.4.17", "major": 0, "minor": 4, "patch": 17}), \
                 patch("phone_bridge.diagnostics._restart_wireplumber", return_value={"returncode": 0}):
                state = _apply_cvsd_only_override()
                self.assertNotEqual(path.read_text(), "-- existing\n")
                _restore_cvsd_only_override(state)
                self.assertEqual(path.read_text(), "-- existing\n")

    def test_audio_journal_filters_bluetooth_lines(self):
        from subprocess import CompletedProcess
        data = "normal line\nwireplumber: Failure in Bluetooth audio transport\npipewire: bluez_output.phone error\n"
        with patch("phone_bridge.diagnostics.run", return_value=CompletedProcess([], 0, data, "")):
            result = _collect_audio_journal(1.0, 2.0, PHONE, AUDIO)
        self.assertEqual(result["matched_count"], 2)
        self.assertTrue(any("Bluetooth audio transport" in line for line in result["matched_lines"]))


if __name__ == "__main__":
    unittest.main()
