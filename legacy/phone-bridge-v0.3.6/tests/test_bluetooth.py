import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

from phone_bridge.bluetooth import (
    HFP_AUDIO_GATEWAY_UUID, HFP_HANDSFREE_UUID, bluez_device_path, device_info, has_uuid
)


class BluetoothTests(unittest.TestCase):
    @patch("phone_bridge.bluetooth.run")
    def test_device_info_parses_hfp(self, run):
        run.return_value = CompletedProcess([], 0, stdout=f'''Device AA:BB:CC:DD:EE:FF\n\tName: Pixel\n\tAlias: Pixel\n\tPaired: yes\n\tTrusted: yes\n\tConnected: no\n\tUUID: Handsfree Audio Gateway ({HFP_AUDIO_GATEWAY_UUID})\n''', stderr="")
        d = device_info("AA:BB:CC:DD:EE:FF")
        self.assertTrue(d.paired)
        self.assertTrue(has_uuid(d, HFP_AUDIO_GATEWAY_UUID))

    @patch("phone_bridge.bluetooth.run")
    def test_bluez_path_deduplicates_children(self, run):
        run.return_value = CompletedProcess([], 0, stdout='''/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF\n/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF/service001\n''', stderr="")
        path, hci = bluez_device_path("AA:BB:CC:DD:EE:FF")
        self.assertEqual(path, "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF")
        self.assertEqual(hci, "hci0")
