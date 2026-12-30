from __future__ import annotations

import json
import time
from dataclasses import asdict
from typing import Any

from .audio import (
    audio_inventory,
    endpoint_exists,
    endpoints_for_mac,
    ensure_hfp_profile,
    get_default_sink,
    get_default_source,
    module_exists,
    set_default_sink,
    set_default_source,
    unload_module,
    wait_duplex_endpoints,
    wait_named_duplex_endpoints,
)
from .bluetooth import (
    HFP_AUDIO_GATEWAY_UUID,
    HFP_HANDSFREE_UUID,
    bluez_device_path,
    connect_profile,
    controller_snapshot,
    device_info,
    disconnect_device,
    disconnect_profile,
    has_uuid,
)
from .config import BridgeProfile
from .pipewire_native import (
    bluetooth_audio_nodes,
    disconnect_link_entry,
    dump_graph,
    ensure_node_link,
    link_entry_present,
    node_health,
    phone_stream_nodes,
    wait_bluetooth_audio_nodes,
    wait_named_audio_nodes,
    wait_phone_stream_nodes,
)
from .util import append_event, atomic_json_write, now_iso, state_path


# AMBIENT LEGACY : Le fichier d'état est une déclaration de propriété des routes, pas une garantie que les nœuds existent encore.
def read_state() -> dict[str, Any] | None:
    path = state_path()
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def clear_state() -> None:
    try:
        state_path().unlink()
    except FileNotFoundError:
        pass


# AMBIENT LEGACY : Inventaire sans activation du bridge ; sépare préconditions et preuve audio réelle.
def probe(profile: BridgeProfile) -> dict[str, Any]:
    phone = device_info(profile.phone.device)
    warnings: list[str] = []
    try:
        phone_path, phone_hci = bluez_device_path(profile.phone.device, profile.phone.controller)
    except Exception as exc:
        phone_path, phone_hci = None, None
        warnings.append(f"Téléphone: {exc}")

    phone_hfp = has_uuid(phone, HFP_AUDIO_GATEWAY_UUID)
    if not phone.paired:
        warnings.append("Le téléphone n'est pas appairé au PC")
    if not phone.trusted:
        warnings.append("Le téléphone n'est pas Trusted dans BlueZ; les reconnexions peuvent être moins fiables")
    if not phone_hfp:
        warnings.append("Le téléphone n'annonce pas le service HFP Audio Gateway 0x111F")

    try:
        phone_native = phone_stream_nodes(profile.phone.device)
    except Exception:
        phone_native = {"downlink": None, "uplink": None}
    phone_pulse = endpoints_for_mac(profile.phone.device)
    result: dict[str, Any] = {
        "ok_for_live_attempt": False,
        "profile": asdict(profile),
        "mode": profile.mode,
        "phone": {
            **phone.as_dict(),
            "hfp_audio_gateway_advertised": phone_hfp,
            "object_path": phone_path,
            "controller": phone_hci,
            "native_downlink": phone_native["downlink"].as_dict() if phone_native["downlink"] else None,
            "native_uplink": phone_native["uplink"].as_dict() if phone_native["uplink"] else None,
            "pulse_sources": [e.as_dict() for e in phone_pulse["sources"]],
            "pulse_sinks": [e.as_dict() for e in phone_pulse["sinks"]],
            "note": "Pour un téléphone HFP AG, les streams SCO natifs peuvent ne pas être exportés comme source/sink Pulse.",
        },
        "audio": {"type": profile.audio.type},
        "controller": controller_snapshot(),
        "warnings": warnings,
    }

    if profile.audio.type == "bluetooth":
        headset = device_info(str(profile.audio.device))
        try:
            headset_path, headset_hci = bluez_device_path(str(profile.audio.device), profile.audio.controller)
        except Exception as exc:
            headset_path, headset_hci = None, None
            warnings.append(f"Endpoint audio Bluetooth: {exc}")
        headset_hfp = has_uuid(headset, HFP_HANDSFREE_UUID)
        if not headset.paired:
            warnings.append("Le casque Bluetooth n'est pas appairé au PC")
        if not headset.trusted:
            warnings.append("Le casque Bluetooth n'est pas Trusted dans BlueZ; les reconnexions peuvent être moins fiables")
        if not headset_hfp:
            warnings.append("Le casque n'annonce pas le service HFP Hands-Free 0x111E")
        if phone_hci and headset_hci and phone_hci == headset_hci:
            warnings.append("Téléphone et casque utilisent le même contrôleur: utiliser dual-sco-test pendant un appel pour valider le double SCO")
        audio_eps = endpoints_for_mac(str(profile.audio.device))
        try:
            audio_native = bluetooth_audio_nodes(str(profile.audio.device))
        except Exception:
            audio_native = {"source": None, "sink": None}
        result["audio"] = {
            **headset.as_dict(),
            "type": "bluetooth",
            "hfp_handsfree_advertised": headset_hfp,
            "object_path": headset_path,
            "controller": headset_hci,
            "visible_sources": [e.as_dict() for e in audio_eps["sources"]],
            "visible_sinks": [e.as_dict() for e in audio_eps["sinks"]],
            "native_source": audio_native["source"].as_dict() if audio_native["source"] else None,
            "native_sink": audio_native["sink"].as_dict() if audio_native["sink"] else None,
        }
        result["same_controller"] = bool(phone_hci and phone_hci == headset_hci)
        result["double_sco_required"] = True
        result["ok_for_live_attempt"] = bool(phone.paired and headset.paired and phone_path and headset_path)
    else:
        inv = audio_inventory()
        input_ok = any(e["name"] == profile.audio.input for e in inv["sources"])
        output_ok = any(e["name"] == profile.audio.output for e in inv["sinks"])
        if not input_ok:
            warnings.append(f"Source PipeWire absente: {profile.audio.input}")
        if not output_ok:
            warnings.append(f"Sortie PipeWire absente: {profile.audio.output}")
        result["audio"] = {
            "type": "pipewire",
            "input": profile.audio.input,
            "output": profile.audio.output,
            "input_visible": input_ok,
            "output_visible": output_ok,
        }
        result["same_controller"] = False
        result["double_sco_required"] = False
        result["ok_for_live_attempt"] = bool(phone.paired and phone_path and input_ok and output_ok)
    return result


