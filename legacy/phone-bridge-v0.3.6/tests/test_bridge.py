import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from phone_bridge.audio import Endpoint
from phone_bridge.bluetooth import BluetoothDevice
from phone_bridge.bridge import start
from phone_bridge.config import AudioEndpointConfig, BridgeProfile, PhoneConfig
from phone_bridge.pipewire_native import NativeNode


def dev(mac, connected=False):
    return BluetoothDevice(mac, "x", "x", True, True, connected, [], "")


def node(i, name, media_class):
    return NativeNode(i, name, name, media_class, "suspended", {})


def bt_profile():
    return BridgeProfile(
        "bt", PhoneConfig("AA:BB:CC:DD:EE:FF"),
        AudioEndpointConfig(type="bluetooth", device="11:22:33:44:55:66"),
    )


def pw_profile():
    return BridgeProfile(
        "usb", PhoneConfig("AA:BB:CC:DD:EE:FF"),
        AudioEndpointConfig(type="pipewire", input="usb.src", output="usb.sink"),
    )


class BridgeTests(unittest.TestCase):
    @patch("phone_bridge.bridge.append_event")
    @patch("phone_bridge.bridge.node_health")
    @patch("phone_bridge.bridge.ensure_node_link")
    @patch("phone_bridge.bridge.wait_phone_stream_nodes")
    @patch("phone_bridge.bridge.connect_profile")
    @patch("phone_bridge.bridge._prepare_audio_endpoint")
    @patch("phone_bridge.bridge.set_default_sink")
    @patch("phone_bridge.bridge.set_default_source")
    @patch("phone_bridge.bridge.device_info")
    @patch("phone_bridge.bridge.get_default_sink", return_value="old.sink")
    @patch("phone_bridge.bridge.get_default_source", return_value="old.source")
    @patch("phone_bridge.bridge.read_state", return_value=None)
    @patch("phone_bridge.bridge.time.sleep")
    def test_bluetooth_start_success(self, sleep, state, source, sink, device, set_source, set_sink, prepare, connect, wait_phone, link, health, event):
        device.side_effect = [dev("AA:BB:CC:DD:EE:FF"), dev("11:22:33:44:55:66")]
        audio_ep = {"source": Endpoint("hs.src", None, "source", None, {}), "sink": Endpoint("hs.sink", None, "sink", None, {})}
        audio_native = {"source": node(10, "hs.src", "Audio/Source"), "sink": node(11, "hs.sink", "Audio/Sink")}
        prepare.return_value = (audio_ep, audio_native, "hci0", "11:22:33:44:55:66", {"controller":"hci0", "mac":"11:22:33:44:55:66"})
        connect.return_value = {"controller": "hci0", "mac": "AA:BB:CC:DD:EE:FF"}
        wait_phone.return_value = {
            "downlink": node(20, "phone.down", "Stream/Output/Audio"),
            "uplink": node(21, "phone.up", "Stream/Input/Audio"),
        }
        link.side_effect = [
            [{"output_node":"phone.down","output_port":"out","input_node":"hs.sink","input_port":"in","created":True}],
            [{"output_node":"hs.src","output_port":"out","input_node":"phone.up","input_port":"in","created":True}],
        ]
        health.return_value = {"phone.down":"running", "phone.up":"running", "hs.src":"running", "hs.sink":"running"}
        with tempfile.TemporaryDirectory() as td, patch("phone_bridge.bridge.state_path", return_value=Path(td)/"state.json"):
            result = start(bt_profile())
            self.assertTrue(result["ok"])
            self.assertEqual(result["routing_backend"], "pipewire-native")
            self.assertTrue(result["double_sco_required"])
            self.assertEqual(len(result["links"]), 2)
            set_source.assert_called_once_with("hs.src")
            set_sink.assert_called_once_with("hs.sink")
            link.assert_any_call("phone.down", "hs.sink")
            link.assert_any_call("hs.src", "phone.up")

    @patch("phone_bridge.bridge.append_event")
    @patch("phone_bridge.bridge.node_health")
    @patch("phone_bridge.bridge.ensure_node_link")
    @patch("phone_bridge.bridge.wait_phone_stream_nodes")
    @patch("phone_bridge.bridge.connect_profile", return_value={"controller":"hci0"})
    @patch("phone_bridge.bridge._prepare_audio_endpoint")
    @patch("phone_bridge.bridge.set_default_sink")
    @patch("phone_bridge.bridge.set_default_source")
    @patch("phone_bridge.bridge.device_info", return_value=dev("AA:BB:CC:DD:EE:FF"))
    @patch("phone_bridge.bridge.get_default_sink", return_value="old.sink")
    @patch("phone_bridge.bridge.get_default_source", return_value="old.source")
    @patch("phone_bridge.bridge.read_state", return_value=None)
    @patch("phone_bridge.bridge.time.sleep")
    def test_pipewire_start(self, sleep, state, source, sink, device, set_source, set_sink, prepare, connect, wait_phone, link, health, event):
        audio_ep = {"source": Endpoint("usb.src", None, "source", None, {}), "sink": Endpoint("usb.sink", None, "sink", None, {})}
        audio_native = {"source": node(10, "usb.src", "Audio/Source"), "sink": node(11, "usb.sink", "Audio/Sink")}
        prepare.return_value = (audio_ep, audio_native, None, None, None)
        wait_phone.return_value = {"downlink": node(20,"phone.down","Stream/Output/Audio"), "uplink": node(21,"phone.up","Stream/Input/Audio")}
        link.side_effect = [
            [{"output_node":"phone.down","output_port":"out","input_node":"usb.sink","input_port":"in","created":False}],
            [{"output_node":"usb.src","output_port":"out","input_node":"phone.up","input_port":"in","created":False}],
        ]
        health.return_value = {"phone.down":"running", "phone.up":"running", "usb.src":"running", "usb.sink":"running"}
        with tempfile.TemporaryDirectory() as td, patch("phone_bridge.bridge.state_path", return_value=Path(td)/"state.json"):
            result = start(pw_profile())
            self.assertEqual(result["mode"], "bluetooth-pipewire")
            self.assertFalse(result["double_sco_required"])
            connect.assert_called_once()  # only the phone; the endpoint is not Bluetooth
            set_source.assert_called_once_with("usb.src")
            set_sink.assert_called_once_with("usb.sink")

    @patch("phone_bridge.bridge.append_event")
    @patch("phone_bridge.bridge._disconnect_new_connections")
    @patch("phone_bridge.bridge._rollback_partial")
    @patch("phone_bridge.bridge.wait_phone_stream_nodes", side_effect=RuntimeError("no native phone stream"))
    @patch("phone_bridge.bridge.connect_profile", return_value={"controller":"hci0"})
    @patch("phone_bridge.bridge._prepare_audio_endpoint")
    @patch("phone_bridge.bridge.set_default_sink")
    @patch("phone_bridge.bridge.set_default_source")
    @patch("phone_bridge.bridge.device_info")
    @patch("phone_bridge.bridge.get_default_sink", return_value="old.sink")
    @patch("phone_bridge.bridge.get_default_source", return_value="old.source")
    @patch("phone_bridge.bridge.read_state", return_value=None)
    def test_start_rolls_back_on_missing_phone_stream(self, state, source, sink, device, set_source, set_sink, prepare, connect, wait, rollback, disconnect_new, event):
        device.side_effect = [dev("AA:BB:CC:DD:EE:FF"), dev("11:22:33:44:55:66")]
        audio_ep = {"source": Endpoint("hs.src", None, "source", None, {}), "sink": Endpoint("hs.sink", None, "sink", None, {})}
        audio_native = {"source": node(10, "hs.src", "Audio/Source"), "sink": node(11, "hs.sink", "Audio/Sink")}
        prepare.return_value = (audio_ep, audio_native, "hci0", "11:22:33:44:55:66", {"controller":"hci0"})
        with self.assertRaises(RuntimeError):
            start(bt_profile())
        rollback.assert_called_once()
        disconnect_new.assert_called_once()
