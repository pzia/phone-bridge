from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import BackendError
from .paths import state_path
from .util import atomic_json_write


def load_state() -> dict[str, Any] | None:
    path = state_path()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackendError(f"État illisible ({path}): {exc}") from exc
    if not isinstance(payload, dict):
        raise BackendError(f"État invalide ({path}): objet JSON attendu")
    return payload


def save_state(payload: dict[str, Any]) -> Path:
    path = state_path()
    atomic_json_write(path, payload)
    return path


def clear_state() -> None:
    try:
        state_path().unlink()
    except FileNotFoundError:
        pass
