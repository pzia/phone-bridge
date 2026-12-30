from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, asdict
from typing import Any

from .util import mac_token, normalize_mac, run


@dataclass(slots=True)
class Endpoint:
    name: str
    description: str | None
    kind: str
    card_name: str | None
    properties: dict[str, Any]

    def as_dict(self) -> dict:
        return asdict(self)


# AMBIENT LEGACY : Couche PulseAudio de compatibilité : inventaire JSON des cartes et endpoints classiques, pas des streams HFP AG natifs.
def _pactl_json(kind: str) -> list[dict[str, Any]]:
    proc = run(["pactl", "-f", "json", "list", kind], timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"pactl list {kind} a échoué: {proc.stderr.strip()}")
    payload = json.loads(proc.stdout or "[]")
    return payload if isinstance(payload, list) else []


def _endpoint(kind: str, raw: dict[str, Any]) -> Endpoint:
    props = raw.get("properties") if isinstance(raw.get("properties"), dict) else {}
    return Endpoint(
        name=str(raw.get("name", "")),
        description=raw.get("description"),
        kind=kind,
        card_name=raw.get("card_name") or props.get("device.card_name"),
        properties=props,
    )


def list_endpoints() -> dict[str, list[Endpoint]]:
    return {
        "sources": [_endpoint("source", item) for item in _pactl_json("sources") if not str(item.get("name", "")).endswith(".monitor")],
        "sinks": [_endpoint("sink", item) for item in _pactl_json("sinks")],
    }


def _haystack(endpoint: Endpoint) -> str:
    return json.dumps(endpoint.as_dict(), ensure_ascii=False, sort_keys=True).lower().replace(":", "_").replace("-", "_")


def endpoints_for_mac(mac: str) -> dict[str, list[Endpoint]]:
    token = mac_token(mac)
    endpoints = list_endpoints()
    return {
        "sources": [e for e in endpoints["sources"] if token in _haystack(e)],
        "sinks": [e for e in endpoints["sinks"] if token in _haystack(e)],
    }


# AMBIENT LEGACY : Distingue rôle casque (headset/head-unit) et téléphone (audio-gateway) ; préférence large bande, pas preuve de codec négocié.
def _profile_candidates(card: dict[str, Any], prefer_wideband: bool, *, role: str = "headset") -> list[str]:
    profiles = card.get("profiles") or []
    if isinstance(profiles, dict):
        profiles = [{"name": name, **(value if isinstance(value, dict) else {})} for name, value in profiles.items()]
    candidates: list[tuple[int, str]] = []
    for profile in profiles if isinstance(profiles, list) else []:
        if not isinstance(profile, dict):
            continue
        name = str(profile.get("name", ""))
        desc = str(profile.get("description", ""))
        available = str(profile.get("available", "yes")).lower()
        text = (name + " " + desc).lower()
        if available in {"no", "false", "0"}:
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




# AMBIENT LEGACY : Photographie de la carte BlueZ et de ses profils ; l'absence de carte est une observation, pas une preuve de panne radio.
def card_profile_snapshot(mac: str) -> dict[str, Any]:
    """Return a passive snapshot of the Pulse/BlueZ card profile for one MAC.

    Unlike ensure_hfp_profile(), this never changes the active profile. It is used
    by diagnostics to distinguish BlueZ ACL presence from HFP policy state.
    """
    token = mac_token(mac)
    cards = _pactl_json("cards")
    matching = [card for card in cards if token in json.dumps(card, ensure_ascii=False).lower().replace(":", "_").replace("-", "_")]
    if not matching:
        return {"visible": False, "card": None, "active_profile": None, "profiles": []}
    card = matching[0]
    active = card.get("active_profile")
    active_name = active.get("name") if isinstance(active, dict) else str(active or "")
    profiles = card.get("profiles") or []
    if isinstance(profiles, dict):
        profiles = [{"name": name, **(value if isinstance(value, dict) else {})} for name, value in profiles.items()]
    profile_rows: list[dict[str, Any]] = []
    for item in profiles if isinstance(profiles, list) else []:
        if not isinstance(item, dict):
            continue
        profile_rows.append({
            "name": str(item.get("name", "")),
            "description": item.get("description"),
            "available": item.get("available"),
        })
    return {
        "visible": True,
        "card": str(card.get("name", "")),
        "active_profile": active_name or None,
        "profiles": profile_rows,
    }

# AMBIENT LEGACY : Choisit les profils disponibles, tente la sélection et retourne les détails ; la matérialisation des nœuds reste asynchrone.
def ensure_hfp_profile(mac: str, *, prefer_wideband: bool = True, role: str = "headset") -> dict[str, Any]:
    token = mac_token(mac)
    cards = _pactl_json("cards")
    matching = [card for card in cards if token in json.dumps(card, ensure_ascii=False).lower().replace(":", "_").replace("-", "_")]
    if not matching:
        return {"changed": False, "reason": "card_not_visible"}
    card = matching[0]
    card_name = str(card.get("name"))
    active = card.get("active_profile")
    active_name = active.get("name") if isinstance(active, dict) else str(active or "")
    active_text = active_name.lower()
    if role == "phone":
        already = "audio-gateway" in active_text or "audio gateway" in active_text
    else:
        already = any(term in active_text for term in ("headset-head-unit", "handsfree-head-unit"))
    if already:
        return {"changed": False, "card": card_name, "profile": active_name, "reason": "already_hfp"}
    candidates = _profile_candidates(card, prefer_wideband, role=role)
    if not candidates:
        return {"changed": False, "card": card_name, "reason": "no_available_hfp_profile", "role": role}
    chosen = candidates[0]
    proc = run(["pactl", "set-card-profile", card_name, chosen], timeout=15)
    if proc.returncode != 0:
        return {"changed": False, "card": card_name, "profile": chosen, "reason": proc.stderr.strip() or "set_profile_failed"}
    return {"changed": True, "card": card_name, "profile": chosen, "reason": "profile_selected"}

