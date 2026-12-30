from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable

from .util import mac_token, normalize_mac, run

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(slots=True)
class NativeNode:
    id: int
    name: str
    description: str | None
    media_class: str | None
    state: str | None
    properties: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class NativePort:
    id: int
    node_id: int
    name: str
    direction: str
    alias: str | None
    channel: str | None
    monitor: bool
    properties: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class NativeLink:
    id: int
    output_node_id: int
    output_port_id: int
    input_node_id: int
    input_port_id: int
    state: str | None
    properties: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PipeWireGraph:
    nodes: list[NativeNode]
    ports: list[NativePort]
    links: list[NativeLink]

    @classmethod
    # AMBIENT LEGACY : Reconstruit nœuds, ports et liens depuis pw-dump ; identifiants volatils valables seulement dans le snapshot.
    def from_payload(cls, payload: list[dict[str, Any]]) -> "PipeWireGraph":
        nodes: list[NativeNode] = []
        ports: list[NativePort] = []
        links: list[NativeLink] = []
        for obj in payload:
            if not isinstance(obj, dict):
                continue
            obj_type = str(obj.get("type", ""))
            try:
                obj_id = int(obj.get("id"))
            except (TypeError, ValueError):
                continue
            info = obj.get("info") if isinstance(obj.get("info"), dict) else {}
            props = info.get("props") if isinstance(info.get("props"), dict) else {}
            if obj_type.endswith(":Node"):
                nodes.append(NativeNode(
                    id=obj_id,
                    name=str(props.get("node.name", "")),
                    description=props.get("node.description") or props.get("media.name"),
                    media_class=props.get("media.class"),
                    state=str(info.get("state")) if info.get("state") is not None else None,
                    properties=dict(props),
                ))
            elif obj_type.endswith(":Port"):
                node_raw = props.get("node.id")
                try:
                    node_id = int(node_raw)
                except (TypeError, ValueError):
                    continue
                direction = str(props.get("port.direction") or info.get("direction") or "")
                monitor_raw = props.get("port.monitor", False)
                monitor = monitor_raw is True or str(monitor_raw).lower() == "true"
                ports.append(NativePort(
                    id=obj_id,
                    node_id=node_id,
                    name=str(props.get("port.name", "")),
                    direction=direction,
                    alias=props.get("port.alias"),
                    channel=props.get("audio.channel"),
                    monitor=monitor,
                    properties=dict(props),
                ))
            elif obj_type.endswith(":Link"):
                try:
                    links.append(NativeLink(
                        id=obj_id,
                        output_node_id=int(info.get("output-node-id")),
                        output_port_id=int(info.get("output-port-id")),
                        input_node_id=int(info.get("input-node-id")),
                        input_port_id=int(info.get("input-port-id")),
                        state=str(info.get("state")) if info.get("state") is not None else None,
                        properties=dict(props),
                    ))
                except (TypeError, ValueError):
                    continue
        return cls(nodes=nodes, ports=ports, links=links)

    def node_by_name(self, name: str) -> NativeNode | None:
        return next((node for node in self.nodes if node.name == name), None)

    def ports_for_node(self, node_id: int, direction: str) -> list[NativePort]:
        return [p for p in self.ports if p.node_id == node_id and p.direction == direction and not p.monitor]

    def link_for_ports(self, output_port_id: int, input_port_id: int) -> NativeLink | None:
        return next((link for link in self.links if link.output_port_id == output_port_id and link.input_port_id == input_port_id), None)


def dump_graph() -> PipeWireGraph:
    proc = run(["pw-dump"], timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"pw-dump a échoué: {proc.stderr.strip()}")
    text = _ANSI_RE.sub("", proc.stdout)
    try:
        payload = json.loads(text or "[]")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Sortie pw-dump JSON invalide: {exc}") from exc
    if not isinstance(payload, list):
        raise RuntimeError("Sortie pw-dump inattendue: tableau JSON attendu")
    return PipeWireGraph.from_payload(payload)


def _node_matches_mac(node: NativeNode, mac: str) -> bool:
    wanted = normalize_mac(mac)
    raw = str(node.properties.get("api.bluez5.address", "")).upper()
    if raw == wanted:
        return True
    return mac_token(wanted) in node.name.lower().replace("-", "_")


