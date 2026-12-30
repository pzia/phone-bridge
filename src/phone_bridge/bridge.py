from __future__ import annotations

from typing import Any

from .backend import create_backend
from .config import BridgeProfile, available_profiles, get_profile


class BridgeService:
    def __init__(self, backend_name: str = "auto") -> None:
        self.backend = create_backend(backend_name)
        self.backend_name = backend_name

    def profiles(self) -> dict[str, BridgeProfile]:
        return available_profiles(mock=self.backend.name == "mock")

    def profile(self, name: str) -> BridgeProfile:
        return get_profile(name, mock=self.backend.name == "mock")

    def start(self, name: str, *, force: bool = False) -> dict[str, Any]:
        return self.backend.start(self.profile(name), force=force)

    def stop(self, *, disconnect: bool = False) -> dict[str, Any]:
        return self.backend.stop(disconnect=disconnect)

    def status(self) -> dict[str, Any]:
        return self.backend.status()

    def toggle(self, name: str) -> dict[str, Any]:
        profile = self.profile(name)
        if self.backend.status().get("active"):
            return self.backend.stop(disconnect=False)
        return self.backend.start(profile, force=True)

    def probe(self, name: str) -> dict[str, Any]:
        return self.backend.probe(self.profile(name))

    def doctor(self) -> dict[str, Any]:
        return self.backend.doctor()
