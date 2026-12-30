import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

from phone_bridge.audio import Endpoint, _profile_candidates, audio_inventory, endpoints_for_mac, load_loopback, wait_named_duplex_endpoints


class AudioTests(unittest.TestCase):
    @patch("phone_bridge.audio.list_endpoints")
    def test_endpoint_matching_by_mac(self, listing):
        listing.return_value = {
            "sources": [Endpoint("bluez_input.AA_BB_CC_DD_EE_FF.0", "Phone", "source", None, {})],
            "sinks": [Endpoint("bluez_output.AA_BB_CC_DD_EE_FF.1", "Phone", "sink", None, {})],
        }
        result = endpoints_for_mac("AA:BB:CC:DD:EE:FF")
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(len(result["sinks"]), 1)

    def test_profile_candidates_prefers_msbc(self):
        card = {"profiles": [
            {"name": "headset-head-unit-cvsd", "available": "yes"},
            {"name": "headset-head-unit-msbc", "available": "yes"},
        ]}
        self.assertEqual(_profile_candidates(card, True)[0], "headset-head-unit-msbc")

    def test_phone_profile_candidate(self):
        card = {"profiles": [{"name": "off", "available": "yes"}, {"name": "audio-gateway", "description": "Audio Gateway (A2DP Source & HSP/HFP AG)", "available": "yes"}]}
        self.assertEqual(_profile_candidates(card, True, role="phone"), ["audio-gateway"])

    @patch("phone_bridge.audio.run")
    def test_loopback_returns_module_id(self, run):
        run.return_value = CompletedProcess([], 0, stdout="42\n", stderr="")
        self.assertEqual(load_loopback("src", "sink", 80), 42)
        self.assertIn("module-loopback", run.call_args.args[0])

    @patch("phone_bridge.audio.endpoint_by_name")
    def test_wait_named_pair(self, endpoint):
        endpoint.side_effect = [Endpoint("src", None, "source", None, {}), Endpoint("sink", None, "sink", None, {})]
        result = wait_named_duplex_endpoints("src", "sink", 1)
        self.assertEqual(result["source"].name, "src")
        self.assertEqual(result["sink"].name, "sink")

    @patch("phone_bridge.audio.get_default_sink", return_value="out")
    @patch("phone_bridge.audio.get_default_source", return_value="in")
    @patch("phone_bridge.audio.list_endpoints")
    def test_audio_inventory(self, listing, source, sink):
        listing.return_value = {"sources": [Endpoint("in", "Mic", "source", None, {})], "sinks": [Endpoint("out", "Speaker", "sink", None, {})]}
        result = audio_inventory()
        self.assertEqual(result["default_source"], "in")
        self.assertEqual(result["default_sink"], "out")