# AMBIENT LEGACY : Reconnaît factory SCO + media.class ; Stream/Output est le downlink, Stream/Input l'uplink.
def phone_stream_nodes(mac: str, graph: PipeWireGraph | None = None) -> dict[str, NativeNode | None]:
    graph = graph or dump_graph()
    candidates = [n for n in graph.nodes if _node_matches_mac(n, mac)]
    downlink = next((n for n in candidates if n.properties.get("factory.name") == "api.bluez5.sco.source" and n.media_class == "Stream/Output/Audio"), None)
    uplink = next((n for n in candidates if n.properties.get("factory.name") == "api.bluez5.sco.sink" and n.media_class == "Stream/Input/Audio"), None)
    # Fallback for older PipeWire naming while preserving role semantics.
    downlink = downlink or next((n for n in candidates if n.properties.get("factory.name") == "api.bluez5.sco.source"), None)
    uplink = uplink or next((n for n in candidates if n.properties.get("factory.name") == "api.bluez5.sco.sink"), None)
    return {"downlink": downlink, "uplink": uplink}


# AMBIENT LEGACY : Le casque classique expose Audio/Source et Audio/Sink, distincts des streams du téléphone.
def bluetooth_audio_nodes(mac: str, graph: PipeWireGraph | None = None) -> dict[str, NativeNode | None]:
    graph = graph or dump_graph()
    candidates = [n for n in graph.nodes if _node_matches_mac(n, mac)]
    source = next((n for n in candidates if n.media_class == "Audio/Source"), None)
    sink = next((n for n in candidates if n.media_class == "Audio/Sink"), None)
    # Node names remain useful as a fallback with older policy versions.
    source = source or next((n for n in candidates if n.name.startswith("bluez_input.") and not str(n.media_class or "").startswith("Stream/")), None)
    sink = sink or next((n for n in candidates if n.name.startswith("bluez_output.") and not str(n.media_class or "").startswith("Stream/")), None)
    return {"source": source, "sink": sink}


# AMBIENT LEGACY : Attente bornée du couple natif, avec réactivation optionnelle du profil audio-gateway.
def wait_phone_stream_nodes(mac: str, timeout_seconds: float, *, keep_profile: Callable[[], Any] | None = None) -> dict[str, NativeNode]:
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, NativeNode | None] = {"downlink": None, "uplink": None}
    while time.monotonic() < deadline:
        if keep_profile is not None:
            try:
                keep_profile()
            except Exception:
                pass
        last = phone_stream_nodes(mac)
        if last["downlink"] and last["uplink"]:
            return {"downlink": last["downlink"], "uplink": last["uplink"]}  # type: ignore[return-value]
        time.sleep(0.25)
    raise RuntimeError(
        f"Streams HFP natifs du téléphone {normalize_mac(mac)} introuvables après {timeout_seconds:g}s "
        f"(downlink={bool(last['downlink'])}, uplink={bool(last['uplink'])}). "
        "Vérifier qu'un appel est actif et que le profil HFP Audio Gateway est sélectionné."
    )


def wait_bluetooth_audio_nodes(mac: str, timeout_seconds: float) -> dict[str, NativeNode]:
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, NativeNode | None] = {"source": None, "sink": None}
    while time.monotonic() < deadline:
        last = bluetooth_audio_nodes(mac)
        if last["source"] and last["sink"]:
            return {"source": last["source"], "sink": last["sink"]}  # type: ignore[return-value]
        time.sleep(0.25)
    raise RuntimeError(
        f"Nœuds audio PipeWire natifs introuvables pour {normalize_mac(mac)} après {timeout_seconds:g}s "
        f"(source={bool(last['source'])}, sink={bool(last['sink'])})"
    )


def wait_named_audio_nodes(source_name: str, sink_name: str, timeout_seconds: float) -> dict[str, NativeNode]:
    deadline = time.monotonic() + timeout_seconds
    source = sink = None
    while time.monotonic() < deadline:
        graph = dump_graph()
        source = graph.node_by_name(source_name)
        sink = graph.node_by_name(sink_name)
        if source and sink:
            return {"source": source, "sink": sink}
        time.sleep(0.25)
    raise RuntimeError(
        f"Nœuds PipeWire natifs introuvables après {timeout_seconds:g}s "
        f"(input={source_name!r}:{bool(source)}, output={sink_name!r}:{bool(sink)})"
    )


