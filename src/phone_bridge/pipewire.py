from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import BackendError
from .util import mac_token, normalize_mac


@dataclass(slots=True)
class NativeNode:
    id: int
    name: str
    media_class: str | None
    state: str | None
    properties: dict[str, Any]


@dataclass(slots=True)
class NativePort:
    id: int
    node_id: int
    name: str
    direction: str
    channel: str | None
    monitor: bool


@dataclass(slots=True)
class NativeLink:
    id: int
    output_port_id: int
    input_port_id: int


@dataclass(slots=True)
class PipeWireGraph:
    nodes: list[NativeNode]
    ports: list[NativePort]
    links: list[NativeLink]

    @classmethod
    def from_payload(cls, payload: list[dict[str, Any]]) -> "PipeWireGraph":
        if not isinstance(payload, list):
            raise BackendError("Sortie pw-dump inattendue: tableau JSON attendu")
        nodes: list[NativeNode] = []
        ports: list[NativePort] = []
        links: list[NativeLink] = []
        for obj in payload:
            if not isinstance(obj, dict):
                continue
            try:
                object_id = int(obj.get("id"))
            except (TypeError, ValueError):
                continue
            info = obj.get("info") if isinstance(obj.get("info"), dict) else {}
            props = info.get("props") if isinstance(info.get("props"), dict) else {}
            object_type = str(obj.get("type", ""))
            if object_type.endswith(":Node"):
                nodes.append(NativeNode(
                    id=object_id,
                    name=str(props.get("node.name", "")),
                    media_class=props.get("media.class"),
                    state=str(info.get("state")) if info.get("state") is not None else None,
                    properties=dict(props),
                ))
            elif object_type.endswith(":Port"):
                try:
                    node_id = int(props.get("node.id"))
                except (TypeError, ValueError):
                    continue
                monitor = props.get("port.monitor", False)
                ports.append(NativePort(
                    id=object_id,
                    node_id=node_id,
                    name=str(props.get("port.name", "")),
                    direction=str(props.get("port.direction") or info.get("direction") or ""),
                    channel=props.get("audio.channel"),
                    monitor=monitor is True or str(monitor).lower() == "true",
                ))
            elif object_type.endswith(":Link"):
                try:
                    links.append(NativeLink(
                        id=object_id,
                        output_port_id=int(info.get("output-port-id")),
                        input_port_id=int(info.get("input-port-id")),
                    ))
                except (TypeError, ValueError):
                    continue
        return cls(nodes=nodes, ports=ports, links=links)

    def node_by_name(self, name: str) -> NativeNode | None:
        return next((node for node in self.nodes if node.name == name), None)

    def ports_for_node(self, node_id: int, direction: str) -> list[NativePort]:
        return [
            port for port in self.ports
            if port.node_id == node_id and port.direction == direction and not port.monitor
        ]

    def link_for_ports(self, output_port_id: int, input_port_id: int) -> NativeLink | None:
        return next((
            link for link in self.links
            if link.output_port_id == output_port_id and link.input_port_id == input_port_id
        ), None)


def _matches_mac(node: NativeNode, mac: str) -> bool:
    wanted = normalize_mac(mac)
    addresses = {
        str(node.properties.get(key, "")).upper()
        for key in ("api.bluez5.address", "bluez5.address", "device.address")
    }
    if wanted in addresses:
        return True
    return mac_token(wanted) in node.name.lower().replace("-", "_")


def phone_stream_nodes(mac: str, graph: PipeWireGraph) -> dict[str, NativeNode | None]:
    candidates = [node for node in graph.nodes if _matches_mac(node, mac)]
    downlink = next((
        node for node in candidates
        if node.properties.get("factory.name") == "api.bluez5.sco.source"
        and node.media_class == "Stream/Output/Audio"
    ), None)
    uplink = next((
        node for node in candidates
        if node.properties.get("factory.name") == "api.bluez5.sco.sink"
        and node.media_class == "Stream/Input/Audio"
    ), None)
    downlink = downlink or next((
        node for node in candidates
        if node.properties.get("factory.name") == "api.bluez5.sco.source"
    ), None)
    uplink = uplink or next((
        node for node in candidates
        if node.properties.get("factory.name") == "api.bluez5.sco.sink"
    ), None)
    return {"downlink": downlink, "uplink": uplink}


def bluetooth_audio_nodes(mac: str, graph: PipeWireGraph) -> dict[str, NativeNode | None]:
    candidates = [node for node in graph.nodes if _matches_mac(node, mac)]
    source = next((node for node in candidates if node.media_class == "Audio/Source"), None)
    sink = next((node for node in candidates if node.media_class == "Audio/Sink"), None)
    source = source or next((
        node for node in candidates
        if node.name.startswith("bluez_input.") and not str(node.media_class or "").startswith("Stream/")
    ), None)
    sink = sink or next((
        node for node in candidates
        if node.name.startswith("bluez_output.") and not str(node.media_class or "").startswith("Stream/")
    ), None)
    return {"source": source, "sink": sink}


def port_pairs(
    graph: PipeWireGraph,
    output_node: NativeNode,
    input_node: NativeNode,
) -> list[tuple[NativePort, NativePort]]:
    outputs = graph.ports_for_node(output_node.id, "out")
    inputs = graph.ports_for_node(input_node.id, "in")
    if not outputs or not inputs:
        raise BackendError(
            f"Ports PipeWire insuffisants pour {output_node.name} -> {input_node.name} "
            f"(out={len(outputs)}, in={len(inputs)})"
        )
    outputs_by_channel = {str(port.channel): port for port in outputs if port.channel}
    inputs_by_channel = {str(port.channel): port for port in inputs if port.channel}
    common = [channel for channel in outputs_by_channel if channel in inputs_by_channel]
    if common and len(common) == min(len(outputs), len(inputs)):
        return [(outputs_by_channel[channel], inputs_by_channel[channel]) for channel in common]
    if len(outputs) == 1:
        return [(outputs[0], port) for port in inputs]
    if len(inputs) == 1:
        return [(port, inputs[0]) for port in outputs]
    if len(outputs) == len(inputs):
        return list(zip(
            sorted(outputs, key=lambda port: port.name),
            sorted(inputs, key=lambda port: port.name),
        ))
    if common:
        return [(outputs_by_channel[channel], inputs_by_channel[channel]) for channel in common]
    raise BackendError(
        f"Impossible d'apparier les canaux {output_node.name} ({len(outputs)}) -> "
        f"{input_node.name} ({len(inputs)})"
    )


def link_entry_present(entry: dict[str, Any], graph: PipeWireGraph) -> bool:
    output_node = graph.node_by_name(str(entry.get("output_node", "")))
    input_node = graph.node_by_name(str(entry.get("input_node", "")))
    if not output_node or not input_node:
        return False
    output_port = next((
        port for port in graph.ports_for_node(output_node.id, "out")
        if port.name == entry.get("output_port")
    ), None)
    input_port = next((
        port for port in graph.ports_for_node(input_node.id, "in")
        if port.name == entry.get("input_port")
    ), None)
    return bool(
        output_port and input_port
        and graph.link_for_ports(output_port.id, input_port.id)
    )


def node_health(node_names: list[str], graph: PipeWireGraph) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for name in node_names:
        node = graph.node_by_name(name)
        result[name] = node.state if node else None
    return result
