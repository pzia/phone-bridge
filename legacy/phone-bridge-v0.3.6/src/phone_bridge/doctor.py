from __future__ import annotations

import platform
import sys
from typing import Any

from .bluetooth import controller_snapshot
from .util import command_exists, run

REQUIRED = ["python3", "bluetoothctl", "busctl", "pactl", "wpctl", "pw-dump", "pw-link"]
OPTIONAL = ["btmgmt", "hciconfig", "btmon", "lsusb", "lspci"]


# AMBIENT LEGACY : Inventorie outils et versions ; pas un test de transport HFP physique.
def collect() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    ok = True
    checks.append({"id": "ENV-001", "ok": sys.version_info >= (3, 11), "detail": platform.python_version()})
    ok &= sys.version_info >= (3, 11)
    for cmd in REQUIRED:
        present = command_exists(cmd)
        checks.append({"id": f"CMD-{cmd}", "ok": present, "required": True, "detail": cmd if present else "absent"})
        ok &= present
    for cmd in OPTIONAL:
        checks.append({"id": f"CMD-{cmd}", "ok": command_exists(cmd), "required": False, "detail": cmd if command_exists(cmd) else "absent"})

    for service in ("bluetooth.service",):
        proc = run(["systemctl", "is-active", service], timeout=10) if command_exists("systemctl") else None
        active = bool(proc and proc.returncode == 0 and proc.stdout.strip() == "active")
        checks.append({"id": "BT-SERVICE", "ok": active, "required": True, "detail": proc.stdout.strip() if proc else "systemctl absent"})
        ok &= active

    proc = run(["pactl", "info"], timeout=10) if command_exists("pactl") else None
    pulse_ok = bool(proc and proc.returncode == 0)
    checks.append({"id": "AUDIO-001", "ok": pulse_ok, "required": True, "detail": "PipeWire/Pulse accessible" if pulse_ok else (proc.stderr.strip() if proc else "pactl absent")})
    ok &= pulse_ok
    try:
        controller = controller_snapshot() if command_exists("bluetoothctl") and command_exists("busctl") else {}
    except Exception as exc:
        controller = {"error": str(exc)}
    return {"ok": bool(ok), "checks": checks, "controller": controller}


def format_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    for check in report["checks"]:
        label = "OK" if check["ok"] else ("OPTION" if not check.get("required", True) else "FAIL")
        lines.append(f"[{label:<6}] {check['id']:<18} {check['detail']}")
    lines.append("")
    lines.append("Diagnostic global: " + ("OK" if report["ok"] else "ECHEC"))
    return "\n".join(lines)
