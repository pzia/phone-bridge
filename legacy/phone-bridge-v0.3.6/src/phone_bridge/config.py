from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .util import normalize_mac, profiles_path


@dataclass(slots=True)
# AMBIENT LEGACY : Le téléphone est toujours un équipement HFP distant, identifié par MAC et contrôleur.
class PhoneConfig:
    device: str
    controller: str = "auto"

    def validate(self) -> "PhoneConfig":
        self.device = normalize_mac(self.device)
        if self.controller != "auto" and not self.controller.startswith("hci"):
            raise ValueError("phone.controller doit être 'auto' ou un identifiant hciN")
        return self


@dataclass(slots=True)
# AMBIENT LEGACY : Union historique de deux choix exclusifs : appareil Bluetooth ou paire source/sink PipeWire.
class AudioEndpointConfig:
    type: str = "bluetooth"  # bluetooth | pipewire
    device: str | None = None
    controller: str = "auto"
    input: str | None = None
    output: str | None = None

    def validate(self) -> "AudioEndpointConfig":
        self.type = self.type.strip().lower()
        if self.type not in {"bluetooth", "pipewire"}:
            raise ValueError("audio.type doit être 'bluetooth' ou 'pipewire'")
        if self.type == "bluetooth":
            if not self.device:
                raise ValueError("audio.device est obligatoire pour audio.type=bluetooth")
            self.device = normalize_mac(self.device)
            if self.controller != "auto" and not self.controller.startswith("hci"):
                raise ValueError("audio.controller doit être 'auto' ou un identifiant hciN")
            self.input = None
            self.output = None
        else:
            if not self.input or not self.output:
                raise ValueError("audio.input et audio.output sont obligatoires pour audio.type=pipewire")
            self.device = None
            self.controller = "auto"
        return self


@dataclass(slots=True)
# AMBIENT LEGACY : Réunit les deux côtés du bridge, les options de defaults, codec et timeout.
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
            raise ValueError("Le téléphone et le périphérique audio Bluetooth doivent être différents")
        if not (20 <= self.latency_msec <= 500):
            raise ValueError("latency_msec doit être compris entre 20 et 500")
        if not (3 <= self.connect_timeout_seconds <= 120):
            raise ValueError("connect_timeout_seconds doit être compris entre 3 et 120")
        return self

    @property
    def mode(self) -> str:
        return "bluetooth-bluetooth" if self.audio.type == "bluetooth" else "bluetooth-pipewire"


# AMBIENT LEGACY : Compatibilité de lecture avec les profils plats 0.1 ; normalisation vers la structure phone/audio sans migration destructive.
def _parse_profile(name: str, raw: dict) -> BridgeProfile:
    if not isinstance(raw, dict):
        raise ValueError(f"Profil {name!r} invalide")

    # Schéma 0.2+: blocs phone/audio.
    phone_raw = raw.get("phone")
    audio_raw = raw.get("audio")
    if isinstance(phone_raw, dict) and isinstance(audio_raw, dict):
        try:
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
        except KeyError as exc:
            raise ValueError(f"Profil {name!r}: champ obligatoire manquant {exc.args[0]!r}") from exc
    else:
        # Compatibilité 0.1: phone/headset plats => audio Bluetooth.
        try:
            phone = PhoneConfig(
                device=str(raw["phone"]),
                controller=str(raw.get("phone_controller", raw.get("controller", "auto"))),
            )
            audio = AudioEndpointConfig(
                type="bluetooth",
                device=str(raw["headset"]),
                controller=str(raw.get("headset_controller", raw.get("controller", "auto"))),
            )
        except KeyError as exc:
            raise ValueError(f"Profil {name!r}: champ obligatoire manquant {exc.args[0]!r}") from exc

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
    return profile.validate()


# AMBIENT LEGACY : Lit TOML local ; ne pas utiliser une configuration réelle dans le dépôt public.
def load_profiles(path: Path | None = None) -> dict[str, BridgeProfile]:
    path = path or profiles_path()
    if not path.exists():
        return {}
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    block = raw.get("profiles", {})
    if not isinstance(block, dict):
        raise ValueError("[profiles] invalide")
    return {name: _parse_profile(name, data) for name, data in block.items()}


def get_profile(name: str, path: Path | None = None) -> BridgeProfile:
    profiles = load_profiles(path)
    if name not in profiles:
        raise ValueError(f"Profil {name!r} introuvable. Utiliser: phone-bridge profile-list")
    return profiles[name]


def _toml_bool(value: bool) -> str:
    return "true" if value else "false"


def _q(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


# AMBIENT LEGACY : Sérialisation du format historique ; la V2 devra gérer la configuration par ses propres services.
def save_profiles(profiles: dict[str, BridgeProfile], path: Path | None = None) -> Path:
    path = path or profiles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Profils phone-bridge. Généré par la CLI; éditable manuellement.",
        "# Le téléphone est Bluetooth. L'endpoint audio peut être Bluetooth ou PipeWire (USB/filaire).",
        "# Une commande start ne modifie jamais ce fichier.",
        "",
    ]
    for name in sorted(profiles):
        p = profiles[name].validate()
        n = _q(name)
        lines += [
            f'[profiles."{n}"]',
            f"latency_msec = {p.latency_msec}",
            f"connect_timeout_seconds = {p.connect_timeout_seconds:g}",
            f"restore_defaults = {_toml_bool(p.restore_defaults)}",
            f"disconnect_on_stop = {_toml_bool(p.disconnect_on_stop)}",
            f"prefer_wideband = {_toml_bool(p.prefer_wideband)}",
            f"set_audio_defaults = {_toml_bool(p.set_audio_defaults)}",
            "",
            f'[profiles."{n}".phone]',
            'type = "bluetooth"',
            f'device = "{p.phone.device}"',
            f'controller = "{p.phone.controller}"',
            "",
            f'[profiles."{n}".audio]',
            f'type = "{p.audio.type}"',
        ]
        if p.audio.type == "bluetooth":
            lines += [
                f'device = "{p.audio.device}"',
                f'controller = "{p.audio.controller}"',
            ]
        else:
            lines += [
                f'input = "{_q(str(p.audio.input))}"',
                f'output = "{_q(str(p.audio.output))}"',
            ]
        lines.append("")
    temp = path.with_suffix(".new")
    temp.write_text("\n".join(lines), encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(path)
    return path