# AMBIENT LEGACY : Annule les liens déjà journalisés en ordre inverse et restaure les defaults si configuré ; nettoyage au mieux.
def _rollback_partial(links: list[dict[str, Any]], previous_source: str | None, previous_sink: str | None, *, restore_defaults: bool) -> None:
    for entry in reversed(links):
        try:
            disconnect_link_entry(entry)
        except Exception:
            pass
    if restore_defaults:
        if previous_source and endpoint_exists(previous_source, "source"):
            try:
                set_default_source(previous_source)
            except Exception:
                pass
        if previous_sink and endpoint_exists(previous_sink, "sink"):
            try:
                set_default_sink(previous_sink)
            except Exception:
                pass


# AMBIENT LEGACY : Ne défait que les connexions considérées nouvelles ; les liens Bluetooth déjà actifs sont préservés.
def _disconnect_new_connections(profile: BridgeProfile, phone_was_connected: bool, audio_was_connected: bool | None) -> None:
    if not phone_was_connected:
        try:
            disconnect_profile(profile.phone.device, HFP_AUDIO_GATEWAY_UUID, profile.phone.controller)
        except Exception:
            pass
    if profile.audio.type == "bluetooth" and audio_was_connected is False:
        try:
            disconnect_profile(str(profile.audio.device), HFP_HANDSFREE_UUID, profile.audio.controller)
        except Exception:
            pass


