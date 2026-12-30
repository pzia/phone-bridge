from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .audio import card_profile_snapshot, ensure_hfp_profile, load_loopback, unload_module, wait_duplex_endpoints
from .bluetooth import HFP_AUDIO_GATEWAY_UUID, HFP_HANDSFREE_UUID, connect_profile, device_info
from .config import BridgeProfile
from .pipewire_native import phone_stream_nodes
from .util import command_exists, json_dumps, normalize_mac, run, xdg_config_home

_SYNC_COMPLETE_RE = re.compile(r"Synchronous Connect Complete")
_CONNECT_REQUEST_RE = re.compile(r"HCI Event: Connect Request")
_SETUP_SYNC_RE = re.compile(r"HCI Command: (?:Enhanced )?Setup Synchronous Connection")
_HANDLE_RE = re.compile(r"Handle:\s*(\d+)")
_ADDR_RE = re.compile(r"Address:\s*([0-9A-Fa-f:]{17})")
_STATUS_RE = re.compile(r"Status:\s*(.+)")
_LINK_TYPE_RE = re.compile(r"Link type:\s*(.+)")
_SCO_RE = re.compile(r"([<>]) SCO Data (RX|TX): Handle (\d+)")
_DISCONNECT_RE = re.compile(r"Disconnect Complete")
_TOP_LEVEL_RE = re.compile(r"^[<>@] ")


# AMBIENT LEGACY : Délimite un événement btmon jusqu'au prochain bloc de premier niveau ; évite d'emprunter l'adresse suivante.
def _event_block(lines: list[str], index: int) -> list[str]:
    """Return one btmon top-level event/command block without bleeding into the next one."""
    end = index + 1
    while end < len(lines) and not _TOP_LEVEL_RE.match(lines[end]):
        end += 1
    return lines[index:end]


def _first_match(block: list[str], regex: re.Pattern[str]) -> re.Match[str] | None:
    return next((match for item in block if (match := regex.search(item))), None)


def _event_status(block: list[str]) -> str:
    match = _first_match(block, _STATUS_RE)
    return match.group(1).strip() if match else "unknown"


def _event_address(block: list[str]) -> str | None:
    match = _first_match(block, _ADDR_RE)
    return normalize_mac(match.group(1)) if match else None


def _event_handle(block: list[str]) -> int | None:
    match = _first_match(block, _HANDLE_RE)
    return int(match.group(1)) if match else None


def _event_link_type(block: list[str]) -> str | None:
    match = _first_match(block, _LINK_TYPE_RE)
    return match.group(1).strip() if match else None


def _is_success(status_text: str) -> bool:
    return status_text.lower().startswith("success")


# AMBIENT LEGACY : Analyse textuelle HCI : associe handles/adresses, suit les connexions synchrones et déconnexions, distingue requêtes et succès. Une liaison ACL seule ne compte pas.
def summarize_btmon(
    text: str,
    phone_mac: str,
    audio_mac: str,
    *,
    initial_active_addresses: set[str] | None = None,
    initial_handle_to_addr: dict[int, str] | None = None,
) -> dict[str, Any]:
    phone_mac = normalize_mac(phone_mac)
    audio_mac = normalize_mac(audio_mac)
    lines = text.splitlines()
    handle_to_addr: dict[int, str] = {
        int(handle): normalize_mac(addr) for handle, addr in (initial_handle_to_addr or {}).items()
    }
    active_addresses: set[str] = {normalize_mac(addr) for addr in (initial_active_addresses or set())}
    active_addresses.update(handle_to_addr.values())
    sync_requests: list[dict[str, Any]] = []
    sync_events: list[dict[str, Any]] = []
    disconnect_events: list[dict[str, Any]] = []
    controller_failures: list[dict[str, Any]] = []
    packet_counts: dict[int, dict[str, int]] = {}
    simultaneous = phone_mac in active_addresses and audio_mac in active_addresses
    selected_lines: list[str] = []

    for i, line in enumerate(lines):
        request_kind = None
        if _CONNECT_REQUEST_RE.search(line):
            request_kind = "remote_connect_request"
        elif _SETUP_SYNC_RE.search(line):
            request_kind = "local_setup_command"
        if request_kind:
            block = _event_block(lines, i)
            link_type = _event_link_type(block) or "SCO/eSCO"
            addr = _event_address(block)
            # Setup Synchronous Connection is unambiguously a synchronous-link request even
            # when btmon does not repeat the link type in that command block.
            if request_kind == "local_setup_command" or "sco" in link_type.lower():
                event = {
                    "address": addr,
                    "link_type": link_type,
                    "kind": request_kind,
                    "line_index": i,
                }
                sync_requests.append(event)
                selected_lines += block

        if _SYNC_COMPLETE_RE.search(line):
            block = _event_block(lines, i)
            status_text = _event_status(block)
            handle = _event_handle(block)
            addr = _event_address(block)
            link_type = _event_link_type(block)
            event = {
                "status": status_text,
                "handle": handle,
                "address": addr,
                "link_type": link_type,
                "line_index": i,
            }
            sync_events.append(event)
            selected_lines += block
            if handle is not None and addr and _is_success(status_text):
                handle_to_addr[handle] = addr
                active_addresses.add(addr)
                if phone_mac in active_addresses and audio_mac in active_addresses:
                    simultaneous = True
            elif not _is_success(status_text):
                controller_failures.append({"kind": "synchronous_connect", **event})

        sco = _SCO_RE.search(line)
        if sco:
            handle = int(sco.group(3))
            direction = sco.group(2).lower()
            packet_counts.setdefault(handle, {"rx": 0, "tx": 0})[direction] += 1

        if _DISCONNECT_RE.search(line):
            block = _event_block(lines, i)
            handle = _event_handle(block)
            addr = _event_address(block) or handle_to_addr.get(handle or -1)
            reason = next((item.split("Reason:", 1)[1].strip() for item in block if "Reason:" in item), None)
            event = {"handle": handle, "address": addr, "reason": reason, "line_index": i}
            disconnect_events.append(event)
            if addr:
                active_addresses.discard(addr)
            if handle is not None and handle in handle_to_addr:
                selected_lines += block

    failure_terms = (
        "no resources",
        "limited resources",
        "command disallowed",
        "connection rejected",
        "rejected due",
        "hardware failure",
        "memory capacity exceeded",
        "connection timeout",
        "unsupported feature",
        "failed to establish",
    )
    for i, line in enumerate(lines):
        lower = line.lower()
        if any(term in lower for term in failure_terms) and "link key" not in lower:
            block = _event_block(lines, i) if _TOP_LEVEL_RE.match(line) else [line]
            item = {
                "kind": "controller",
                "line": line.strip(),
                "line_index": i,
            }
            if item not in controller_failures:
                controller_failures.append(item)
            selected_lines += block

    packets_by_address: dict[str, dict[str, int]] = {}
    for handle, counts in packet_counts.items():
        addr = handle_to_addr.get(handle, f"handle:{handle}")
        dest = packets_by_address.setdefault(addr, {"rx": 0, "tx": 0})
        dest["rx"] += counts["rx"]
        dest["tx"] += counts["tx"]

    seen: set[str] = set()
    excerpt: list[str] = []
    for line in selected_lines:
        lower = line.lower()
        if "link key:" in lower or "ltk:" in lower or "irk:" in lower:
            continue
        if line not in seen:
            seen.add(line)
            excerpt.append(line)

    successful_addresses = {
        event["address"]
        for event in sync_events
        if event.get("address") and _is_success(str(event.get("status", "")))
    }

    return {
        "phone": phone_mac,
        "audio": audio_mac,
        "initial_active_addresses": sorted({normalize_mac(addr) for addr in (initial_active_addresses or set())}),
        "simultaneous_sco_observed": simultaneous,
        "sync_requests": sync_requests,
        "sync_events": sync_events,
        "successful_sync_addresses": sorted(successful_addresses),
        "disconnect_events": disconnect_events,
        "controller_failures": controller_failures,
        "sco_packets_by_address": packets_by_address,
        "active_addresses_final": sorted(active_addresses),
        "handle_to_address": {str(k): v for k, v in sorted(handle_to_addr.items())},
        "excerpt": excerpt,
    }


