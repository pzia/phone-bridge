import unittest
from unittest.mock import patch
from subprocess import CompletedProcess

from phone_bridge.pipewire_native import PipeWireGraph, ensure_node_link, phone_stream_nodes


PAYLOAD = [
    {"id":80,"type":"PipeWire:Interface:Node","info":{"state":"running","props":{"node.name":"bluez_input.02_00_00_00_00_01.0","media.class":"Stream/Output/Audio","factory.name":"api.bluez5.sco.source","api.bluez5.address":"02:00:00:00:00:01"}}},
    {"id":83,"type":"PipeWire:Interface:Node","info":{"state":"running","props":{"node.name":"bluez_output.02_00_00_00_00_01.1","media.class":"Stream/Input/Audio","factory.name":"api.bluez5.sco.sink","api.bluez5.address":"02:00:00:00:00:01"}}},
    {"id":90,"type":"PipeWire:Interface:Node","info":{"state":"running","props":{"node.name":"headset.sink","media.class":"Audio/Sink"}}},
    {"id":91,"type":"PipeWire:Interface:Node","info":{"state":"running","props":{"node.name":"headset.source","media.class":"Audio/Source"}}},
    {"id":100,"type":"PipeWire:Interface:Port","info":{"direction":"out","props":{"node.id":"80","port.name":"output_FL","port.direction":"out","audio.channel":"FL"}}},
    {"id":101,"type":"PipeWire:Interface:Port","info":{"direction":"in","props":{"node.id":"90","port.name":"playback_FL","port.direction":"in","audio.channel":"FL"}}},
    {"id":102,"type":"PipeWire:Interface:Port","info":{"direction":"out","props":{"node.id":"91","port.name":"capture_FL","port.direction":"out","audio.channel":"FL"}}},
    {"id":103,"type":"PipeWire:Interface:Port","info":{"direction":"in","props":{"node.id":"83","port.name":"input_FL","port.direction":"in","audio.channel":"FL"}}},
]


class NativeTests(unittest.TestCase):
    def test_phone_stream_roles(self):
        graph = PipeWireGraph.from_payload(PAYLOAD)
        nodes = phone_stream_nodes("02:00:00:00:00:01", graph)
        self.assertEqual(nodes["downlink"].name, "bluez_input.02_00_00_00_00_01.0")
        self.assertEqual(nodes["uplink"].name, "bluez_output.02_00_00_00_00_01.1")

    @patch("phone_bridge.pipewire_native.dump_graph")
    @patch("phone_bridge.pipewire_native.run")
    def test_ensure_native_link(self, run, dump):
        graph = PipeWireGraph.from_payload(PAYLOAD)
        dump.return_value = graph
        run.return_value = CompletedProcess([], 0, stdout="", stderr="")
        result = ensure_node_link("bluez_input.02_00_00_00_00_01.0", "headset.sink")
        self.assertTrue(result[0]["created"])
        self.assertIn("pw-link", run.call_args.args[0][0])
        self.assertIn("bluez_input.02_00_00_00_00_01.0:output_FL", run.call_args.args[0])

    def test_monitor_ports_ignored(self):
        payload = PAYLOAD + [
            {"id":104,"type":"PipeWire:Interface:Port","info":{"direction":"out","props":{"node.id":"90","port.name":"monitor_FL","port.direction":"out","port.monitor":"true"}}}
        ]
        graph = PipeWireGraph.from_payload(payload)
        self.assertEqual(graph.ports_for_node(90, "out"), [])