# AMBIENT LEGACY : Prépare le côté utilisateur avant l'arrivée des streams téléphone pour laisser WirePlumber choisir le bon endpoint.
def _prepare_audio_endpoint(profile: BridgeProfile) -> tuple[dict[str, Any], dict[str, Any], str | None, str | None, dict[str, Any] | None]:
    """Return Pulse endpoints, native nodes, controller, device, connect step."""
    if profile.audio.type == "bluetooth":
        audio_step = connect_profile(str(profile.audio.device), HFP_HANDSFREE_UUID, profile.audio.controller)
        # Pulse export is appropriate for a headset and gives stable default source/sink names.
        audio_ep = wait_duplex_endpoints(str(profile.audio.device), profile.connect_timeout_seconds, prefer_wideband=profile.prefer_wideband)
        native = wait_bluetooth_audio_nodes(str(profile.audio.device), profile.connect_timeout_seconds)
        return audio_ep, native, audio_step.get("controller"), str(profile.audio.device), audio_step
    audio_ep = wait_named_duplex_endpoints(str(profile.audio.input), str(profile.audio.output), profile.connect_timeout_seconds)
    native = wait_named_audio_nodes(str(profile.audio.input), str(profile.audio.output), profile.connect_timeout_seconds)
    return audio_ep, native, None, None, None


# AMBIENT LEGACY : Transaction historique à compensation : capture des defaults, préparation, deux routes, santé des nœuds, puis publication de l'état. Pas de verrou interprocessus.
def start(profile: BridgeProfile, *, force: bool = False) -> dict[str, Any]:
    current = read_state()
    if current:
        if current.get("profile") == profile.name and status().get("active"):
            return {"ok": True, "already_active": True, **status()}
        if not force:
            raise RuntimeError(f"Un bridge est déjà déclaré actif ({current.get('profile')}). Utiliser stop ou start --force.")
        stop(disconnect=False)

    previous_source = get_default_source()
    previous_sink = get_default_sink()
    phone_before = device_info(profile.phone.device)
    audio_before_connected: bool | None = None
    if profile.audio.type == "bluetooth":
        audio_before_connected = device_info(str(profile.audio.device)).connected

    links: list[dict[str, Any]] = []
    append_event("bridge_start_requested", profile=profile.name, phone=profile.phone.device, mode=profile.mode, backend="pipewire-native")

    try:
        # Important: prepare the endpoint and make it default before the phone stream appears.
        # This lets WirePlumber route dynamic HFP-AG streams to the intended endpoint instead of built-in audio.
        audio_ep, audio_native, audio_controller, audio_device, audio_step = _prepare_audio_endpoint(profile)
        if profile.set_audio_defaults:
            set_default_source(audio_ep["source"].name)
            set_default_sink(audio_ep["sink"].name)

        phone_step = connect_profile(profile.phone.device, HFP_AUDIO_GATEWAY_UUID, profile.phone.controller)
        keep_phone_profile = lambda: ensure_hfp_profile(profile.phone.device, prefer_wideband=profile.prefer_wideband, role="phone")
        phone_native = wait_phone_stream_nodes(profile.phone.device, profile.connect_timeout_seconds, keep_profile=keep_phone_profile)

        # Native graph routing. Existing correct policy links are reused; missing links are created with pw-link.
        downlink_links = ensure_node_link(phone_native["downlink"].name, audio_native["sink"].name)
        links.extend(downlink_links)
        uplink_links = ensure_node_link(audio_native["source"].name, phone_native["uplink"].name)
        links.extend(uplink_links)

        # Give the two SCO transports a short interval to surface controller/transport errors.
        time.sleep(0.7)
        health = node_health([
            phone_native["downlink"].name,
            phone_native["uplink"].name,
            audio_native["source"].name,
            audio_native["sink"].name,
        ])
        errors = {name: state for name, state in health.items() if state == "error" or state is None}
        if errors:
            raise RuntimeError(f"Nœuds PipeWire en erreur/disparus après routage: {errors}")

        state = {
            "version": 3,
            "active": True,
            "profile": profile.name,
            "mode": profile.mode,
            "routing_backend": "pipewire-native",
            "started_at": now_iso(),
            "phone": profile.phone.device,
            "phone_controller": phone_step.get("controller"),
            "phone_connected_before": phone_before.connected,
            "audio_type": profile.audio.type,
            "audio_device": audio_device,
            "audio_controller": audio_controller,
            "audio_connected_before": audio_before_connected,
            "previous_default_source": previous_source,
            "previous_default_sink": previous_sink,
            "restore_defaults": profile.restore_defaults,
            "disconnect_on_stop": profile.disconnect_on_stop,
            "phone_downlink_node": phone_native["downlink"].name,
            "phone_uplink_node": phone_native["uplink"].name,
            "audio_source": audio_native["source"].name,
            "audio_sink": audio_native["sink"].name,
            "links": links,
            "node_health": health,
            "double_sco_required": profile.audio.type == "bluetooth",
            "connect_steps": [step for step in (audio_step, phone_step) if step],
        }
        atomic_json_write(state_path(), state)
        append_event(
            "bridge_started", profile=profile.name, mode=profile.mode, backend="pipewire-native",
            phone_downlink=state["phone_downlink_node"], phone_uplink=state["phone_uplink_node"],
            audio_source=state["audio_source"], audio_sink=state["audio_sink"],
        )
        return {"ok": True, "already_active": False, **state}
    except Exception as exc:
        _rollback_partial(links, previous_source, previous_sink, restore_defaults=profile.restore_defaults)
        _disconnect_new_connections(profile, phone_before.connected, audio_before_connected)
        append_event("bridge_start_failed", profile=profile.name, mode=profile.mode, backend="pipewire-native", error=str(exc))
        extra = (
            " Exécuter `phone-bridge dual-sco-test %s` pendant un appel pour produire un diagnostic texte." % profile.name
            if profile.audio.type == "bluetooth" else ""
        )
        raise RuntimeError(f"Démarrage du bridge impossible: {exc}. Aucun lien PipeWire créé par phone-bridge n'est conservé.{extra}") from exc


