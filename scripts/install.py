#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path


def atomic_write(path: Path, content: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
    temporary.write_text(content, encoding="utf-8")
    temporary.chmod(mode)
    os.replace(temporary, path)


def install(repo: Path, install_root: Path, bin_dir: Path) -> dict[str, str]:
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 minimum requis")
    repo = repo.resolve()
    if not (repo / "src" / "phone_bridge").is_dir():
        raise SystemExit(f"Arborescence Python introuvable dans {repo}")
    install_root = install_root.expanduser().resolve()
    bin_dir = bin_dir.expanduser().resolve()
    install_root.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(install_root / "repository.path", str(repo) + "\n", 0o600)
    current = install_root / "current"
    if current.exists() and not current.is_symlink():
        raise SystemExit(f"Refus de remplacer un répertoire existant: {current}")
    temporary_link = install_root / f".current.tmp-{os.getpid()}"
    try:
        temporary_link.unlink()
    except FileNotFoundError:
        pass
    temporary_link.symlink_to(repo, target_is_directory=True)
    os.replace(temporary_link, current)
    launcher = bin_dir / "phone-bridge"
    wrapper = f"#!/bin/sh\nexec {shlex.quote(str(repo / 'phone-bridge'))} \"$@\"\n"
    atomic_write(launcher, wrapper, 0o755)
    return {"repository": str(repo), "install_root": str(install_root), "launcher": str(launcher)}


def main() -> int:
    default_repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Installation utilisateur sans root de phone-bridge")
    parser.add_argument("--repo", type=Path, default=default_repo)
    parser.add_argument(
        "--install-root",
        type=Path,
        default=Path(os.environ.get("PHONE_BRIDGE_INSTALL_ROOT", Path.home() / ".local" / "share" / "phone-bridge")),
    )
    parser.add_argument(
        "--bin-dir",
        type=Path,
        default=Path(os.environ.get("PHONE_BRIDGE_BIN_DIR", Path.home() / ".local" / "bin")),
    )
    args = parser.parse_args()
    result = install(args.repo, args.install_root, args.bin_dir)
    print(f"phone-bridge installé: {result['launcher']}")
    print(f"Dépôt suivi pour update: {result['repository']}")
    print("Configuration utilisateur non modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
