from __future__ import annotations

import re
from pathlib import Path

from .util import xdg_data_home


def _slug(name: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9._-]+", "-", name).strip("-").lower()
    return value or "profile"


# AMBIENT LEGACY : Entrée desktop facultative : délègue à toggle, sans daemon ni capture audio.
def install_launcher(profile: str) -> Path:
    app_dir = xdg_data_home() / "applications"
    app_dir.mkdir(parents=True, exist_ok=True)
    target = app_dir / f"phone-bridge-{_slug(profile)}.desktop"
    content = f'''[Desktop Entry]
Type=Application
Name=Phone Bridge — {profile}
Comment=Activer ou arrêter le pont d'appel Bluetooth {profile}
Exec=phone-bridge toggle {profile}
Terminal=true
Icon=audio-headset
Categories=AudioVideo;Utility;
StartupNotify=false
'''
    target.write_text(content, encoding="utf-8")
    target.chmod(0o755)
    return target


def remove_launcher(profile: str) -> bool:
    target = xdg_data_home() / "applications" / f"phone-bridge-{_slug(profile)}.desktop"
    try:
        target.unlink()
        return True
    except FileNotFoundError:
        return False