def _legacy_status(state: dict[str, Any]) -> dict[str, Any]:
    downlink = state.get("downlink_module")
    uplink = state.get("uplink_module")
    module_ok = bool(downlink is not None and uplink is not None and module_exists(int(downlink)) and module_exists(int(uplink)))
    endpoint_checks = {
        "phone_source": endpoint_exists(str(state.get("phone_source", "")), "source"),
        "phone_sink": endpoint_exists(str(state.get("phone_sink", "")), "sink"),
        "audio_source": endpoint_exists(str(state.get("audio_source", state.get("headset_source", ""))), "source"),
        "audio_sink": endpoint_exists(str(state.get("audio_sink", state.get("headset_sink", ""))), "sink"),
    }
    return {"modules_ok": module_ok, "endpoints_ok": endpoint_checks, "routing_ok": module_ok and all(endpoint_checks.values())}


# AMBIENT LEGACY : Recalcule la santé depuis le graphe présent et BlueZ plutôt que de croire le booléen active enregistré.
def status() -> dict[str, Any]:
    state = read_state()
    if not state:
        return {"active": False, "state_file": str(state_path())}

    if state.get("routing_backend") == "pipewire-native" or int(state.get("version", 0) or 0) >= 3:
        try:
            graph = dump_graph()
            link_checks = [link_entry_present(entry, graph) for entry in state.get("links", [])]
            nodes = [state.get("phone_downlink_node"), state.get("phone_uplink_node"), state.get("audio_source"), state.get("audio_sink")]
            health = {str(name): (graph.node_by_name(str(name)).state if name and graph.node_by_name(str(name)) else None) for name in nodes if name}
            routing_ok = bool(link_checks and all(link_checks) and all(v != "error" and v is not None for v in health.values()))
            routing_detail = {"links_ok": link_checks, "node_health": health, "routing_ok": routing_ok}
        except Exception as exc:
            routing_ok = False
            routing_detail = {"routing_ok": False, "routing_error": str(exc)}
    else:
        routing_detail = _legacy_status(state)
        routing_ok = bool(routing_detail["routing_ok"])

    try:
        phone_connected = device_info(str(state.get("phone"))).connected
    except Exception:
        phone_connected = False

    audio_type = str(state.get("audio_type") or ("bluetooth" if state.get("headset") else "pipewire"))
    if audio_type == "bluetooth":
        audio_mac = str(state.get("audio_device") or state.get("headset") or "")
        try:
            audio_connected = device_info(audio_mac).connected
        except Exception:
            audio_connected = False
    else:
        audio_connected = True

    active = routing_ok and phone_connected and audio_connected
    return {
        **state,
        "active": active,
        **routing_detail,
        "phone_connected": phone_connected,
        "audio_connected": audio_connected,
        "state_file": str(state_path()),
    }


