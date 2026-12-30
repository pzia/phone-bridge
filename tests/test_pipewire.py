from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from phone_bridge.pipewire import (
    NativeLink,
    PipeWireGraph,
    bluetooth_audio_nodes,
    link_entry_present,
    phone_stream_nodes,
    port_pairs,
)


PAYLOAD = [
    {
        "type": "PipeWire:Node", "id": 1,
        "info": {"state": "running", "props": {
            "node.name": "bluez_input.02_00_00_00_00_01.0",
            "media.class": "Stream/Output/Audio",
            "factory.name": "api.bluez5.sco.source",
            "api.bluez5.address": "02:00:00:00:00:01",
        }},
    },
    {
        "type": "PipeWire:Node", "id": 2,
        "info": {"state": "running", "props": {
            "node.name": "bluez_output.02_00_00_00_00_01.1",
            "media.class": "Stream/Input/Audio",
            "factory.name": "api.bluez5.sco.sink",
            "api.bluez5.address": "02:00:00:00:00:01",
        }},
    },
    {
        "type": "PipeWire:Node", "id": 3,
        "info": {"state": "running", "props": {
            "node.name": "bluez_input.02_00_00_00_00_02.0",
            "media.class": "Audio/Source", "api.bluez5.address": "02:00:00:00:00:02",
        }},
    },
    {
        "type": "PipeWire:Node", "id": 4,
        "info": {"state": "running", "props": {
            "node.name": "bluez_output.02_00_00_00_00_02.0",
            "media.class": "Audio/Sink", "api.bluez5.address": "02:00:00:00:00:02",
        }},
    },
    *[
        {
            "type": "PipeWire:Port", "id": port_id,
            "info": {"props": {
                "node.id": node_id, "port.name": name,
                "port.direction": direction, "audio.channel": "MONO",
            }},
        }
        for port_id, node_id, name, direction in [
            (11, 1, "downlink", "out"), (12, 2, "uplink", "in"),
            (13, 3, "micro", "out"), (14, 4, "speaker", "in"),
        ]
    ],
]


class PipeWireTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph = PipeWireGraph.from_payload(PAYLOAD)

    def test_phone_roles_come_from_factory_and_media_class(self) -> None:
        nodes = phone_stream_nodes("02:00:00:00:00:01", self.graph)
        self.assertEqual(nodes["downlink"].name, "bluez_input.02_00_00_00_00_01.0")
        self.assertEqual(nodes["uplink"].name, "bluez_output.02_00_00_00_00_01.1")
        audio = bluetooth_audio_nodes("02:00:00:00:00:02", self.graph)
        self.assertEqual(audio["source"].name, "bluez_input.02_00_00_00_00_02.0")
        self.assertEqual(audio["sink"].name, "bluez_output.02_00_00_00_00_02.0")

    def test_ports_and_existing_link_are_resolved_by_name(self) -> None:
        output = self.graph.node_by_name("bluez_input.02_00_00_00_00_01.0")
        input_node = self.graph.node_by_name("bluez_output.02_00_00_00_00_02.0")
        pairs = port_pairs(self.graph, output, input_node)
        self.assertEqual(len(pairs), 1)
        self.graph.links.append(NativeLink(1, pairs[0][0].id, pairs[0][1].id))
        entry = {
            "output_node": output.name, "output_port": pairs[0][0].name,
            "input_node": input_node.name, "input_port": pairs[0][1].name,
        }
        self.assertTrue(link_entry_present(entry, self.graph))


if __name__ == "__main__":
    unittest.main()
