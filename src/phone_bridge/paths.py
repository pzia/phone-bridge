from __future__ import annotations

import os
from pathlib import Path


def _home_path(value: str | None, fallback: Path) -> Path:
    return Path(value).expanduser() if value else fallback


def config_dir() -> Path:
    base = _home_path(os.environ.get("XDG_CONFIG_HOME"), Path.home() / ".config")
    return base / "phone-bridge"


def profiles_path() -> Path:
    return config_dir() / "profiles.toml"


def data_dir() -> Path:
    base = _home_path(os.environ.get("XDG_DATA_HOME"), Path.home() / ".local" / "share")
    return base / "phone-bridge"


def install_root() -> Path:
    configured = os.environ.get("PHONE_BRIDGE_INSTALL_ROOT")
    return Path(configured).expanduser() if configured else data_dir()


def bin_dir() -> Path:
    configured = os.environ.get("PHONE_BRIDGE_BIN_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".local" / "bin"


def state_dir() -> Path:
    configured = os.environ.get("PHONE_BRIDGE_STATE_DIR")
    if configured:
        return Path(configured).expanduser()
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime).expanduser() / "phone-bridge"
    state = _home_path(os.environ.get("XDG_STATE_HOME"), Path.home() / ".local" / "state")
    return state / "phone-bridge"


def state_path() -> Path:
    return state_dir() / "state.json"


def source_root() -> Path:
    return Path(__file__).resolve().parents[2]


def repository_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    configured = os.environ.get("PHONE_BRIDGE_REPO")
    if configured:
        return Path(configured).expanduser().resolve()
    metadata = install_root() / "repository.path"
    if metadata.is_file():
        value = metadata.read_text(encoding="utf-8").strip()
        if value:
            return Path(value).expanduser().resolve()
    root = source_root()
    if (root / ".git").exists():
        return root
    raise FileNotFoundError(
        "Dépôt local introuvable. Définir PHONE_BRIDGE_REPO ou passer update --repo CHEMIN."
    )
