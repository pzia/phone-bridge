from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Callable

from .config import BridgeProfile
from .errors import BackendError
from .paths import state_path
from .pipewire import (
    NativeNode,
    PipeWireGraph,
    bluetooth_audio_nodes,
    link_entry_present,
    node_health,
    phone_stream_nodes,
    port_pairs,
)
from .state import clear_state, load_state, save_state
from .util import mac_token, now_iso, normalize_mac

HFP_HANDSFREE_UUID = "0000111e-0000-1000-8000-00805f9b34fb"
HFP_AUDIO_GATEWAY_UUID = "0000111f-0000-1000-8000-00805f9b34fb"
REQUIRED_TOOLS = ("bluetoothctl", "busctl", "pactl", "pw-dump", "pw-link")
OPTIONAL_TOOLS = ("wpctl", "btmon", "btmgmt", "lsusb", "lspci")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class SystemBackend:
    name = "real"

    def __init__(
        self,
        runner: Callable[..., Any] | None = None,
        which: Callable[[str], str | None] | None = None,
    ) -> None:
        self._runner = runner or subprocess.run
        self._which = which or shutil.which

    def _run(self, command: list[str], *, timeout: float = 15, check: bool = True):
        try:
            process = self._runner(command, text=True, capture_output=True, timeout=timeout)
        except FileNotFoundError as exc:
            raise BackendError(f"Outil absent: {command[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BackendError(f"Commande expirée: {' '.join(command)}") from exc
        except OSError as exc:
            raise BackendError(f"Impossible d'exécuter {command[0]}: {exc}") from exc
        if check and process.returncode != 0:
            detail = (process.stderr or process.stdout or "échec inconnu").strip()
            raise BackendError(f"{' '.join(command)} a échoué: {detail}")
        return process

    def require_tools(self) -> None:
        missing = [tool for tool in REQUIRED_TOOLS if not self._which(tool)]
        if missing:
            raise BackendError(
                "Outils Ubuntu requis absents: " + ", ".join(missing)
                + ". Installer bluez, pipewire, pipewire-pulse et pulseaudio-utils; "
                "aucune modification système n'a été effectuée."
            )

    def _device_info(self, mac: str) -> dict[str, Any]:
        mac = normalize_mac(mac)
        process = self._run(["bluetoothctl", "info", mac], check=False)
        if process.returncode != 0 or not process.stdout.strip():
            detail = (process.stderr or process.stdout).strip()
            raise BackendError(f"Périphérique Bluetooth {mac} inconnu ou indisponible: {detail}")
        properties: dict[str, str] = {}
        uuids: list[str] = []
        for raw in process.stdout.splitlines():
            line = raw.strip()
            if line.startswith("UUID:"):
                match = re.search(r"\(([0-9a-fA-F-]{36})\)", line)
                if match:
                    uuids.append(match.group(1).lower())
            elif ":" in line:
                key, value = line.split(":", 1)
                properties[key.strip()] = value.strip()
        return {
            "mac": mac,
            "name": properties.get("Name"),
            "alias": properties.get("Alias"),
            "paired": properties.get("Paired", "no").lower() == "yes",
            "trusted": properties.get("Trusted", "no").lower() == "yes",
            "connected": properties.get("Connected", "no").lower() == "yes",
            "uuids": sorted(set(uuids)),
        }

    def _bluez_path(self, mac: str, controller: str) -> tuple[str, str]:
        token = "dev_" + normalize_mac(mac).replace(":", "_")
        process = self._run(["busctl", "--system", "tree", "org.bluez", "--no-pager"])
        pattern = r"(/org/bluez/(hci\d+)/" + re.escape(token) + r")"
        paths = sorted(set(re.findall(pattern, process.stdout, flags=re.IGNORECASE)))
        if controller != "auto":
            paths = [item for item in paths if item[1].lower() == controller.lower()]
        if not paths:
            raise BackendError(f"Objet BlueZ introuvable pour {mac} ({controller})")
        if len(paths) > 1:
            raise BackendError(
                f"{mac} est présent sur plusieurs contrôleurs; préciser controller=hciN"
            )
        return paths[0][0], paths[0][1]

    def _connect_profile(self, mac: str, uuid: str, controller: str) -> dict[str, str]:
        path, hci = self._bluez_path(mac, controller)
        process = self._run([
            "busctl", "--system", "call", "org.bluez", path,
            "org.bluez.Device1", "ConnectProfile", "s", uuid,
        ], timeout=25, check=False)
        message = (process.stderr or process.stdout).strip()
        if process.returncode != 0:
            lowered = message.lower()
            if not any(token in lowered for token in ("already", "inprogress", "in progress")):
                raise BackendError(f"ConnectProfile {mac} {uuid} a échoué: {message}")
        return {"mac": normalize_mac(mac), "controller": hci, "uuid": uuid, "object_path": path}

    def _disconnect_profile(self, mac: str, uuid: str, controller: str) -> None:
        path, _ = self._bluez_path(mac, controller)
        self._run([
            "busctl", "--system", "call", "org.bluez", path,
            "org.bluez.Device1", "DisconnectProfile", "s", uuid,
        ], timeout=20)

    def _pactl_json(self, kind: str) -> list[dict[str, Any]]:
        process = self._run(["pactl", "-f", "json", "list", kind])
        try:
            payload = json.loads(process.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise BackendError(f"Sortie pactl list {kind} JSON invalide: {exc}") from exc
        if not isinstance(payload, list):
            raise BackendError(f"Sortie pactl list {kind} inattendue")
        return [item for item in payload if isinstance(item, dict)]

    def _endpoints(self) -> dict[str, list[dict[str, Any]]]:
        sources = [
            item for item in self._pactl_json("sources")
            if not str(item.get("name", "")).endswith(".monitor")
        ]
        return {"sources": sources, "sinks": self._pactl_json("sinks")}

    @staticmethod
    def _endpoint_matches(item: dict[str, Any], token: str) -> bool:
        normalized = json.dumps(item, ensure_ascii=False).lower().replace(":", "_").replace("-", "_")
        return token in normalized

    def _default(self, kind: str) -> str | None:
        command = "get-default-source" if kind == "source" else "get-default-sink"
        process = self._run(["pactl", command], check=False)
        if process.returncode != 0 or not process.stdout.strip():
            return None
        return process.stdout.strip()

    def _set_default(self, kind: str, name: str) -> None:
        command = "set-default-source" if kind == "source" else "set-default-sink"
        self._run(["pactl", command, name])

    def _graph(self) -> PipeWireGraph:
        process = self._run(["pw-dump"])
        text = ANSI_RE.sub("", process.stdout)
        try:
            payload = json.loads(text or "[]")
        except json.JSONDecodeError as exc:
            raise BackendError(f"Sortie pw-dump JSON invalide: {exc}") from exc
        return PipeWireGraph.from_payload(payload)

    @staticmethod
    def _has_uuid(device: dict[str, Any], uuid: str) -> bool:
        return uuid.lower() in {item.lower() for item in device.get("uuids", [])}

    def _profile_candidates(self, card: dict[str, Any], prefer_wideband: bool, role: str) -> list[str]:
        raw_profiles = card.get("profiles") or []
        if isinstance(raw_profiles, dict):
            profiles = [
                {"name": name, **(value if isinstance(value, dict) else {})}
                for name, value in raw_profiles.items()
            ]
        else:
            profiles = raw_profiles
        candidates: list[tuple[int, str]] = []
        for profile in profiles if isinstance(profiles, list) else []:
            if not isinstance(profile, dict):
                continue
            name = str(profile.get("name", ""))
            description = str(profile.get("description", ""))
            available = str(profile.get("available", "yes")).lower()
            text = (name + " " + description).lower()
            if available in {"no", "false", "0"} or not name:
                continue
            if role == "phone":
                if not any(term in text for term in ("audio-gateway", "audio gateway", "hfp ag", "hsp/hfp ag")):
                    continue
            else:
                if not any(term in text for term in ("headset-head-unit", "handsfree-head-unit", "head unit", "handsfree", "hfp")):
                    continue
                if "audio-gateway" in text or "audio gateway" in text:
                    continue
            score = 10
            if "msbc" in text or "wideband" in text:
                score += 20 if prefer_wideband else 0
            if "cvsd" in text:
                score += 5
            candidates.append((score, name))
        return [name for _, name in sorted(candidates, reverse=True)]

    def _ensure_hfp_profile(self, mac: str, *, prefer_wideband: bool, role: str) -> dict[str, Any]:
        token = mac_token(mac)
        cards = self._pactl_json("cards")
        matching = [card for card in cards if self._endpoint_matches(card, token)]
        if not matching:
            return {"changed": False, "reason": "card_not_visible"}
        card = matching[0]
        card_name = str(card.get("name", ""))
        active = card.get("active_profile")
        active_name = active.get("name") if isinstance(active, dict) else str(active or "")
        active_text = active_name.lower()
        if role == "phone":
            already = "audio-gateway" in active_text or "audio gateway" in active_text
        else:
            already = any(term in active_text for term in ("headset-head-unit", "handsfree-head-unit"))
        if already:
            return {"changed": False, "card": card_name, "profile": active_name, "reason": "already_hfp"}
        candidates = self._profile_candidates(card, prefer_wideband, role)
        if not candidates:
            return {"changed": False, "card": card_name, "reason": "no_available_hfp_profile", "role": role}
        chosen = candidates[0]
        self._run(["pactl", "set-card-profile", card_name, chosen])
        return {"changed": True, "card": card_name, "profile": chosen, "reason": "profile_selected"}

    def _inspect(self, profile: BridgeProfile) -> tuple[dict[str, Any], dict[str, Any]]:
        warnings: list[str] = []
        phone_info: dict[str, Any] = {"paired": False, "trusted": False, "connected": False, "uuids": []}
        audio_info: dict[str, Any] | None = None
        phone_path = phone_hci = audio_path = audio_hci = None
        graph: PipeWireGraph | None = None
        phone_nodes: dict[str, NativeNode | None] = {"downlink": None, "uplink": None}
        audio_nodes: dict[str, NativeNode | None] = {"source": None, "sink": None}
        pulse: dict[str, list[dict[str, Any]]] = {"sources": [], "sinks": []}
        try:
            phone_info = self._device_info(profile.phone.device)
            phone_path, phone_hci = self._bluez_path(profile.phone.device, profile.phone.controller)
        except BackendError as exc:
            warnings.append(f"Téléphone: {exc}")
        if not phone_info.get("paired"):
            warnings.append("Le téléphone n'est pas appairé au PC")
        if not self._has_uuid(phone_info, HFP_AUDIO_GATEWAY_UUID):
            warnings.append("Le téléphone n'annonce pas le service HFP Audio Gateway 0x111F")
        try:
            graph = self._graph()
            phone_nodes = phone_stream_nodes(profile.phone.device, graph)
        except BackendError as exc:
            warnings.append(f"PipeWire: {exc}")
        try:
            pulse = self._endpoints()
        except BackendError as exc:
            warnings.append(f"Endpoints Pulse: {exc}")
        if profile.audio.type == "bluetooth":
            audio_info = {"paired": False, "trusted": False, "connected": False, "uuids": []}
            try:
                audio_info = self._device_info(str(profile.audio.device))
                audio_path, audio_hci = self._bluez_path(str(profile.audio.device), profile.audio.controller)
            except BackendError as exc:
                warnings.append(f"Endpoint audio Bluetooth: {exc}")
            if not audio_info.get("paired"):
                warnings.append("Le casque Bluetooth n'est pas appairé au PC")
            if not self._has_uuid(audio_info, HFP_HANDSFREE_UUID):
                warnings.append("Le casque n'annonce pas le service HFP Hands-Free 0x111E")
            if graph is not None:
                audio_nodes = bluetooth_audio_nodes(str(profile.audio.device), graph)
            token = mac_token(str(profile.audio.device))
            pulse = {
                "sources": [item for item in pulse["sources"] if self._endpoint_matches(item, token)],
                "sinks": [item for item in pulse["sinks"] if self._endpoint_matches(item, token)],
            }
        else:
            if graph is not None:
                audio_nodes = {
                    "source": graph.node_by_name(str(profile.audio.input)),
                    "sink": graph.node_by_name(str(profile.audio.output)),
                }
            pulse = {
                "sources": [item for item in pulse["sources"] if item.get("name") == profile.audio.input],
                "sinks": [item for item in pulse["sinks"] if item.get("name") == profile.audio.output],
            }
        phone_ok = bool(
            phone_info.get("paired") and phone_path
            and phone_nodes["downlink"] and phone_nodes["uplink"]
        )
        if profile.audio.type == "bluetooth":
            audio_ok = bool(
                audio_info and audio_info.get("paired") and audio_path
                and audio_nodes["source"] and audio_nodes["sink"]
                and pulse["sources"] and pulse["sinks"]
            )
        else:
            audio_ok = bool(
                audio_nodes["source"] and audio_nodes["sink"]
                and (not profile.set_audio_defaults or (pulse["sources"] and pulse["sinks"]))
            )
        if not phone_nodes["downlink"] or not phone_nodes["uplink"]:
            warnings.append("Les streams natifs SCO du téléphone sont absents; un appel HFP actif est requis")
        if profile.audio.type == "bluetooth" and (not audio_nodes["source"] or not audio_nodes["sink"]):
            warnings.append("Les nœuds audio natifs du casque sont absents")
        if profile.audio.type == "pipewire" and (not audio_nodes["source"] or not audio_nodes["sink"]):
            warnings.append("Les nœuds PipeWire nommés sont absents")
        report = {
            "ok": bool(phone_ok and audio_ok),
            "ok_for_live_attempt": bool(phone_ok and audio_ok),
            "backend": "real",
            "profile": profile.as_dict(),
            "mode": profile.mode,
            "phone": {
                **phone_info,
                "object_path": phone_path,
                "controller": phone_hci,
                "hfp_audio_gateway_advertised": self._has_uuid(phone_info, HFP_AUDIO_GATEWAY_UUID),
                "native_downlink": phone_nodes["downlink"].name if phone_nodes["downlink"] else None,
                "native_uplink": phone_nodes["uplink"].name if phone_nodes["uplink"] else None,
            },
            "audio": {
                "type": profile.audio.type,
                **(audio_info or {}),
                "object_path": audio_path,
                "controller": audio_hci,
                "input": profile.audio.input,
                "output": profile.audio.output,
                "native_source": audio_nodes["source"].name if audio_nodes["source"] else None,
                "native_sink": audio_nodes["sink"].name if audio_nodes["sink"] else None,
                "visible_sources": [item.get("name") for item in pulse["sources"]],
                "visible_sinks": [item.get("name") for item in pulse["sinks"]],
            },
            "double_sco_required": profile.audio.type == "bluetooth",
            "same_controller": bool(phone_hci and audio_hci and phone_hci == audio_hci),
            "warnings": warnings,
            "note": "Un appel HFP actif et les ressources PipeWire doivent déjà être visibles; aucune capacité double SCO n'est déduite du matériel.",
        }
        context = {
            "graph": graph,
            "phone_nodes": phone_nodes,
            "audio_nodes": audio_nodes,
            "pulse": pulse,
            "phone_info": phone_info,
            "audio_info": audio_info,
        }
        return report, context

    def probe(self, profile: BridgeProfile) -> dict[str, Any]:
        self.require_tools()
        report, _ = self._inspect(profile)
        return report

    def _wait_resources(
        self,
        profile: BridgeProfile,
    ) -> tuple[PipeWireGraph, dict[str, NativeNode], dict[str, NativeNode]]:
        deadline = time.monotonic() + profile.connect_timeout_seconds
        while True:
            graph = self._graph()
            phone = phone_stream_nodes(profile.phone.device, graph)
            if profile.audio.type == "bluetooth":
                audio = bluetooth_audio_nodes(str(profile.audio.device), graph)
            else:
                audio = {
                    "source": graph.node_by_name(str(profile.audio.input)),
                    "sink": graph.node_by_name(str(profile.audio.output)),
                }
            if all(phone.values()) and all(audio.values()):
                return graph, phone, audio
            if time.monotonic() >= deadline:
                raise BackendError(
                    "Ressources PipeWire toujours absentes après connexion HFP; "
                    "vérifier l'appel actif, les profils et les noms configurés"
                )
            time.sleep(0.2)

    def _ensure_link(
        self,
        output_node: NativeNode,
        input_node: NativeNode,
        created_links: list[dict[str, Any]],
    ) -> None:
        graph = self._graph()
        output_now = graph.node_by_name(output_node.name)
        input_now = graph.node_by_name(input_node.name)
        if not output_now or not input_now:
            raise BackendError(f"Nœud PipeWire absent pour {output_node.name} -> {input_node.name}")
        for output_port, input_port in port_pairs(graph, output_now, input_now):
            entry = {
                "output_node": output_now.name,
                "output_port": output_port.name,
                "input_node": input_now.name,
                "input_port": input_port.name,
                "created": False,
            }
            if graph.link_for_ports(output_port.id, input_port.id) is None:
                output_spec = f"{output_now.name}:{output_port.name}"
                input_spec = f"{input_now.name}:{input_port.name}"
                process = self._run(["pw-link", "-L", output_spec, input_spec], check=False)
                if process.returncode != 0:
                    verified = self._graph()
                    out_node = verified.node_by_name(output_now.name)
                    in_node = verified.node_by_name(input_now.name)
                    out_port = next((
                        port for port in verified.ports_for_node(out_node.id, "out")
                        if port.name == output_port.name
                    ), None) if out_node else None
                    in_port = next((
                        port for port in verified.ports_for_node(in_node.id, "in")
                        if port.name == input_port.name
                    ), None) if in_node else None
                    if not out_port or not in_port or not verified.link_for_ports(out_port.id, in_port.id):
                        detail = (process.stderr or process.stdout).strip()
                        raise BackendError(f"pw-link a échoué pour {output_spec} -> {input_spec}: {detail}")
                else:
                    entry["created"] = True
            created_links.append(entry)

    def _disconnect_link(self, entry: dict[str, Any]) -> bool:
        if not entry.get("created"):
            return False
        output_spec = f"{entry['output_node']}:{entry['output_port']}"
        input_spec = f"{entry['input_node']}:{entry['input_port']}"
        process = self._run(["pw-link", "-d", output_spec, input_spec], check=False)
        if process.returncode != 0:
            detail = (process.stderr or process.stdout).strip()
            raise BackendError(f"Impossible de retirer le lien {output_spec} -> {input_spec}: {detail}")
        return True

    @staticmethod
    def _node_names(phone: dict[str, NativeNode], audio: dict[str, NativeNode]) -> list[str]:
        return [phone["downlink"].name, phone["uplink"].name, audio["source"].name, audio["sink"].name]

    def start(self, profile: BridgeProfile, *, force: bool = False) -> dict[str, Any]:
        self.require_tools()
        current = load_state()
        if current and current.get("backend") != "real":
            raise BackendError("L'état courant appartient à un autre backend; refuser de le remplacer")
        if current and current.get("active"):
            if current.get("profile") == profile.name and self.status().get("active"):
                return {"ok": True, "already_active": True, **self.status()}
            if not force:
                raise BackendError(
                    f"Un bridge réel est déjà actif ({current.get('profile')}). Utiliser stop ou start --force."
                )
            self.stop(disconnect=False)
        report, context = self._inspect(profile)
        if not report["ok_for_live_attempt"]:
            details = "; ".join(report["warnings"]) or "ressources matérielles ou logicielles indisponibles"
            raise BackendError(f"Préconditions réelles non satisfaites; aucune modification système: {details}")
        previous_source = self._default("source")
        previous_sink = self._default("sink")
        phone_was_connected = bool(context["phone_info"].get("connected"))
        audio_was_connected = bool((context["audio_info"] or {}).get("connected"))
        created_links: list[dict[str, Any]] = []
        defaults_changed = False
        phone_connected_new = False
        audio_connected_new = False
        try:
            if profile.audio.type == "bluetooth":
                if not audio_was_connected:
                    self._connect_profile(str(profile.audio.device), HFP_HANDSFREE_UUID, profile.audio.controller)
                    audio_connected_new = True
                self._ensure_hfp_profile(
                    str(profile.audio.device), prefer_wideband=profile.prefer_wideband, role="headset"
                )
            if profile.set_audio_defaults:
                pulse = context["pulse"]
                self._set_default("source", str(pulse["sources"][0]["name"]))
                self._set_default("sink", str(pulse["sinks"][0]["name"]))
                defaults_changed = True
            if not phone_was_connected:
                self._connect_profile(profile.phone.device, HFP_AUDIO_GATEWAY_UUID, profile.phone.controller)
                phone_connected_new = True
            self._ensure_hfp_profile(
                profile.phone.device, prefer_wideband=profile.prefer_wideband, role="phone"
            )
            graph, phone_nodes, audio_nodes = self._wait_resources(profile)
            self._ensure_link(phone_nodes["downlink"], audio_nodes["sink"], created_links)
            self._ensure_link(audio_nodes["source"], phone_nodes["uplink"], created_links)
            health = node_health(self._node_names(phone_nodes, audio_nodes), graph)
            errors = {name: state for name, state in health.items() if state in {None, "error"}}
            if errors:
                raise BackendError(f"Nœuds PipeWire en erreur ou disparus: {errors}")
            state = {
                "version": 1,
                "backend": "real",
                "active": True,
                "profile": profile.name,
                "mode": profile.mode,
                "routing_backend": "pipewire-native",
                "started_at": now_iso(),
                "phone": profile.phone.device,
                "phone_controller": profile.phone.controller,
                "phone_connected_before": phone_was_connected,
                "audio_type": profile.audio.type,
                "audio_device": profile.audio.device,
                "audio_controller": profile.audio.controller,
                "audio_connected_before": audio_was_connected,
                "previous_default_source": previous_source,
                "previous_default_sink": previous_sink,
                "restore_defaults": profile.restore_defaults,
                "disconnect_on_stop": profile.disconnect_on_stop,
                "phone_downlink_node": phone_nodes["downlink"].name,
                "phone_uplink_node": phone_nodes["uplink"].name,
                "audio_source": audio_nodes["source"].name,
                "audio_sink": audio_nodes["sink"].name,
                "links": created_links,
                "node_health": health,
                "double_sco_required": profile.audio.type == "bluetooth",
            }
            save_state(state)
            return {"ok": True, "already_active": False, **state}
        except Exception as exc:
            rollback_errors: list[str] = []
            for entry in reversed(created_links):
                try:
                    self._disconnect_link(entry)
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            if defaults_changed and profile.restore_defaults:
                for kind, previous in (("source", previous_source), ("sink", previous_sink)):
                    if previous:
                        try:
                            self._set_default(kind, previous)
                        except Exception as rollback_exc:
                            rollback_errors.append(str(rollback_exc))
            if phone_connected_new and not phone_was_connected:
                try:
                    self._disconnect_profile(profile.phone.device, HFP_AUDIO_GATEWAY_UUID, profile.phone.controller)
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            if audio_connected_new and profile.audio.type == "bluetooth":
                try:
                    self._disconnect_profile(str(profile.audio.device), HFP_HANDSFREE_UUID, profile.audio.controller)
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            suffix = f" Erreurs de rollback: {'; '.join(rollback_errors)}" if rollback_errors else ""
            raise BackendError(f"Démarrage réel impossible; rollback effectué: {exc}.{suffix}") from exc

    def status(self) -> dict[str, Any]:
        self.require_tools()
        state = load_state()
        if not state:
            return {"ok": True, "active": False, "backend": "real", "state_file": str(state_path())}
        if state.get("backend") != "real":
            raise BackendError("L'état courant n'appartient pas au backend réel")
        graph = self._graph()
        links = state.get("links", [])
        link_checks = [link_entry_present(entry, graph) for entry in links]
        names = [
            state.get("phone_downlink_node"), state.get("phone_uplink_node"),
            state.get("audio_source"), state.get("audio_sink"),
        ]
        health = node_health([str(name) for name in names if name], graph)
        routing_ok = bool(links) and all(link_checks) and all(value not in {None, "error"} for value in health.values())
        try:
            phone_connected = bool(self._device_info(str(state.get("phone", ""))).get("connected"))
        except BackendError:
            phone_connected = False
        audio_connected = True
        if state.get("audio_type") == "bluetooth":
            try:
                audio_connected = bool(self._device_info(str(state.get("audio_device", ""))).get("connected"))
            except BackendError:
                audio_connected = False
        active = bool(routing_ok and phone_connected and audio_connected)
        return {
            **state,
            "ok": True,
            "active": active,
            "links_ok": link_checks,
            "node_health": health,
            "routing_ok": routing_ok,
            "phone_connected": phone_connected,
            "audio_connected": audio_connected,
        }

    def stop(self, *, disconnect: bool = False) -> dict[str, Any]:
        self.require_tools()
        state = load_state()
        if not state:
            return {"ok": True, "active": False, "backend": "real", "message": "Aucun bridge réel actif"}
        if state.get("backend") != "real":
            raise BackendError("L'état courant n'appartient pas au backend réel")
        errors: list[str] = []
        removed = 0
        for entry in reversed(state.get("links", [])):
            try:
                if self._disconnect_link(entry):
                    removed += 1
            except Exception as exc:
                errors.append(str(exc))
        if state.get("restore_defaults", True):
            for kind, key in (("source", "previous_default_source"), ("sink", "previous_default_sink")):
                previous = state.get(key)
                if previous:
                    try:
                        self._set_default(kind, str(previous))
                    except Exception as exc:
                        errors.append(str(exc))
        do_disconnect = disconnect or bool(state.get("disconnect_on_stop"))
        disconnected: list[str] = []
        if do_disconnect:
            try:
                self._disconnect_profile(
                    str(state.get("phone", "")), HFP_AUDIO_GATEWAY_UUID,
                    str(state.get("phone_controller") or "auto"),
                )
                disconnected.append(str(state.get("phone")))
            except Exception as exc:
                errors.append(str(exc))
            if state.get("audio_type") == "bluetooth":
                try:
                    self._disconnect_profile(
                        str(state.get("audio_device", "")), HFP_HANDSFREE_UUID,
                        str(state.get("audio_controller") or "auto"),
                    )
                    disconnected.append(str(state.get("audio_device")))
                except Exception as exc:
                    errors.append(str(exc))
        if errors:
            raise BackendError("Nettoyage incomplet; l'état a été conservé: " + "; ".join(errors))
        clear_state()
        return {
            "ok": True,
            "active": False,
            "backend": "real",
            "removed_native_links": removed,
            "disconnected": sorted(set(disconnected)),
        }

    def doctor(self) -> dict[str, Any]:
        checks: list[dict[str, Any]] = [
            {
                "id": "ENV-PYTHON",
                "ok": sys.version_info >= (3, 11),
                "required": True,
                "detail": sys.version.split()[0],
            }
        ]
        for tool in REQUIRED_TOOLS:
            present = bool(self._which(tool))
            checks.append({
                "id": f"CMD-{tool}", "ok": present, "required": True,
                "detail": tool if present else "absent",
            })
        for tool in OPTIONAL_TOOLS:
            present = bool(self._which(tool))
            checks.append({
                "id": f"CMD-{tool}", "ok": present, "required": False,
                "detail": tool if present else "absent (optionnel)",
            })
        if self._which("bluetoothctl"):
            process = self._run(["bluetoothctl", "show"], check=False)
            checks.append({
                "id": "BT-CONTROL", "ok": process.returncode == 0, "required": True,
                "detail": "bluetoothctl show accessible" if process.returncode == 0 else (process.stderr or process.stdout).strip(),
            })
        else:
            checks.append({"id": "BT-CONTROL", "ok": False, "required": True, "detail": "bluetoothctl absent"})
        if self._which("pactl"):
            process = self._run(["pactl", "info"], check=False)
            checks.append({
                "id": "AUDIO-CONTROL", "ok": process.returncode == 0, "required": True,
                "detail": "PipeWire/Pulse accessible" if process.returncode == 0 else (process.stderr or process.stdout).strip(),
            })
        else:
            checks.append({"id": "AUDIO-CONTROL", "ok": False, "required": True, "detail": "pactl absent"})
        return {
            "ok": all(check["ok"] for check in checks if check.get("required", True)),
            "backend": "real",
            "checks": checks,
            "hardware_note": "Aucun test de transport SCO ou de double SCO n'est effectué par doctor.",
        }
