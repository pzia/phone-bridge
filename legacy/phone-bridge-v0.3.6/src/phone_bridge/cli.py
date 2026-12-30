from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .audio import audio_inventory
from .bluetooth import controller_snapshot, device_info, list_devices
from .bridge import probe, read_state, reconnect, reset, start, status, stop
from .config import AudioEndpointConfig, BridgeProfile, PhoneConfig, get_profile, load_profiles, save_profiles
from .doctor import collect, format_report
from .diagnostics import dual_sco_test
from .launcher import install_launcher, remove_launcher
from .util import default_install_root, json_dumps, normalize_mac, profiles_path


# AMBIENT LEGACY : Surface CLI historique argparse, avec commandes d'inventaire, profils, cycle de vie, diagnostic et update.
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="phone-bridge", description="Pont appel téléphone Bluetooth ↔ Linux ↔ endpoint audio PipeWire")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="Vérifier BlueZ, PipeWire et les outils")
    doctor.add_argument("--json", action="store_true")
    sub.add_parser("controllers", help="Afficher les contrôleurs Bluetooth et références matérielles")
    sub.add_parser("devices", help="Lister les périphériques Bluetooth connus")
    sub.add_parser("audio-endpoints", help="Lister les sources/sorties PipeWire utilisables comme endpoint audio")

    sub.add_parser("profile-list", help="Lister les profils")
    ps = sub.add_parser("profile-show", help="Afficher un profil"); ps.add_argument("name")
    pa = sub.add_parser("profile-add", help="Créer/remplacer un profil")
    pa.add_argument("name")
    pa.add_argument("--phone", required=True, help="MAC du téléphone Bluetooth")
    pa.add_argument("--phone-controller", default="auto")
    pa.add_argument("--audio", choices=["bluetooth", "pipewire"], help="Type de terminal audio")
    pa.add_argument("--device", help="MAC du terminal audio si --audio bluetooth")
    pa.add_argument("--audio-controller", default="auto")
    pa.add_argument("--input", help="Source PipeWire si --audio pipewire")
    pa.add_argument("--output", help="Sink PipeWire si --audio pipewire")
    pa.add_argument("--headset", help=argparse.SUPPRESS)  # compat CLI 0.1
    pa.add_argument("--latency-ms", type=int, default=80)
    pa.add_argument("--timeout", type=float, default=20)
    pa.add_argument("--disconnect-on-stop", action="store_true")
    pa.add_argument("--no-restore-defaults", action="store_true")
    pa.add_argument("--no-wideband", action="store_true")
    pa.add_argument("--no-set-defaults", action="store_true")
    pr = sub.add_parser("profile-remove", help="Supprimer un profil"); pr.add_argument("name")

    pb = sub.add_parser("probe", help="Probe non destructif d'un profil"); pb.add_argument("profile"); pb.add_argument("--json", action="store_true")
    st = sub.add_parser("start", help="Démarrer le bridge"); st.add_argument("profile"); st.add_argument("--force", action="store_true")
    sub.add_parser("status", help="Afficher l'état du bridge")
    sp = sub.add_parser("stop", help="Arrêter et restaurer le routage"); sp.add_argument("--disconnect", action="store_true")
    rc = sub.add_parser("reconnect", help="Déconnecter/reconnecter puis reconstruire le bridge"); rc.add_argument("profile"); rc.add_argument("--keep-connected", action="store_true")
    rs = sub.add_parser("reset", help="Nettoyer l'état contrôlé du bridge"); rs.add_argument("--disconnect", action="store_true")
    tg = sub.add_parser("toggle", help="Start si arrêté, stop si le même profil est actif"); tg.add_argument("profile")
    ds = sub.add_parser("dual-sco-test", help="Tester deux SCO/eSCO simultanés et produire un rapport texte")
    ds.add_argument("profile")
    ds.add_argument("--seconds", type=float, default=8.0, help="Durée minimale d’observation de la phase téléphone (2..60, défaut 8)")
    ds.add_argument("--output", type=Path, help="Fichier rapport .txt (défaut: ~/phone-bridge-dual-sco-*.txt)")
    ds.add_argument("--keep-raw", action="store_true", help="Conserver aussi la trace btsnoop brute (peut contenir des secrets Bluetooth)")
    ds.add_argument("--cvsd-only", action="store_true", help="Diagnostic A/B: désactiver temporairement mSBC dans WirePlumber et tester HFP en CVSD uniquement")

    li = sub.add_parser("launcher-install", help="Créer un lanceur .desktop pour un profil"); li.add_argument("profile")
    lr = sub.add_parser("launcher-remove", help="Supprimer le lanceur .desktop d'un profil"); lr.add_argument("profile")

    upd = sub.add_parser("self-update", help="Mettre à jour depuis un ZIP téléchargé")
    upd.add_argument("zip", type=Path); upd.add_argument("--sha256"); upd.add_argument("--allow-downgrade", action="store_true"); upd.add_argument("--allow-reinstall", action="store_true")
    upd.add_argument("--install-root", type=Path, default=default_install_root())
    sub.add_parser("config-path", help="Afficher le chemin profiles.toml")
    return p


def _project_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "VERSION").is_file() and (parent / "scripts" / "update_from_zip.py").is_file():
            return parent
    raise RuntimeError("Racine release introuvable")


def _profile(name: str) -> BridgeProfile:
    return get_profile(name)


