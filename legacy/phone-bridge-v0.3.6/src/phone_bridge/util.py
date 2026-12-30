from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

MAC_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))


def xdg_runtime_dir() -> Path:
    value = os.environ.get("XDG_RUNTIME_DIR")
    if value:
        return Path(value)
    return Path(f"/run/user/{os.getuid()}")


def default_install_root() -> Path:
    return xdg_data_home() / "phone-bridge"


def config_dir() -> Path:
    return xdg_config_home() / "phone-bridge"


def profiles_path() -> Path:
    return config_dir() / "profiles.toml"


def state_dir() -> Path:
    return xdg_runtime_dir() / "phone-bridge"


# AMBIENT LEGACY : État runtime sous XDG_RUNTIME_DIR, distinct des profils persistants et des logs.
def state_path() -> Path:
    return state_dir() / "state.json"


def log_path() -> Path:
    return xdg_data_home() / "phone-bridge" / "phone-bridge.jsonl"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_mac(value: str) -> str:
    value = value.strip().upper().replace("-", ":")
    if not MAC_RE.fullmatch(value):
        raise ValueError(f"Adresse Bluetooth invalide: {value!r}")
    return value


def mac_token(value: str) -> str:
    return normalize_mac(value).replace(":", "_").lower()


def run(cmd: list[str], *, check: bool = False, timeout: float = 30, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=check, timeout=timeout, input=input_text)


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def json_default(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(type(obj).__name__)


def json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=json_default)


# AMBIENT LEGACY : Écriture temporaire puis os.replace avec mode 0600 ; atomicité de publication, pas garantie de fsync/crash.
def atomic_json_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(path.suffix + ".new")
    temp.write_text(json_dumps(payload) + "\n", encoding="utf-8")
    temp.chmod(0o600)
    os.replace(temp, path)


# AMBIENT LEGACY : Journal local JSONL : les champs peuvent contenir MAC et noms d'endpoints ; ne pas publier les logs réels.
def append_event(event: str, **fields: Any) -> None:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"at": now_iso(), "event": event, **fields}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, default=json_default) + "\n")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def quote_command(cmd: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in cmd)
