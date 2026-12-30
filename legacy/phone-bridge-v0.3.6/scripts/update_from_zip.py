#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

PROJECT_NAME = "phone-bridge"
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")
MAX_FILES = 10000
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def parse_version(value: str) -> tuple[int, int, int, str]:
    if not VERSION_RE.fullmatch(value):
        raise ValueError(f"Version invalide: {value!r}")
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", value)
    assert match
    return int(match.group(1)), int(match.group(2)), int(match.group(3)), match.group(4)


def safe_extract(zip_path: Path, destination: Path) -> None:
    with zipfile.ZipFile(zip_path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES:
            raise ValueError(f"Archive trop volumineuse: {len(infos)} fichiers")
        total = sum(info.file_size for info in infos)
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ValueError(f"Archive décompressée trop volumineuse: {total} octets")
        for info in infos:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Chemin dangereux: {info.filename}")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"Lien symbolique interdit: {info.filename}")
            target = (destination / Path(*path.parts)).resolve()
            root = destination.resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"Extraction hors destination: {info.filename}")
        archive.extractall(destination)


def locate_root(extracted: Path) -> Path:
    candidates = []
    for pyproject in extracted.rglob("pyproject.toml"):
        root = pyproject.parent
        if not (root / "VERSION").is_file() or not (root / "src" / "phone_bridge").is_dir():
            continue
        with pyproject.open("rb") as handle:
            payload = tomllib.load(handle)
        if payload.get("project", {}).get("name") == PROJECT_NAME:
            candidates.append(root)
    if len(candidates) != 1:
        raise ValueError(f"Le ZIP doit contenir exactement un projet {PROJECT_NAME}; trouvé: {len(candidates)}")
    return candidates[0]


def write_wrapper(bin_path: Path, install_root: Path) -> None:
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    temp = bin_path.with_suffix(".new")
    temp.write_text(f'''#!/usr/bin/env bash
set -euo pipefail
ROOT={str(install_root)!r}
export PYTHONPATH="$ROOT/current/src${{PYTHONPATH:+:$PYTHONPATH}}"
exec python3 -m phone_bridge "$@"
''', encoding="utf-8")
    temp.chmod(0o755)
    os.replace(temp, bin_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Mise à jour atomique phone-bridge depuis un ZIP")
    parser.add_argument("zip", type=Path)
    parser.add_argument("--install-root", type=Path, default=Path.home() / ".local/share/phone-bridge")
    parser.add_argument("--sha256")
    parser.add_argument("--allow-downgrade", action="store_true")
    parser.add_argument("--allow-reinstall", action="store_true")
    args = parser.parse_args()

    zip_path = args.zip.expanduser().resolve()
    if not zip_path.is_file():
        parser.error(f"ZIP introuvable: {zip_path}")
    actual_hash = sha256_file(zip_path)
    if args.sha256 and actual_hash.lower() != args.sha256.lower():
        raise SystemExit(f"SHA-256 incorrect. attendu={args.sha256} obtenu={actual_hash}")

    install_root = args.install_root.expanduser().resolve()
    releases = install_root / "releases"; releases.mkdir(parents=True, exist_ok=True)
    current = install_root / "current"
    current_version = None; previous_target = None
    if current.is_symlink():
        previous_target = os.readlink(current)
        if (current / "VERSION").is_file():
            current_version = (current / "VERSION").read_text().strip()

    # Refuser une mise à jour pendant un bridge actif: le code courant doit pouvoir effectuer le stop propre.
    bin_path = Path.home() / ".local/bin/phone-bridge"
    if bin_path.is_file() and current_version:
        status = subprocess.run([str(bin_path), "status"], text=True, capture_output=True)
        if status.returncode == 0:
            try:
                import json
                payload = json.loads(status.stdout)
                if payload.get("active"):
                    raise SystemExit("Bridge actif: exécuter `phone-bridge stop` avant la mise à jour.")
            except json.JSONDecodeError:
                pass

    with tempfile.TemporaryDirectory(prefix="phone-bridge-update-", dir=install_root) as temp_dir:
        extracted = Path(temp_dir) / "extracted"; extracted.mkdir()
        safe_extract(zip_path, extracted)
        root = locate_root(extracted)
        version = (root / "VERSION").read_text().strip()
        incoming = parse_version(version)
        with (root / "pyproject.toml").open("rb") as handle:
            declared = str(tomllib.load(handle).get("project", {}).get("version", ""))
        if declared != version:
            raise SystemExit(f"Versions incohérentes: VERSION={version}, pyproject={declared}")
        required = [root / "scripts/install.sh", root / "scripts/update_from_zip.py", root / "config/profiles.example.toml"]
        missing = [str(p.relative_to(root)) for p in required if not p.is_file()]
        if missing:
            raise SystemExit("Release incomplète: " + ", ".join(missing))
        if current_version:
            current_parsed = parse_version(current_version)
            if incoming == current_parsed and not args.allow_reinstall:
                print(f"Version {version} déjà active; archive validée, aucune modification.")
                print(f"ZIP SHA-256: {actual_hash}")
                return 0
            if incoming < current_parsed and not args.allow_downgrade:
                raise SystemExit(f"Refus du downgrade {current_version} -> {version}; utiliser --allow-downgrade")

        subprocess.run([sys.executable, "-m", "compileall", "-q", str(root / "src")], check=True)
        env = os.environ.copy(); env["PYTHONPATH"] = str(root / "src")
        subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(root / "tests"), "-q"], env=env, check=True)
        subprocess.run([sys.executable, "-m", "phone_bridge", "--version"], env=env, check=True, stdout=subprocess.PIPE, text=True)

        release = releases / version; staged = releases / f".{version}.staging-{os.getpid()}"
        if staged.exists(): shutil.rmtree(staged)
        shutil.copytree(root, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if release.exists(): shutil.rmtree(release)
        os.replace(staged, release)
        write_wrapper(bin_path, install_root)

        new_link = install_root / ".current.new"
        if new_link.exists() or new_link.is_symlink(): new_link.unlink()
        new_link.symlink_to(Path("releases") / version)
        os.replace(new_link, current)
        try:
            subprocess.run([str(bin_path), "--version"], check=True, stdout=subprocess.PIPE, text=True)
        except Exception:
            if previous_target:
                rollback = install_root / ".current.rollback"
                if rollback.exists() or rollback.is_symlink(): rollback.unlink()
                rollback.symlink_to(previous_target)
                os.replace(rollback, current)
            raise

    print(f"Mise à jour installée: {current_version or 'aucune'} -> {version}")
    print(f"ZIP SHA-256: {actual_hash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
