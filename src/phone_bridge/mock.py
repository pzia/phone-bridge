from __future__ import annotations

from typing import Any

from .config import BridgeProfile
from .errors import BackendError
from .state import clear_state, load_state, save_state
from .util import now_iso


class MockBackend:
    name = "mock"

    def _state(self) -> dict[str, Any] | None:
        state = load_state()
        if state and state.get("backend") not in {None, "mock"}:
            raise BackendError("L'état courant appartient au backend réel; ne pas le modifier en mock")
        if state and state.get("backend") is None:
            raise BackendError("L'état courant est un ancien état non mock; refuser de le remplacer")
        return state

    def probe(self, profile: BridgeProfile) -> dict[str, Any]:
        return {
            "ok": True,
            "ok_for_live_attempt": True,
            "backend": "mock",
            "mock": True,
            "profile": profile.as_dict(),
            "mode": profile.mode,
            "phone": {
                "mac": profile.phone.device,
                "paired": True,
                "trusted": True,
                "connected": False,
                "hfp_audio_gateway_advertised": True,
                "controller": "hci0",
            },
            "audio": {
                "type": profile.audio.type,
                "device": profile.audio.device,
                "input": profile.audio.input,
                "output": profile.audio.output,
                "paired": True,
                "connected": False,
                "native_source": "mock.audio.source",
                "native_sink": "mock.audio.sink",
            },
            "phone_native": {
                "downlink": "bluez_input.mock.0",
                "uplink": "bluez_output.mock.1",
            },
            "warnings": ["Backend mock: aucun outil système n'a été exécuté."],
        }

    def start(self, profile: BridgeProfile, *, force: bool = False) -> dict[str, Any]:
        current = self._state()
        if current and current.get("active"):
            if current.get("profile") == profile.name:
                return {"ok": True, "already_active": True, **current}
            if not force:
                raise BackendError(
                    f"Un bridge mock est déjà actif ({current.get('profile')}). "
                    "Utiliser stop ou toggle."
                )
            clear_state()
        state = {
            "version": 1,
            "backend": "mock",
            "active": True,
            "profile": profile.name,
            "mode": profile.mode,
            "phone": profile.phone.device,
            "audio_type": profile.audio.type,
            "audio_device": profile.audio.device,
            "phone_downlink_node": "bluez_input.mock.0",
            "phone_uplink_node": "bluez_output.mock.1",
            "audio_source": "mock.audio.source",
            "audio_sink": "mock.audio.sink",
            "links": [
                {
                    "output_node": "bluez_input.mock.0",
                    "output_port": "mock-downlink",
                    "input_node": "mock.audio.sink",
                    "input_port": "mock-input",
                    "created": True,
                },
                {
                    "output_node": "mock.audio.source",
                    "output_port": "mock-uplink",
                    "input_node": "bluez_output.mock.1",
                    "input_port": "mock-input",
                    "created": True,
                },
            ],
            "node_health": {
                "bluez_input.mock.0": "running",
                "bluez_output.mock.1": "running",
                "mock.audio.source": "running",
                "mock.audio.sink": "running",
            },
            "previous_default_source": "mock.previous-source",
            "previous_default_sink": "mock.previous-sink",
            "restore_defaults": profile.restore_defaults,
            "disconnect_on_stop": profile.disconnect_on_stop,
            "double_sco_required": profile.audio.type == "bluetooth",
            "started_at": now_iso(),
            "mock": True,
        }
        save_state(state)
        return {"ok": True, "already_active": False, **state}

    def status(self) -> dict[str, Any]:
        state = self._state()
        if not state or not state.get("active"):
            return {"ok": True, "active": False, "backend": "mock", "mock": True}
        return {"ok": True, **state, "active": True, "routing_ok": True}

    def stop(self, *, disconnect: bool = False) -> dict[str, Any]:
        state = self._state()
        if not state:
            return {"ok": True, "active": False, "backend": "mock", "message": "Aucun bridge mock actif"}
        clear_state()
        do_disconnect = disconnect or bool(state.get("disconnect_on_stop"))
        disconnected: list[str] = []
        if do_disconnect:
            if state.get("phone"):
                disconnected.append(str(state["phone"]))
            if state.get("audio_type") == "bluetooth" and state.get("audio_device"):
                disconnected.append(str(state["audio_device"]))
        return {
            "ok": True,
            "active": False,
            "backend": "mock",
            "removed_native_links": len(state.get("links", [])),
            "disconnected": sorted(set(disconnected)),
            "mock": True,
        }

    def doctor(self) -> dict[str, Any]:
        return {
            "ok": True,
            "backend": "mock",
            "mock": True,
            "checks": [
                {"id": "MOCK-001", "ok": True, "required": True, "detail": "Backend mock actif; aucun outil système requis"},
                {"id": "MOCK-002", "ok": True, "required": True, "detail": "Aucune modification système"},
            ],
        }