# AMBIENT LEGACY : Attente bornée des deux endpoints casque, avec maintien du profil HFP.
def wait_duplex_endpoints(mac: str, timeout_seconds: float, *, prefer_wideband: bool = True) -> dict[str, Endpoint]:
    deadline = time.monotonic() + timeout_seconds
    last_profile: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        try:
            last_profile = ensure_hfp_profile(mac, prefer_wideband=prefer_wideband)
        except Exception:
            pass
        found = endpoints_for_mac(mac)
        if found["sources"] and found["sinks"]:
            return {"source": found["sources"][0], "sink": found["sinks"][0]}
        time.sleep(0.5)
    found = endpoints_for_mac(mac)
    raise RuntimeError(
        f"Endpoints duplex introuvables pour {normalize_mac(mac)} après {timeout_seconds:g}s "
        f"(sources={len(found['sources'])}, sinks={len(found['sinks'])}, profile={last_profile})"
    )


def get_default_source() -> str | None:
    proc = run(["pactl", "get-default-source"], timeout=10)
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def get_default_sink() -> str | None:
    proc = run(["pactl", "get-default-sink"], timeout=10)
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def set_default_source(name: str) -> None:
    proc = run(["pactl", "set-default-source", name], timeout=10)
    if proc.returncode != 0:
        raise RuntimeError(f"Impossible de définir la source par défaut {name}: {proc.stderr.strip()}")


def set_default_sink(name: str) -> None:
    proc = run(["pactl", "set-default-sink", name], timeout=10)
    if proc.returncode != 0:
        raise RuntimeError(f"Impossible de définir le sink par défaut {name}: {proc.stderr.strip()}")


def endpoint_exists(name: str, kind: str) -> bool:
    endpoints = list_endpoints()["sources" if kind == "source" else "sinks"]
    return any(e.name == name for e in endpoints)


# AMBIENT LEGACY : Compatibilité 0.1/0.2 et diagnostic silencieux ; le bridge nominal 0.3 n'utilise plus ce routage.
def load_loopback(source: str, sink: str, latency_msec: int) -> int:
    proc = run(["pactl", "load-module", "module-loopback", f"source={source}", f"sink={sink}",
                f"latency_msec={latency_msec}", "source_dont_move=true", "sink_dont_move=true"], timeout=15)
    if proc.returncode != 0:
        # PipeWire Pulse peut rejeter dont_move selon la version; retry avec les options communes.
        proc = run(["pactl", "load-module", "module-loopback", f"source={source}", f"sink={sink}",
                    f"latency_msec={latency_msec}"], timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"Chargement module-loopback impossible: {proc.stderr.strip()}")
    try:
        return int(proc.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Identifiant module-loopback inattendu: {proc.stdout!r}") from exc


def unload_module(module_id: int) -> bool:
    proc = run(["pactl", "unload-module", str(module_id)], timeout=10)
    return proc.returncode == 0


def list_modules() -> list[dict[str, Any]]:
    try:
        return _pactl_json("modules")
    except Exception:
        proc = run(["pactl", "list", "modules", "short"], timeout=10)
        result = []
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if parts and parts[0].isdigit():
                result.append({"index": int(parts[0]), "name": parts[1] if len(parts) > 1 else "", "argument": parts[2] if len(parts) > 2 else ""})
        return result


def module_exists(module_id: int) -> bool:
    for item in list_modules():
        idx = item.get("index")
        try:
            if int(idx) == int(module_id):
                return True
        except (TypeError, ValueError):
            continue
    return False


def endpoint_by_name(name: str, kind: str) -> Endpoint | None:
    key = "sources" if kind == "source" else "sinks"
    for endpoint in list_endpoints()[key]:
        if endpoint.name == name:
            return endpoint
    return None


# AMBIENT LEGACY : Mode USB/filaire : le nom exact est une limite historique face au hotplug et aux changements de nom.
def wait_named_duplex_endpoints(source: str, sink: str, timeout_seconds: float) -> dict[str, Endpoint]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        src = endpoint_by_name(source, "source")
        out = endpoint_by_name(sink, "sink")
        if src and out:
            return {"source": src, "sink": out}
        time.sleep(0.5)
    src = endpoint_by_name(source, "source")
    out = endpoint_by_name(sink, "sink")
    raise RuntimeError(
        f"Endpoint PipeWire introuvable après {timeout_seconds:g}s "
        f"(input={source!r}:{bool(src)}, output={sink!r}:{bool(out)})"
    )


def audio_inventory() -> dict[str, Any]:
    listing = list_endpoints()
    return {
        "default_source": get_default_source(),
        "default_sink": get_default_sink(),
        "sources": [e.as_dict() for e in listing["sources"]],
        "sinks": [e.as_dict() for e in listing["sinks"]],
    }
