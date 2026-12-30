from __future__ import annotations

from .errors import BackendError
from .mock import MockBackend
from .system import SystemBackend


def create_backend(name: str):
    if name == "mock":
        return MockBackend()
    if name in {"auto", "real"}:
        return SystemBackend()
    raise BackendError(f"Backend inconnu: {name}")
