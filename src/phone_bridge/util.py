from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

MAC_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def normalize_mac(value: str) -> str:
    normalized = value.strip().upper().replace("-", ":")
    if not MAC_RE.fullmatch(normalized):
        raise ValueError(f"Adresse Bluetooth invalide: {value!r}")
    return normalized


def mac_token(value: str) -> str:
    return normalize_mac(value).replace(":", "_").lower()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n"


def atomic_write_text(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
    try:
        temporary.write_text(content, encoding="utf-8")
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def atomic_json_write(path: Path, payload: Any) -> None:
    atomic_write_text(path, json_dumps(payload))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
