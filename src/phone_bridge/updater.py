from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .errors import BackendError
from .paths import repository_path


def _git_directory(repository: Path) -> bool:
    process = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "--git-dir"],
        text=True,
        capture_output=True,
        timeout=15,
    )
    return process.returncode == 0


def update(repository: str | None = None) -> dict[str, Any]:
    try:
        repo = repository_path(repository)
    except FileNotFoundError as exc:
        raise BackendError(str(exc)) from exc
    if not repo.is_dir() or not _git_directory(repo):
        raise BackendError(f"Répertoire Git invalide: {repo}")
    environment = os.environ.copy()
    environment["GIT_TERMINAL_PROMPT"] = "0"
    try:
        pull = subprocess.run(
            ["git", "-C", str(repo), "pull", "--ff-only"],
            text=True,
            capture_output=True,
            timeout=120,
            env=environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackendError(f"Impossible d'exécuter git pull --ff-only: {exc}") from exc
    if pull.returncode != 0:
        raise BackendError(
            f"git pull --ff-only a échoué (code {pull.returncode}). "
            "Vérifier la branche, le remote et les droits; aucune réinstallation n'a été lancée."
        )
    installer = repo / "scripts" / "install.py"
    if not installer.is_file():
        raise BackendError(f"Installateur local absent après pull: {installer}")
    install_environment = environment.copy()
    install_environment["PHONE_BRIDGE_REPO"] = str(repo)
    try:
        installation = subprocess.run(
            [sys.executable, str(installer), "--repo", str(repo)],
            text=True,
            capture_output=True,
            timeout=120,
            env=install_environment,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackendError(f"Impossible d'exécuter l'installation locale: {exc}") from exc
    if installation.returncode != 0:
        detail = (installation.stderr or installation.stdout or "échec inconnu").strip()
        raise BackendError(f"Installation locale après pull a échoué: {detail}")
    return {
        "ok": True,
        "repository": str(repo),
        "pull": "git pull --ff-only réussi",
        "install": "installation locale utilisateur réussie",
        "configuration_modifiee": False,
        "state_modifie": False,
    }
