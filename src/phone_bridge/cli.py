from __future__ import annotations

import argparse
import subprocess
import sys
from typing import Any

from . import __version__
from .bridge import BridgeService
from .errors import PhoneBridgeError
from .updater import update
from .util import json_dumps


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="phone-bridge",
        description="Route un appel Bluetooth HFP vers un endpoint audio Linux (MVP CLI).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--backend",
        choices=("auto", "mock"),
        default="auto",
        help="auto utilise les outils Ubuntu réels; mock simule sans exécuter le système",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    start = commands.add_parser("start", help="Démarrer le routage d'un profil")
    start.add_argument("profile")
    start.add_argument("--force", action="store_true", help="Remplacer un autre bridge actif")

    stop = commands.add_parser("stop", help="Arrêter le routage et restaurer l'état")
    stop.add_argument("--disconnect", action="store_true", help="Déconnecter aussi les profils HFP")

    commands.add_parser("status", help="Afficher l'état du bridge")

    toggle = commands.add_parser("toggle", help="Démarrer si arrêté, arrêter si actif")
    toggle.add_argument("profile")

    commands.add_parser("profiles", help="Lister les profils configurés")

    probe = commands.add_parser("probe", help="Contrôler les préconditions sans modifier le système")
    probe.add_argument("profile")

    commands.add_parser("doctor", help="Vérifier Python et les outils du backend")

    update_parser = commands.add_parser("update", help="git pull --ff-only puis installation locale")
    update_parser.add_argument("--repo", help="Dépôt Git local à mettre à jour (défaut: installation ou source)")
    return parser


def _print(payload: Any) -> None:
    sys.stdout.write(json_dumps(payload))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "update":
            _print(update(args.repo))
            return 0
        service = BridgeService(args.backend)
        if args.command == "profiles":
            _print({name: profile.as_dict() for name, profile in service.profiles().items()})
            return 0
        if args.command == "start":
            _print(service.start(args.profile, force=args.force))
            return 0
        if args.command == "stop":
            _print(service.stop(disconnect=args.disconnect))
            return 0
        if args.command == "status":
            _print(service.status())
            return 0
        if args.command == "toggle":
            _print(service.toggle(args.profile))
            return 0
        if args.command == "probe":
            report = service.probe(args.profile)
            _print(report)
            return 0 if report.get("ok_for_live_attempt") else 3
        if args.command == "doctor":
            report = service.doctor()
            _print(report)
            return 0 if report.get("ok") else 2
    except (PhoneBridgeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Erreur: {exc}", file=sys.stderr)
        return 10
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