# AMBIENT LEGACY : Convertit les paramètres de la CLI en modèle validé ; l'endpoint audio peut être Bluetooth ou PipeWire.
def _build_profile(args: argparse.Namespace) -> BridgeProfile:
    audio_type = args.audio
    device = args.device
    if args.headset and not audio_type:
        audio_type = "bluetooth"
        device = args.headset
    if not audio_type:
        raise ValueError("--audio bluetooth|pipewire est obligatoire")
    if audio_type == "bluetooth":
        if not device:
            raise ValueError("--device MAC est obligatoire avec --audio bluetooth")
        audio = AudioEndpointConfig(type="bluetooth", device=normalize_mac(device), controller=args.audio_controller)
    else:
        if not args.input or not args.output:
            raise ValueError("--input SOURCE et --output SINK sont obligatoires avec --audio pipewire")
        audio = AudioEndpointConfig(type="pipewire", input=args.input, output=args.output)
    return BridgeProfile(
        name=args.name,
        phone=PhoneConfig(normalize_mac(args.phone), args.phone_controller),
        audio=audio,
        latency_msec=args.latency_ms,
        connect_timeout_seconds=args.timeout,
        restore_defaults=not args.no_restore_defaults,
        disconnect_on_stop=args.disconnect_on_stop,
        prefer_wideband=not args.no_wideband,
        set_audio_defaults=not args.no_set_defaults,
    ).validate()


# AMBIENT LEGACY : Point d'entrée synchrone et traduction des résultats en codes de sortie ; traitement matériel indépendant de l'éditeur Ambient.
def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "doctor":
            report = collect(); print(json_dumps(report) if args.json else format_report(report)); return 0 if report["ok"] else 2
        if args.command == "controllers": print(json_dumps(controller_snapshot())); return 0
        if args.command == "devices":
            rows = []
            for item in list_devices():
                try: rows.append(device_info(item["mac"]).as_dict())
                except Exception: rows.append(item)
            print(json_dumps(rows)); return 0
        if args.command == "audio-endpoints": print(json_dumps(audio_inventory())); return 0
        if args.command == "config-path": print(profiles_path()); return 0
        if args.command == "profile-list": print(json_dumps({k: asdict(v) for k,v in load_profiles().items()})); return 0
        if args.command == "profile-show": print(json_dumps(asdict(_profile(args.name)))); return 0
        if args.command == "profile-add":
            profiles = load_profiles(); profiles[args.name] = _build_profile(args)
            path = save_profiles(profiles); print(f"Profil {args.name!r} enregistré dans {path}"); return 0
        if args.command == "profile-remove":
            profiles = load_profiles()
            if args.name not in profiles: raise ValueError(f"Profil {args.name!r} introuvable")
            del profiles[args.name]; save_profiles(profiles); print(f"Profil {args.name!r} supprimé"); return 0
        if args.command == "probe":
            payload = probe(_profile(args.profile)); print(json_dumps(payload)); return 0 if payload["ok_for_live_attempt"] else 3
        if args.command == "start": print(json_dumps(start(_profile(args.profile), force=args.force))); return 0
        if args.command == "status": print(json_dumps(status())); return 0
        if args.command == "stop": print(json_dumps(stop(disconnect=args.disconnect))); return 0
        if args.command == "reconnect": print(json_dumps(reconnect(_profile(args.profile), disconnect=not args.keep_connected))); return 0
        if args.command == "reset": print(json_dumps(reset(disconnect=args.disconnect))); return 0
        if args.command == "dual-sco-test":
            print(
                "Précondition multipoint: pendant ce test, déconnecter/ne pas sélectionner la liaison directe "
                "téléphone ↔ casque; Linux ne peut pas observer cette liaison distante.",
                file=sys.stderr,
            )
            payload = dual_sco_test(_profile(args.profile), seconds=args.seconds, output=args.output, keep_raw=args.keep_raw, cvsd_only=args.cvsd_only)
            print(json_dumps(payload))
            # 0.3.4 introduced staged captures; do not index the legacy single-capture schema.
            # Exit code 0 is reserved for a proven double-SCO PASS, 5 for invalid capture,
            # and 4 for every valid diagnostic result that is not a hardware PASS.
            result = str(payload.get("result") or "")
            if result == "INVALID_CAPTURE":
                return 5
            return 0 if result == "DOUBLE_SCO_PASS" else 4
        if args.command == "toggle":
            state = read_state()
            if state and state.get("profile") == args.profile and status().get("active"):
                print(json_dumps(stop(disconnect=False)))
            else:
                if state: stop(disconnect=False)
                print(json_dumps(start(_profile(args.profile), force=True)))
            return 0
        if args.command == "launcher-install": _profile(args.profile); print(install_launcher(args.profile)); return 0
        if args.command == "launcher-remove": print("removed" if remove_launcher(args.profile) else "not-found"); return 0
        if args.command == "self-update":
            updater = _project_root() / "scripts" / "update_from_zip.py"
            cmd = [sys.executable, str(updater), str(args.zip), "--install-root", str(args.install_root)]
            if args.sha256: cmd += ["--sha256", args.sha256]
            if args.allow_downgrade: cmd.append("--allow-downgrade")
            if args.allow_reinstall: cmd.append("--allow-reinstall")
            return subprocess.call(cmd)
    except (RuntimeError, ValueError, FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        print(f"Erreur: {exc}", file=sys.stderr)
        return 10
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