# AMBIENT LEGACY : Apparie par canal, mono vers plusieurs ports si besoin, puis par noms à cardinalité égale ; refuse les cas ambigus restants.
def _port_pairs(graph: PipeWireGraph, output_node: NativeNode, input_node: NativeNode) -> list[tuple[NativePort, NativePort]]:
    outs = graph.ports_for_node(output_node.id, "out")
    ins = graph.ports_for_node(input_node.id, "in")
    if not outs or not ins:
        raise RuntimeError(
            f"Ports PipeWire insuffisants pour {output_node.name} -> {input_node.name} "
            f"(out={len(outs)}, in={len(ins)})"
        )

    by_out_channel = {str(p.channel): p for p in outs if p.channel}
    by_in_channel = {str(p.channel): p for p in ins if p.channel}
    common = [ch for ch in by_out_channel if ch in by_in_channel]
    if common:
        pairs = [(by_out_channel[ch], by_in_channel[ch]) for ch in common]
        # If all channels could be matched, that is the cleanest mapping.
        if len(pairs) == min(len(outs), len(ins)):
            return pairs
    if len(outs) == 1:
        return [(outs[0], port) for port in ins]
    if len(ins) == 1:
        return [(port, ins[0]) for port in outs]
    if len(outs) == len(ins):
        return list(zip(sorted(outs, key=lambda p: p.name), sorted(ins, key=lambda p: p.name)))
    # Keep common channel matches if available; otherwise fail instead of guessing a lossy map.
    if common:
        return [(by_out_channel[ch], by_in_channel[ch]) for ch in common]
    raise RuntimeError(
        f"Impossible d'apparier automatiquement les canaux {output_node.name} ({len(outs)}) -> {input_node.name} ({len(ins)})"
    )


def _spec(node: NativeNode, port: NativePort) -> str:
    return f"{node.name}:{port.name}"


# AMBIENT LEGACY : Réutilise les liens existants (created=false) ; pw-link -L crée les manquants et vérifie une éventuelle course avec WirePlumber.
def ensure_node_link(output_node_name: str, input_node_name: str) -> list[dict[str, Any]]:
    graph = dump_graph()
    output_node = graph.node_by_name(output_node_name)
    input_node = graph.node_by_name(input_node_name)
    if not output_node or not input_node:
        raise RuntimeError(f"Nœud PipeWire absent pour le lien {output_node_name} -> {input_node_name}")
    pairs = _port_pairs(graph, output_node, input_node)
    result: list[dict[str, Any]] = []
    for output_port, input_port in pairs:
        existing = graph.link_for_ports(output_port.id, input_port.id)
        created = False
        if existing is None:
            out_spec = _spec(output_node, output_port)
            in_spec = _spec(input_node, input_port)
            proc = run(["pw-link", "-L", out_spec, in_spec], timeout=10)
            if proc.returncode != 0:
                # A policy manager may have raced us and created the same link; verify before failing.
                verify = dump_graph()
                out_now = verify.node_by_name(output_node_name)
                in_now = verify.node_by_name(input_node_name)
                if not out_now or not in_now:
                    raise RuntimeError(f"Nœud disparu pendant pw-link: {output_node_name} -> {input_node_name}")
                out_port_now = next((p for p in verify.ports_for_node(out_now.id, "out") if p.name == output_port.name), None)
                in_port_now = next((p for p in verify.ports_for_node(in_now.id, "in") if p.name == input_port.name), None)
                if not out_port_now or not in_port_now or not verify.link_for_ports(out_port_now.id, in_port_now.id):
                    raise RuntimeError(f"pw-link a échoué pour {out_spec} -> {in_spec}: {proc.stderr.strip()}")
            else:
                created = True
        result.append({
            "output_node": output_node.name,
            "output_port": output_port.name,
            "input_node": input_node.name,
            "input_port": input_port.name,
            "created": created,
        })
    return result


# AMBIENT LEGACY : Résout les noms de nœuds/ports dans le graphe courant, pas les anciens IDs numériques.
def link_entry_present(entry: dict[str, Any], graph: PipeWireGraph | None = None) -> bool:
    graph = graph or dump_graph()
    out_node = graph.node_by_name(str(entry.get("output_node", "")))
    in_node = graph.node_by_name(str(entry.get("input_node", "")))
    if not out_node or not in_node:
        return False
    out_port = next((p for p in graph.ports_for_node(out_node.id, "out") if p.name == entry.get("output_port")), None)
    in_port = next((p for p in graph.ports_for_node(in_node.id, "in") if p.name == entry.get("input_port")), None)
    return bool(out_port and in_port and graph.link_for_ports(out_port.id, in_port.id))


# AMBIENT LEGACY : Garde de propriété : ne retire pas les liens préexistants attribués au session manager.
def disconnect_link_entry(entry: dict[str, Any]) -> bool:
    if not entry.get("created"):
        return False
    out_spec = f"{entry['output_node']}:{entry['output_port']}"
    in_spec = f"{entry['input_node']}:{entry['input_port']}"
    proc = run(["pw-link", "-d", out_spec, in_spec], timeout=10)
    return proc.returncode == 0


def node_health(node_names: list[str]) -> dict[str, str | None]:
    graph = dump_graph()
    return {name: (graph.node_by_name(name).state if graph.node_by_name(name) else None) for name in node_names}