def _sudo_prefix(*, non_interactive: bool = False) -> list[str]:
    if os.geteuid() == 0:
        return []
    return ["sudo", "-n"] if non_interactive else ["sudo"]


# AMBIENT LEGACY : Authentification interactive avant le lancement non interactif de la capture privilégiée ; à ne jamais appeler en CI.
def _validate_sudo() -> None:
    if os.geteuid() == 0:
        return
    auth = subprocess.run(["sudo", "-v"])
    if auth.returncode != 0:
        raise RuntimeError("sudo est requis pour capturer btmon")


# AMBIENT LEGACY : Arrête le groupe du moniteur pour vider la capture avant décodage.
def _stop_capture(proc: subprocess.Popen[Any]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGINT)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=2)



# AMBIENT LEGACY : Répertoire temporaire privé ; trace brute potentiellement sensible.
def _allocate_btmon_capture() -> tuple[Path, Path, Path]:
    """Allocate a private /tmp directory so sudo btmon can write like a manual capture."""
    capture_dir = Path(tempfile.mkdtemp(prefix=f"phone-bridge-btmon-{os.getuid()}-", dir="/tmp"))
    capture_dir.chmod(0o700)
    return capture_dir, capture_dir / "capture.btsnoop", capture_dir / "btmon.stderr"