# AMBIENT LEGACY : Supprime uniquement les liens revendiqués, nettoie les anciennes routes v1/v2, restaure les defaults. Ce n'est pas une purge d'installation.
def stop(*, disconnect: bool = False) -> dict[str, Any]:
    state = read_state()
    if not state:
        return {"ok": True, "active": False, "message": "Aucun bridge déclaré actif"}

    removed_links: list[dict[str, Any]] = []
    for entry in reversed(state.get("links", [])):
        try:
            if disconnect_link_entry(entry):
                removed_links.append(entry)
        except Exception:
            pass

    # Backward cleanup for an interrupted 0.1/0.2 state file.
    unloaded: list[int] = []
    for key in ("uplink_module", "downlink_module"):
        value = state.get(key)
        if value is not None:
            try:
                if unload_module(int(value)):
                    unloaded.append(int(value))
            except Exception:
                pass

    if state.get("restore_defaults", True):
        previous_source = state.get("previous_default_source")
        previous_sink = state.get("previous_default_sink")
        if previous_source and endpoint_exists(str(previous_source), "source"):
            set_default_source(str(previous_source))
        if previous_sink and endpoint_exists(str(previous_sink), "sink"):
            set_default_sink(str(previous_sink))

    do_disconnect = disconnect or bool(state.get("disconnect_on_stop"))
    disconnected: list[str] = []
    if do_disconnect:
        phone_mac = str(state.get("phone", ""))
        try:
            disconnect_profile(phone_mac, HFP_AUDIO_GATEWAY_UUID, str(state.get("phone_controller") or "auto"))
            disconnected.append(phone_mac)
        except Exception:
            if disconnect:
                try:
                    if disconnect_device(phone_mac):
                        disconnected.append(phone_mac)
                except Exception:
                    pass

        audio_type = str(state.get("audio_type") or ("bluetooth" if state.get("headset") else "pipewire"))
        if audio_type == "bluetooth":
            audio_mac = str(state.get("audio_device") or state.get("headset") or "")
            if audio_mac:
                try:
                    disconnect_profile(audio_mac, HFP_HANDSFREE_UUID, str(state.get("audio_controller") or state.get("headset_controller") or "auto"))
                    disconnected.append(audio_mac)
                except Exception:
                    if disconnect:
                        try:
                            if disconnect_device(audio_mac):
                                disconnected.append(audio_mac)
                        except Exception:
                            pass

    clear_state()
    append_event("bridge_stopped", profile=state.get("profile"), mode=state.get("mode"), disconnected=disconnected)
    return {
        "ok": True,
        "active": False,
        "removed_native_links": len(removed_links),
        "unloaded_legacy_modules": unloaded,
        "disconnected": sorted(set(disconnected)),
    }


def reset(*, disconnect: bool = False) -> dict[str, Any]:
    state = read_state()
    result = stop(disconnect=disconnect) if state else {"ok": True, "active": False}
    clear_state()
    return {**result, "reset": True}


# AMBIENT LEGACY : Reconnexion manuelle stop/start ; aucun superviseur de hotplug ni retry permanent dans cette version.
def reconnect(profile: BridgeProfile, *, disconnect: bool = True) -> dict[str, Any]:
    stop(disconnect=disconnect)
    return start(profile, force=True)
