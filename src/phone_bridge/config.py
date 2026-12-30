from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .errors import ConfigError
from .paths import profiles_path
from .util import normalize_mac

DEMO_PROFILE_NAME = "demo"
DEMO_PHONE = "02:00:00:00:00:01"
DEMO_AUDIO = "02:00:00:00:00:02"


@dataclass(slots=True)
class PhoneConfig:
    device: str
    controller: str = "auto"

    def validate(self) -> "PhoneConfig":
        self.device = normalize_mac(self.device)
        _validate_controller(self.controller, "phone.controller")
        return self


@dataclass(slots=True)
class AudioEndpointConfig:
    type: str = "bluetooth"
    device: str | None = None
    controller: str = "auto"
    input: str | None = None
    output: str | None = None

    def validate(self) -> "AudioEndpointConfig":
        self.type = self.type.strip().lower()
        if self.type not in {"bluetooth", "pipewire"}:
            raise ConfigError("audio.type doit être 'bluetooth' ou 'pipewire'")
        if self.type == "bluetooth":
            if not self.device:
                raise ConfigError("audio.device est obligatoire pour audio.type=bluetooth")
            self.device = normalize_mac(self.device)
            _validate_controller(self.controller, "audio.controller")
            self.input = None
            self.output = None
        else:
            if not self.input or not self.output:
                raise ConfigError("audio.input et audio.output sont obligatoires pour audio.type=pipewire")
            self.device = None
            self.controller = "auto"
        return self


@dataclass(slots=True)
class BridgeProfile:
    name: str
    phone: PhoneConfig
    audio: AudioEndpointConfig
    latency_msec: int = 80
    connect_timeout_seconds: float = 20.0
    restore_defaults: bool = True
    disconnect_on_stop: bool = False
    prefer_wideband: bool = True
    set_audio_defaults: bool = True

    def validate(self) -> "BridgeProfile":
        self.phone.validate()
        self.audio.validate()
        if self.audio.type == "bluetooth" and self.phone.device == self.audio.device:
            raise ConfigError("Le téléphone et le périphérique audio Bluetooth doivent être différents")
        if not 20 <= self.latency_msec <= 500:
            raise ConfigError("latency_msec doit être compris entre 20 et 500")
        if not 3 <= self.connect_timeout_seconds <= 120:
            raise ConfigError("connect_timeout_seconds doit être compris entre 3 et 120")
        return self

    @property
    def mode(self) -> str:
        return "bluetooth-bluetooth" if self.audio.type == "bluetooth" else "bluetooth-pipewire"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validate_controller(value: str, field: str) -> None:
    if value != "auto" and not value.startswith("hci"):
        raise ConfigError(f"{field} doit être 'auto' ou un identifiant hciN")


def demo_profile() -> BridgeProfile:
    return BridgeProfile(
        name=DEMO_PROFILE_NAME,
        phone=PhoneConfig(DEMO_PHONE),
        audio=AudioEndpointConfig(type="bluetooth", device=DEMO_AUDIO),
    ).validate()


def _parse_profile(name: str, raw: dict[str, Any]) -> BridgeProfile:
    if not isinstance(raw, dict):
        raise ConfigError(f"Profil {name!r} invalide")
    phone_raw = raw.get("phone")
    audio_raw = raw.get("audio")
    try:
        if isinstance(phone_raw, dict) and isinstance(audio_raw, dict):
            phone = PhoneConfig(
                device=str(phone_raw["device"]),
                controller=str(phone_raw.get("controller", "auto")),
            )
            audio = AudioEndpointConfig(
                type=str(audio_raw.get("type", "bluetooth")),
                device=str(audio_raw["device"]) if audio_raw.get("device") is not None else None,
                controller=str(audio_raw.get("controller", "auto")),
                input=str(audio_raw["input"]) if audio_raw.get("input") is not None else None,
                output=str(audio_raw["output"]) if audio_raw.get("output") is not None else None,
            )
        else:
            phone = PhoneConfig(
                device=str(raw["phone"]),
                controller=str(raw.get("phone_controller", raw.get("controller", "auto"))),
            )
            audio = AudioEndpointConfig(
                type="bluetooth",
                device=str(raw["headset"]),
                controller=str(raw.get("headset_controller", raw.get("controller", "auto"))),
            )
        profile = BridgeProfile(
            name=name,
            phone=phone,
            audio=audio,
            latency_msec=int(raw.get("latency_msec", 80)),
            connect_timeout_seconds=float(raw.get("connect_timeout_seconds", 20)),
            restore_defaults=bool(raw.get("restore_defaults", True)),
            disconnect_on_stop=bool(raw.get("disconnect_on_stop", False)),
            prefer_wideband=bool(raw.get("prefer_wideband", True)),
            set_audio_defaults=bool(raw.get("set_audio_defaults", raw.get("set_headset_defaults", True))),
        )
    except KeyError as exc:
        raise ConfigError(f"Profil {name!r}: champ obligatoire manquant {exc.args[0]!r}") from exc
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"Profil {name!r} invalide: {exc}") from exc
    return profile.validate()


def load_profiles(path: Path | None = None) -> dict[str, BridgeProfile]:
    path = path or profiles_path()
    if not path.exists():
        return {}
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Configuration TOML illisible ({path}): {exc}") from exc
    block = raw.get("profiles", {})
    if not isinstance(block, dict):
        raise ConfigError("[profiles] invalide")
    try:
        return {name: _parse_profile(name, data) for name, data in block.items()}
    except ConfigError:
        raise
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Configuration invalide ({path}): {exc}") from exc


def get_profile(name: str, path: Path | None = None, *, mock: bool = False) -> BridgeProfile:
    profiles = load_profiles(path)
    if name in profiles:
        return profiles[name]
    if mock and name == DEMO_PROFILE_NAME:
        return demo_profile()
    raise ConfigError(f"Profil {name!r} introuvable. Utiliser: phone-bridge profiles")


def available_profiles(*, mock: bool = False, path: Path | None = None) -> dict[str, BridgeProfile]:
    profiles = load_profiles(path)
    if mock:
        profiles.setdefault(DEMO_PROFILE_NAME, demo_profile())
    return profiles