def _read_text_quiet(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except FileNotFoundError:
        return ""


def _cleanup_capture_dir(capture_dir: Path) -> None:
    # The user owns capture_dir; directory ownership is sufficient to unlink
    # root-owned files created inside it by sudo btmon.
    if capture_dir.exists():
        shutil.rmtree(capture_dir, ignore_errors=True)

def _decode_btsnoop(raw_path: Path) -> tuple[str, int, str]:
    cmd = [*_sudo_prefix(non_interactive=True), "btmon", "-r", str(raw_path)]
    decoded = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    return decoded.stdout, decoded.returncode, decoded.stderr.strip()


# AMBIENT LEGACY : Une capture exploitable exige plus qu'un header btsnoop et des événements HCI décodés.
def _capture_valid(raw_path: Path, decoded_text: str, decoder_returncode: int) -> tuple[bool, int]:
    try:
        size = raw_path.stat().st_size
    except FileNotFoundError:
        return False, 0
    # A btsnoop header alone is 16 bytes. Require at least one decoded top-level btmon event as well.
    has_event = any(_TOP_LEVEL_RE.match(line) for line in decoded_text.splitlines())
    return bool(size > 16 and decoder_returncode == 0 and has_event), size


def _copy_raw_as_user(raw_path: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0:
        shutil.copyfile(raw_path, destination)
    else:
        # btmon was started through sudo, so the btsnoop may be root-owned. Stream it into a user-owned file.
        with destination.open("wb") as out:
            subprocess.run(["sudo", "-n", "cat", str(raw_path)], stdout=out, check=True)
    destination.chmod(0o600)


def _interpret(summary: dict[str, Any], capture_valid: bool) -> tuple[str, str]:
    """Legacy single-capture interpretation kept for library/tests compatibility."""
    if not capture_valid:
        return (
            "INVALID_CAPTURE",
            "CAPTURE INVALIDE: aucune trace HCI btmon exploitable; aucun verdict double-SCO n'est rendu",
        )
    if summary["simultaneous_sco_observed"]:
        return "PASS", "PASS: deux transports SCO/eSCO ont été observés simultanément"

    successful = set(summary.get("successful_sync_addresses", []))
    phone = summary["phone"]
    audio = summary["audio"]
    if phone in successful and audio in successful:
        return (
            "FAIL",
            "FAIL: les deux transports SCO/eSCO ont été créés, mais jamais observés simultanément",
        )
    if summary.get("controller_failures"):
        return (
            "FAIL",
            "FAIL: le contrôleur/HCI a signalé un échec pendant l'établissement des transports; voir controller_failures",
        )
    if successful:
        return (
            "FAIL",
            "FAIL: un seul côté SCO/eSCO a été établi avec succès; le second n'a pas été observé",
        )
    return (
        "INCONCLUSIVE",
        "INCONCLUSIF: capture valide mais aucun établissement SCO/eSCO réussi n'a été identifié",
    )


# AMBIENT LEGACY : Verdict en deux phases : la capture invalide n'est jamais un échec matériel. Distingue absence de demande, rejet, non-achèvement et perte du premier SCO.
def _interpret_sequential(
    headset_summary: dict[str, Any],
    headset_capture_valid: bool,
    second_summary: dict[str, Any] | None,
    second_capture_valid: bool | None,
) -> tuple[str, str]:
    """Classify the staged hardware test without over-interpreting a missing request."""
    audio = headset_summary["audio"]
    if not headset_capture_valid:
        return (
            "INVALID_CAPTURE",
            "CAPTURE INVALIDE pendant la phase Shokz: aucun verdict matériel n'est rendu",
        )
    if audio not in set(headset_summary.get("successful_sync_addresses", [])):
        return (
            "HEADSET_SCO_NOT_ESTABLISHED",
            "Le Bluetooth PC↔casque peut être connecté, mais aucun SCO/eSCO HFP du casque n'a été confirmé avant de toucher au téléphone",
        )
    if second_summary is None or second_capture_valid is None:
        return (
            "INVALID_CAPTURE",
            "La phase téléphone n'a pas produit de capture exploitable; aucun verdict double-SCO n'est rendu",
        )
    if not second_capture_valid:
        return (
            "INVALID_CAPTURE",
            "CAPTURE INVALIDE pendant la phase téléphone: aucun verdict double-SCO n'est rendu",
        )
    if second_summary.get("simultaneous_sco_observed"):
        return (
            "DOUBLE_SCO_PASS",
            "PASS: le SCO/eSCO Shokz était déjà actif puis le SCO/eSCO téléphone a été établi sans faire tomber le premier",
        )

    phone = second_summary["phone"]
    phone_requests = [item for item in second_summary.get("sync_requests", []) if item.get("address") == phone]
    phone_events = [item for item in second_summary.get("sync_events", []) if item.get("address") == phone]
    phone_success = [item for item in phone_events if _is_success(str(item.get("status", "")))]
    phone_failures = [item for item in phone_events if not _is_success(str(item.get("status", "")))]

    if phone_success:
        return (
            "SECOND_SCO_DROPPED_FIRST",
            "Le second SCO/eSCO a réussi, mais le SCO/eSCO Shokz n'était plus actif à cet instant: le premier transport a été abandonné avant/pendant l'établissement du second",
        )
    if phone_requests and (phone_failures or second_summary.get("controller_failures")):
        return (
            "SECOND_SCO_REJECTED",
            "Une demande de second SCO/eSCO téléphone a été observée puis rejetée/échouée au niveau HCI; voir sync_events et controller_failures",
        )
    if phone_requests:
        return (
            "SECOND_SCO_NOT_COMPLETED",
            "Une demande de second SCO/eSCO téléphone a été observée, mais aucune complétion réussie ni rejet HCI explicite n'a été capturé",
        )
    return (
        "SECOND_SCO_NOT_REQUESTED",
        "Le SCO/eSCO Shokz était confirmé actif, mais aucune demande de second SCO/eSCO téléphone n'a été observée",
    )


def _load_pulse_module(module: str, *args: str) -> int:
    proc = run(["pactl", "load-module", module, *args], timeout=15)
    if proc.returncode != 0:
        raise RuntimeError(f"Chargement {module} impossible: {(proc.stderr or proc.stdout).strip()}")
    try:
        return int(proc.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Identifiant {module} inattendu: {proc.stdout!r}") from exc


# AMBIENT LEGACY : Force une activité silencieuse via modules Pulse temporaires pour provoquer le premier SCO sans lire la conversation.
def _start_headset_sco_probe(profile: BridgeProfile) -> dict[str, Any]:
    """Keep the existing BT link and force only HFP/SCO activity with silent audio."""
    audio_mac = str(profile.audio.device)
    before = device_info(audio_mac)
    connect_step = connect_profile(audio_mac, HFP_HANDSFREE_UUID, profile.audio.controller)
    endpoints = wait_duplex_endpoints(
        audio_mac,
        profile.connect_timeout_seconds,
        prefer_wideband=profile.prefer_wideband,
    )
    null_name = f"phone_bridge_sco_probe_{os.getpid()}"
    null_module = None
    loopback_module = None
    try:
        # The null sink monitor produces silence. Sending that silence to the headset sink
        # activates the HFP transport without audible test tones or microphone feedback.
        null_module = _load_pulse_module(
            "module-null-sink",
            f"sink_name={null_name}",
            "rate=16000",
            "channels=1",
        )
        time.sleep(0.2)
        loopback_module = load_loopback(f"{null_name}.monitor", endpoints["sink"].name, 20)
        return {
            "bluetooth_connected_before": before.connected,
            "connect_profile": connect_step,
            "source": endpoints["source"].name,
            "sink": endpoints["sink"].name,
            "activation": f"{null_name}.monitor -> {endpoints['sink'].name}",
            "null_sink_name": null_name,
            "null_module": null_module,
            "loopback_module": loopback_module,
        }
    except Exception:
        if loopback_module is not None:
            unload_module(loopback_module)
        if null_module is not None:
            unload_module(null_module)
        raise


# AMBIENT LEGACY : Nettoie seulement les modules temporaires propres au diagnostic.
def _stop_headset_sco_probe(probe: dict[str, Any] | None) -> None:
    if not probe:
        return
    loopback = probe.get("loopback_module")
    null_module = probe.get("null_module")
    if loopback is not None:
        try:
            unload_module(int(loopback))
        except Exception:
            pass
    if null_module is not None:
        try:
            unload_module(int(null_module))
        except Exception:
            pass


# AMBIENT LEGACY : Capture btsnoop binaire et stderr ; groupe de processus séparé en conservant la session/TTY sudo.
def _start_btmon_capture() -> dict[str, Any]:
    capture_dir, raw_path, stderr_path = _allocate_btmon_capture()
    cmd = [*_sudo_prefix(non_interactive=True), "btmon", "-w", str(raw_path)]
    stderr_handle = stderr_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=stderr_handle,
        # Separate process group, same session/TTY: sudo -v remains valid and killpg is safe.
        process_group=0,
    )
    time.sleep(0.9)
    if proc.poll() is not None:
        stderr_handle.flush()
        reason = _read_text_quiet(stderr_path)
        stderr_handle.close()
        detail = f": {reason}" if reason else " (aucun message stderr)"
        _cleanup_capture_dir(capture_dir)
        raise RuntimeError(
            f"btmon s'est arrêté prématurément (code {proc.returncode}){detail}; commande={' '.join(cmd)}"
        )
    return {
        "dir": capture_dir,
        "raw": raw_path,
        "stderr": stderr_path,
        "stderr_handle": stderr_handle,
        "proc": proc,
        "cmd": cmd,
    }


# AMBIENT LEGACY : Arrêt, décodage, validation et métadonnées ; aucune interprétation matérielle sans capture valide.
def _finish_btmon_capture(capture: dict[str, Any]) -> dict[str, Any]:
    _stop_capture(capture["proc"])
    capture["stderr_handle"].close()
    decoded_text, decoder_returncode, decoder_stderr = _decode_btsnoop(capture["raw"])
    valid_capture, raw_bytes = _capture_valid(capture["raw"], decoded_text, decoder_returncode)
    return {
        "decoded": decoded_text,
        "capture_valid": valid_capture,
        "raw_bytes": raw_bytes,
        "decoded_lines": len(decoded_text.splitlines()),
        "decoder_returncode": decoder_returncode,
        "decoder_stderr": decoder_stderr or None,
        "btmon_stderr": _read_text_quiet(capture["stderr"]) or None,
    }


def _successful_handle_for(summary: dict[str, Any], address: str) -> int | None:
    address = normalize_mac(address)
    for event in reversed(summary.get("sync_events", [])):
        if event.get("address") == address and _is_success(str(event.get("status", ""))):
            handle = event.get("handle")
            return int(handle) if handle is not None else None
    return None



def _wireplumber_version() -> dict[str, Any]:
    """Return the running WirePlumber CLI version without assuming a configuration generation."""
    proc = run(["wireplumber", "--version"], timeout=10)
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    match = re.search(r"(?:wireplumber\s+)?(\d+)\.(\d+)\.(\d+)", text, re.IGNORECASE)
    if not match:
        return {"raw": text or None, "major": None, "minor": None, "patch": None}
    return {
        "raw": text or None,
        "major": int(match.group(1)),
        "minor": int(match.group(2)),
        "patch": int(match.group(3)),
    }


def _restart_wireplumber() -> dict[str, Any]:
    proc = run(["systemctl", "--user", "restart", "wireplumber"], timeout=20)
    if proc.returncode != 0:
        raise RuntimeError(
            "Redémarrage WirePlumber impossible: " + ((proc.stderr or proc.stdout).strip() or f"code {proc.returncode}")
        )
    time.sleep(1.2)
    return {"returncode": proc.returncode}


# AMBIENT LEGACY : Expérience A/B intrusive : override WirePlumber utilisateur selon version et redémarrage, jamais un changement par défaut de V2.
def _apply_cvsd_only_override() -> dict[str, Any]:
    """Temporarily disable mSBC for the user's WirePlumber instance.

    WirePlumber 0.4 uses Lua fragments; 0.5+ uses wireplumber.conf.d. The caller
    must restore the returned state in a finally block. This is deliberately
    user-scoped and never touches /etc.
    """
    version = _wireplumber_version()
    major = version.get("major")
    minor = version.get("minor")
    if major is None:
        raise RuntimeError("Version WirePlumber indéterminable; --cvsd-only refusé par sécurité")
    if (major, minor or 0) < (0, 5):
        path = xdg_config_home() / "wireplumber" / "bluetooth.lua.d" / "99-phone-bridge-cvsd-only.lua"
        content = (
            '-- Temporary phone-bridge diagnostic override; automatically restored.\n'
            'bluez_monitor.properties["bluez5.enable-msbc"] = false\n'
        )
        syntax = "wireplumber-0.4-lua"
    else:
        path = xdg_config_home() / "wireplumber" / "wireplumber.conf.d" / "99-phone-bridge-cvsd-only.conf"
        content = (
            '# Temporary phone-bridge diagnostic override; automatically restored.\n'
            'monitor.bluez.properties = {\n'
            '  bluez5.enable-msbc = false\n'
            '}\n'
        )
        syntax = "wireplumber-0.5-conf"
    previous_exists = path.exists()
    previous_bytes = path.read_bytes() if previous_exists else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)
    try:
        restart = _restart_wireplumber()
    except Exception:
        if previous_exists and previous_bytes is not None:
            path.write_bytes(previous_bytes)
        else:
            path.unlink(missing_ok=True)
        raise
    return {
        "requested": True,
        "wireplumber_version": version,
        "syntax": syntax,
        "path": str(path),
        "previous_file_existed": previous_exists,
        "previous_bytes": previous_bytes,
        "restart_after_apply": restart,
        "restored": False,
    }


# AMBIENT LEGACY : Restaure le fichier antérieur (ou le retire s'il n'existait pas), puis relance WirePlumber.
def _restore_cvsd_only_override(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not state:
        return None
    path = Path(str(state["path"]))
    previous_exists = bool(state.get("previous_file_existed"))
    previous_bytes = state.get("previous_bytes")
    try:
        if previous_exists and isinstance(previous_bytes, (bytes, bytearray)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(previous_bytes))
        else:
            path.unlink(missing_ok=True)
        restart = _restart_wireplumber()
        state["restore_restart"] = restart
        state["restored"] = True
        state["restore_error"] = None
    except Exception as exc:
        state["restored"] = False
        state["restore_error"] = str(exc)
    return state


def _public_override_state(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not state:
        return None
    return {k: v for k, v in state.items() if k != "previous_bytes"}


# AMBIENT LEGACY : Fenêtre temporelle de la seconde phase et filtrage des messages audio ; le résultat peut contenir des identifiants privés.
def _collect_audio_journal(since_epoch: float, until_epoch: float, phone_mac: str, audio_mac: str) -> dict[str, Any]:
    """Collect a compact user-journal slice around the phone HFP phase."""
    cmd = [
        "journalctl", "--user", "-u", "wireplumber", "-u", "pipewire", "-u", "pipewire-pulse",
        "--since", f"@{int(since_epoch)}", "--until", f"@{int(until_epoch) + 1}",
        "--no-pager", "-o", "short-iso-precise",
    ]
    proc = run(cmd, timeout=20)
    raw = proc.stdout or ""
    phone_forms = {normalize_mac(phone_mac).lower(), normalize_mac(phone_mac).replace(":", "_").lower()}
    audio_forms = {normalize_mac(audio_mac).lower(), normalize_mac(audio_mac).replace(":", "_").lower()}
    terms = (
        "bluez", "bluetooth", "sco", "esco", "hfp", "hsp", "rfcomm", "bcs", "msbc", "cvsd",
        "transport", "audio-gateway", "headset", "native", "error", "fail", "profile",
    )
    selected: list[str] = []
    for line in raw.splitlines():
        low = line.lower()
        if any(term in low for term in terms) or any(form in low for form in phone_forms | audio_forms):
            selected.append(line)
    # Keep the tail if the slice is unexpectedly noisy; errors near teardown remain useful.
    if len(selected) > 400:
        selected = selected[-400:]
    return {
        "returncode": proc.returncode,
        "stderr": (proc.stderr or "").strip() or None,
        "since_epoch": round(since_epoch, 3),
        "until_epoch": round(until_epoch, 3),
        "matched_lines": selected,
        "matched_count": len(selected),
    }


def _phone_audio_snapshot(mac: str) -> dict[str, Any]:
    """Passive view of the phone audio policy; safe to call repeatedly during a test."""
    snapshot: dict[str, Any] = {"at_monotonic": round(time.monotonic(), 3)}
    try:
        card = card_profile_snapshot(mac)
        snapshot["card_visible"] = bool(card.get("visible"))
        snapshot["card"] = card.get("card")
        snapshot["active_profile"] = card.get("active_profile")
    except Exception as exc:
        snapshot["card_error"] = str(exc)
        snapshot["card_visible"] = False
        snapshot["active_profile"] = None
    try:
        nodes = phone_stream_nodes(mac)
        downlink = nodes.get("downlink")
        uplink = nodes.get("uplink")
        snapshot["downlink"] = downlink.name if downlink else None
        snapshot["downlink_state"] = downlink.state if downlink else None
        snapshot["uplink"] = uplink.name if uplink else None
        snapshot["uplink_state"] = uplink.state if uplink else None
    except Exception as exc:
        snapshot["pipewire_error"] = str(exc)
        snapshot["downlink"] = None
        snapshot["uplink"] = None
    return snapshot


def _state_signature(snapshot: dict[str, Any]) -> tuple[Any, ...]:
    return (
        snapshot.get("card_visible"), snapshot.get("active_profile"),
        snapshot.get("downlink"), snapshot.get("downlink_state"),
        snapshot.get("uplink"), snapshot.get("uplink_state"),
        snapshot.get("card_error"), snapshot.get("pipewire_error"),
    )


# AMBIENT LEGACY : N'active que le profil téléphone et observe la progression ; ne repasse pas par bridge.start() qui pourrait perturber le premier SCO.
def _probe_phone_hfp(profile: BridgeProfile, *, seconds: float) -> dict[str, Any]:
    """Activate only the phone HFP side while the headset SCO probe stays untouched.

    This intentionally does not call bridge.start(): the hardware test must not re-prepare
    the headset or create routing links before we know whether a second SCO reaches HCI.
    """
    phone_mac = normalize_mac(profile.phone.device)
    before = device_info(phone_mac)
    connect_step: dict[str, Any] | None = None
    connect_error: str | None = None
    profile_attempts: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    last_sig: tuple[Any, ...] | None = None
    streams_seen = False
    started = time.monotonic()
    # Keep the old 20s opportunity to materialize HFP-AG streams, but never shorter than
    # the user-requested observation interval.
    deadline = started + max(float(seconds), float(profile.connect_timeout_seconds))

    try:
        connect_step = connect_profile(phone_mac, HFP_AUDIO_GATEWAY_UUID, profile.phone.controller)
    except Exception as exc:
        connect_error = str(exc)

    while time.monotonic() < deadline:
        try:
            profile_result = ensure_hfp_profile(
                phone_mac, prefer_wideband=profile.prefer_wideband, role="phone"
            )
            # Record only changes in profile outcome to keep reports compact.
            if not profile_attempts or profile_attempts[-1] != profile_result:
                profile_attempts.append(profile_result)
        except Exception as exc:
            profile_result = {"changed": False, "reason": "exception", "error": str(exc)}
            if not profile_attempts or profile_attempts[-1] != profile_result:
                profile_attempts.append(profile_result)

        sample = _phone_audio_snapshot(phone_mac)
        sample["elapsed_seconds"] = round(time.monotonic() - started, 3)
        sig = _state_signature(sample)
        if sig != last_sig:
            history.append(sample)
            last_sig = sig
        if sample.get("downlink") and sample.get("uplink"):
            streams_seen = True
        # If the streams appeared, keep observing for at least the requested seconds from
        # the beginning so btmon has a chance to capture the SCO request/completion.
        if streams_seen and time.monotonic() - started >= seconds:
            break
        time.sleep(0.25)

    try:
        after = device_info(phone_mac)
        after_dict: dict[str, Any] | None = after.as_dict()
    except Exception as exc:
        after_dict = {"error": str(exc)}

    final_snapshot = _phone_audio_snapshot(phone_mac)
    if not history or _state_signature(history[-1]) != _state_signature(final_snapshot):
        final_snapshot["elapsed_seconds"] = round(time.monotonic() - started, 3)
        history.append(final_snapshot)

    return {
        "bluez_device_before": before.as_dict(),
        "bluez_device_after": after_dict,
        "connect_profile": connect_step,
        "connect_profile_error": connect_error,
        "profile_attempts": profile_attempts,
        "audio_state_history": history,
        "phone_streams_seen": streams_seen,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }


# AMBIENT LEGACY : Extrait les marqueurs RFCOMM/HFP et l'intégralité des choix codec +BCS/AT+BCS ; le dernier choix peut différer du premier.
def summarize_phone_control(text: str, phone_mac: str) -> dict[str, Any]:
    """Extract non-secret control-plane clues from the phone phase btmon text.

    HFP payloads are often printed as ASCII beside their hex dump; this reports only
    protocol markers and short sanitized lines, never pairing keys.
    """
    phone_mac = normalize_mac(phone_mac)
    lines = text.splitlines()
    acl_events: list[dict[str, Any]] = []
    markers: list[str] = []
    excerpt: list[str] = []
    hfp_tokens = (
        "AT+BRSF", "+BRSF:", "AT+BAC", "AT+CIND", "AT+CMER", "AT+CHLD",
        "AT+BCC", "+BCS:", "AT+BCS=", "RFCOMM:",
    )

    for i, line in enumerate(lines):
        if "HCI Event: Connect Complete" in line:
            block = _event_block(lines, i)
            addr = _event_address(block)
            if addr == phone_mac:
                acl_events.append({
                    "status": _event_status(block),
                    "handle": _event_handle(block),
                    "address": addr,
                    "line_index": i,
                })
                excerpt.extend(block)
        for token in hfp_tokens:
            if token in line:
                if token not in markers:
                    markers.append(token)
                clean = line.strip()
                lower = clean.lower()
                if "link key:" not in lower and "ltk:" not in lower and "irk:" not in lower:
                    excerpt.append(clean)
                break

    # Record the complete HFP codec sequence in order. Codec 1 = CVSD, 2 = mSBC.
    codec_sequence: list[dict[str, Any]] = []
    for i, line in enumerate(lines):
        for marker_name, pattern in (
            ("gateway_select", re.compile(r"\+BCS:\s*([12])")),
            ("handsfree_ack", re.compile(r"AT\+BCS=([12])")),
        ):
            match = pattern.search(line)
            if match:
                codec_id = int(match.group(1))
                codec_sequence.append({
                    "line_index": i,
                    "marker": marker_name,
                    "codec_id": codec_id,
                    "codec": "mSBC" if codec_id == 2 else "CVSD",
                })
                break
    selected_codec_events = [item for item in codec_sequence if item["marker"] == "handsfree_ack"] or codec_sequence
    codec_selected_initial = selected_codec_events[0]["codec"] if selected_codec_events else None
    codec_selected_final = selected_codec_events[-1]["codec"] if selected_codec_events else None
    codec_switch_observed = len({item["codec"] for item in selected_codec_events}) > 1
    # Deduplicate while retaining order.
    seen: set[str] = set()
    safe_excerpt: list[str] = []
    for line in excerpt:
        if line not in seen:
            seen.add(line)
            safe_excerpt.append(line)

    return {
        "phone_acl_connect_events": acl_events,
        "hfp_control_markers_observed": markers,
        "hfp_control_observed_in_phase": any(token != "RFCOMM:" for token in markers),
        "rfcomm_observed_in_phase": "RFCOMM:" in markers,
        "codec_negotiation_observed": bool(codec_sequence),
        "codec_selected": codec_selected_final,
        "codec_selected_initial": codec_selected_initial,
        "codec_selected_final": codec_selected_final,
        "codec_switch_observed": codec_switch_observed,
        "codec_sequence": codec_sequence,
        "excerpt": safe_excerpt[:120],
    }


# AMBIENT LEGACY : Localise la dernière couche observée avant SCO ; l'absence d'un marqueur dans la fenêtre n'est pas la preuve de son absence absolue.
def _phone_stage_summary(phone_probe: dict[str, Any] | None, phone_control: dict[str, Any] | None,
                         second_summary: dict[str, Any] | None) -> dict[str, Any]:
    probe = phone_probe or {}
    control = phone_control or {}
    samples = probe.get("audio_state_history") or []
    before_connected = bool((probe.get("bluez_device_before") or {}).get("connected"))
    after_connected = bool((probe.get("bluez_device_after") or {}).get("connected"))
    card_seen = any(bool(item.get("card_visible")) for item in samples)
    ag_profile_seen = any("audio-gateway" in str(item.get("active_profile") or "").lower() for item in samples)
    streams_seen = bool(probe.get("phone_streams_seen")) or any(
        item.get("downlink") and item.get("uplink") for item in samples
    )
    phone = None if second_summary is None else second_summary.get("phone")
    sco_requested = bool(phone and any(item.get("address") == phone for item in second_summary.get("sync_requests", [])))
    sco_established = bool(phone and phone in set(second_summary.get("successful_sync_addresses", [])))

    if sco_established:
        blocking_stage = None
    elif sco_requested:
        blocking_stage = "SCO_REQUESTED_NOT_ESTABLISHED"
    elif streams_seen:
        blocking_stage = "SCO_NOT_REQUESTED_AFTER_PHONE_STREAMS"
    elif ag_profile_seen:
        blocking_stage = "PIPEWIRE_PHONE_STREAMS_NOT_MATERIALIZED"
    elif card_seen:
        blocking_stage = "PIPEWIRE_AUDIO_GATEWAY_PROFILE_NOT_ACTIVE"
    elif control.get("codec_negotiation_observed"):
        blocking_stage = "PIPEWIRE_BLUEZ_CARD_NOT_MATERIALIZED_AFTER_HFP_CODEC"
    elif control.get("hfp_control_observed_in_phase"):
        blocking_stage = "HFP_CODEC_NOT_NEGOTIATED_IN_PHASE"
    elif before_connected or after_connected:
        blocking_stage = "ACL_CONNECTED_HFP_CONTROL_NOT_OBSERVED_IN_PHASE"
    else:
        blocking_stage = "ACL_NOT_CONFIRMED"

    return {
        "bluez_acl_connected_before": before_connected,
        "bluez_acl_connected_after": after_connected,
        "hfp_control_observed_in_phase": bool(control.get("hfp_control_observed_in_phase")),
        "rfcomm_observed_in_phase": bool(control.get("rfcomm_observed_in_phase")),
        "codec_negotiation_observed": bool(control.get("codec_negotiation_observed")),
        "codec_selected": control.get("codec_selected"),
        "codec_selected_initial": control.get("codec_selected_initial"),
        "codec_selected_final": control.get("codec_selected_final"),
        "codec_switch_observed": bool(control.get("codec_switch_observed")),
        "codec_sequence": control.get("codec_sequence") or [],
        "pipewire_bluez_card_seen": card_seen,
        "pipewire_audio_gateway_profile_seen": ag_profile_seen,
        "phone_streams_seen": streams_seen,
        "sco_requested": sco_requested,
        "sco_established": sco_established,
        "blocking_stage": blocking_stage,
    }


# AMBIENT LEGACY : Orchestrateur expérimental, séparé du bridge normal. Phase casque confirmée avant phase téléphone ; rapport local et suppression des traces brutes par défaut.
def dual_sco_test(
    profile: BridgeProfile,
    *,
    seconds: float = 8.0,
    output: Path | None = None,
    keep_raw: bool = False,
    cvsd_only: bool = False,
) -> dict[str, Any]:
    if profile.audio.type != "bluetooth" or not profile.audio.device:
        raise ValueError("dual-sco-test nécessite un profil avec audio.type=bluetooth")
    if not command_exists("btmon"):
        raise RuntimeError("btmon est requis (paquet bluez)")
    if seconds < 2 or seconds > 60:
        raise ValueError("--seconds doit être compris entre 2 et 60")

    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    output = (output or (Path.home() / f"phone-bridge-dual-sco-{timestamp}.txt")).expanduser().resolve()
    phone_mac = normalize_mac(profile.phone.device)
    audio_mac = normalize_mac(str(profile.audio.device))

    _validate_sudo()

    cvsd_override: dict[str, Any] | None = None
    if cvsd_only:
        cvsd_override = _apply_cvsd_only_override()

    probe: dict[str, Any] | None = None
    phone_probe: dict[str, Any] | None = None
    phase_headset_capture: dict[str, Any] | None = None
    phase_second_capture: dict[str, Any] | None = None
    phase_headset_data: dict[str, Any] | None = None
    phase_second_data: dict[str, Any] | None = None
    headset_summary = summarize_btmon("", phone_mac, audio_mac)
    second_summary: dict[str, Any] | None = None
    phone_control: dict[str, Any] | None = None
    phone_stages: dict[str, Any] | None = None
    audio_journal: dict[str, Any] | None = None
    probe_error: str | None = None
    phone_probe_error: str | None = None

    try:
        # PHASE 1 — prove a real headset SCO/eSCO. ACL/"Connected: yes" alone is not enough.
        phase_headset_capture = _start_btmon_capture()
        try:
            probe = _start_headset_sco_probe(profile)
            time.sleep(2.5)
        except Exception as exc:
            probe_error = str(exc)
            time.sleep(0.5)
        finally:
            phase_headset_data = _finish_btmon_capture(phase_headset_capture)

        headset_summary = summarize_btmon(phase_headset_data["decoded"], phone_mac, audio_mac)
        headset_confirmed = audio_mac in set(headset_summary.get("successful_sync_addresses", []))

        # PHASE 2 — do NOT call bridge.start(). Keep the proven Shokz SCO untouched and
        # activate only the phone HFP Audio Gateway side, while observing every layer.
        if phase_headset_data["capture_valid"] and headset_confirmed:
            headset_handle = _successful_handle_for(headset_summary, audio_mac)
            initial_handles = {headset_handle: audio_mac} if headset_handle is not None else {}
            phase_second_capture = _start_btmon_capture()
            journal_since = time.time()
            try:
                try:
                    phone_probe = _probe_phone_hfp(profile, seconds=seconds)
                except Exception as exc:
                    phone_probe_error = str(exc)
                    time.sleep(0.5)
            finally:
                journal_until = time.time()
                phase_second_data = _finish_btmon_capture(phase_second_capture)
                try:
                    audio_journal = _collect_audio_journal(journal_since, journal_until, phone_mac, audio_mac)
                except Exception as exc:
                    audio_journal = {"error": str(exc), "matched_lines": [], "matched_count": 0}

            second_summary = summarize_btmon(
                phase_second_data["decoded"],
                phone_mac,
                audio_mac,
                initial_active_addresses={audio_mac},
                initial_handle_to_addr=initial_handles,
            )
            phone_control = summarize_phone_control(phase_second_data["decoded"], phone_mac)
            phone_stages = _phone_stage_summary(phone_probe, phone_control, second_summary)
            phone_stages["cvsd_only_requested"] = bool(cvsd_only)
            sequence = phone_control.get("codec_sequence") or []
            phone_stages["cvsd_only_effective"] = (
                bool(cvsd_only) and bool(sequence) and all(int(item.get("codec_id", 0)) == 1 for item in sequence)
            )

        # Restore a temporary codec override before producing the final report, so the
        # report can state whether the user's WirePlumber configuration was restored.
        if cvsd_override is not None and not cvsd_override.get("restored"):
            _restore_cvsd_only_override(cvsd_override)

        result_code, interpretation = _interpret_sequential(
            headset_summary,
            bool(phase_headset_data and phase_headset_data["capture_valid"]),
            second_summary,
            None if phase_second_data is None else bool(phase_second_data["capture_valid"]),
        )

        report = {
            "profile": profile.name,
            "mode": profile.mode,
            "tested_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "duration_seconds": seconds,
            "test_protocol": "headset-SCO-confirmed-first, then isolated phone-HFP/SCO probe",
            "codec_mode": "cvsd-only" if cvsd_only else "auto",
            "wireplumber_codec_override": _public_override_state(cvsd_override),
            "headset_bluetooth_note": "La connexion Bluetooth PC↔casque peut déjà être établie; le test exige en plus une preuve HCI SCO/eSCO HFP avant la phase téléphone.",
            "headset_probe": {
                "error": probe_error,
                **({k: v for k, v in probe.items() if k not in {"null_module", "loopback_module"}} if probe else {}),
                "sco_confirmed_before_phone": audio_mac in set(headset_summary.get("successful_sync_addresses", [])),
            },
            "phone_hfp_probe": {
                "error": phone_probe_error,
                **(phone_probe or {}),
                "stage_summary": phone_stages,
                "control_plane": None if phone_control is None else {k: v for k, v in phone_control.items() if k != "excerpt"},
            },
            "audio_journal": audio_journal,
            "multipoint_precondition": {
                "phone_to_audio_direct_link": "doit être déconnecté/non sélectionné pendant le test",
                "observable_from_linux": False,
            },
            "btmon": {
                "phase_headset": {
                    **({k: v for k, v in phase_headset_data.items() if k != "decoded"} if phase_headset_data else {}),
                    **{k: v for k, v in headset_summary.items() if k != "excerpt"},
                },
                "phase_second_sco": None if phase_second_data is None else {
                    **{k: v for k, v in phase_second_data.items() if k != "decoded"},
                    **{k: v for k, v in (second_summary or {}).items() if k != "excerpt"},
                },
            },
            "result": result_code,
            "interpretation": interpretation,
        }

        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as handle:
            handle.write("PHONE-BRIDGE DUAL SCO TEST — HFP TRANSPORT DIAGNOSTIC\n")
            handle.write("=====================================================\n\n")
            handle.write(json_dumps(report))
            handle.write("\n\nBTMON EXCERPT — PHASE 1 HEADSET (pairing keys omitted)\n")
            handle.write("-------------------------------------------------------\n")
            if headset_summary["excerpt"]:
                for line in headset_summary["excerpt"]:
                    handle.write(line + "\n")
            else:
                handle.write("(aucun événement SCO/eSCO pertinent extrait)\n")
            handle.write("\nBTMON EXCERPT — PHASE 2 PHONE SCO (pairing keys omitted)\n")
            handle.write("---------------------------------------------------------\n")
            if second_summary and second_summary["excerpt"]:
                for line in second_summary["excerpt"]:
                    handle.write(line + "\n")
            else:
                handle.write("(aucun événement SCO/eSCO téléphone pertinent extrait)\n")
            handle.write("\nBTMON EXCERPT — PHASE 2 HFP CONTROL (pairing keys omitted)\n")
            handle.write("----------------------------------------------------------\n")
            if phone_control and phone_control["excerpt"]:
                for line in phone_control["excerpt"]:
                    handle.write(line + "\n")
            else:
                handle.write("(aucun marqueur HFP/RFCOMM pertinent extrait)\n")
            handle.write("\nJOURNAL AUDIO — PHASE 2 (filtré)\n")
            handle.write("----------------------------------\n")
            journal_lines = (audio_journal or {}).get("matched_lines") or []
            if journal_lines:
                for line in journal_lines:
                    handle.write(str(line) + "\n")
            else:
                handle.write("(aucune ligne journal pertinente extraite)\n")
        output.chmod(0o600)

        raw_files: list[str] = []
        if keep_raw:
            if phase_headset_capture and phase_headset_capture["raw"].exists():
                kept = output.with_name(output.stem + "-headset.btsnoop")
                _copy_raw_as_user(phase_headset_capture["raw"], kept)
                raw_files.append(str(kept))
            if phase_second_capture and phase_second_capture["raw"].exists():
                kept = output.with_name(output.stem + "-second.btsnoop")
                _copy_raw_as_user(phase_second_capture["raw"], kept)
                raw_files.append(str(kept))

        return {**report, "report_file": str(output), "raw_files": raw_files}
    finally:
        # Only temporary headset audio modules are owned by this diagnostic. We do not
        # tear down the user's pre-existing ACL links or a successful phone profile.
        _stop_headset_sco_probe(probe)
        if cvsd_override is not None and not cvsd_override.get("restored"):
            _restore_cvsd_only_override(cvsd_override)
        for capture in (phase_headset_capture, phase_second_capture):
            if capture:
                try:
                    if capture["proc"].poll() is None:
                        _stop_capture(capture["proc"])
                except Exception:
                    pass
                try:
                    if not capture["stderr_handle"].closed:
                        capture["stderr_handle"].close()
                except Exception:
                    pass
                _cleanup_capture_dir(capture["dir"])
