from __future__ import annotations

import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from .util import command_exists, mac_token, normalize_mac, run

HFP_HANDSFREE_UUID = "0000111e-0000-1000-8000-00805f9b34fb"  # service exposé par un casque HF
HFP_AUDIO_GATEWAY_UUID = "0000111f-0000-1000-8000-00805f9b34fb"  # service exposé par un téléphone AG


@dataclass(slots=True)
class BluetoothDevice:
    mac: str
    name: str | None
    alias: str | None
    paired: bool
    trusted: bool
    connected: bool
    uuids: list[str]
    raw: str

    def as_dict(self) -> dict:
        payload = asdict(self)
        payload.pop("raw", None)
        return payload


def list_devices() -> list[dict[str, str]]:
    proc = run(["bluetoothctl", "devices"], timeout=10)
    devices: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        match = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s+(.+)$", line.strip())
        if match:
            devices.append({"mac": normalize_mac(match.group(1)), "name": match.group(2).strip()})
    return devices


# AMBIENT LEGACY : Lecture du plan de contrôle BlueZ : Connected indique une liaison, pas nécessairement un transport SCO.
def device_info(mac: str) -> BluetoothDevice:
    mac = normalize_mac(mac)
    proc = run(["bluetoothctl", "info", mac], timeout=10)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"Périphérique Bluetooth {mac} inconnu ou indisponible: {proc.stderr.strip()}")
    props: dict[str, str] = {}
    uuids: list[str] = []
    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if line.startswith("UUID:"):
            match = re.search(r"\(([0-9a-fA-F-]{36})\)", line)
            if match:
                uuids.append(match.group(1).lower())
        elif ":" in line:
            key, value = line.split(":", 1)
            props[key.strip()] = value.strip()
    def yes(key: str) -> bool:
        return props.get(key, "no").lower() == "yes"
    return BluetoothDevice(
        mac=mac,
        name=props.get("Name"),
        alias=props.get("Alias"),
        paired=yes("Paired"), trusted=yes("Trusted"), connected=yes("Connected"),
        uuids=sorted(set(uuids)), raw=proc.stdout,
    )


# AMBIENT LEGACY : Résout le Device1 sur un contrôleur hciN ; les enfants du chemin D-Bus ne sont pas des appareils distincts.
def bluez_device_path(mac: str, controller: str = "auto") -> tuple[str, str]:
    token = "dev_" + normalize_mac(mac).replace(":", "_")
    proc = run(["busctl", "--system", "tree", "org.bluez", "--no-pager"], timeout=10)
    paths = sorted(set(re.findall(r"(/org/bluez/(hci\d+)/" + re.escape(token) + r")", proc.stdout, flags=re.I)))
    if controller != "auto":
        paths = [item for item in paths if item[1].lower() == controller.lower()]
    if not paths:
        raise RuntimeError(f"Objet BlueZ introuvable pour {mac} ({controller})")
    if len(paths) > 1:
        raise RuntimeError(f"{mac} est présent sur plusieurs contrôleurs; préciser controller=hciN dans le profil")
    return paths[0][0], paths[0][1]


# AMBIENT LEGACY : Demande ConnectProfile au service HFP distant ; succès D-Bus ne prouve ni flux audio ni second SCO.
def connect_profile(mac: str, remote_service_uuid: str, controller: str = "auto") -> dict:
    path, hci = bluez_device_path(mac, controller)
    cmd = ["busctl", "--system", "call", "org.bluez", path, "org.bluez.Device1", "ConnectProfile", "s", remote_service_uuid]
    proc = run(cmd, timeout=25)
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout).strip()
        # Already connected / in progress is safe to treat as non-fatal; endpoint verification follows.
        lower = message.lower()
        if "already" not in lower and "inprogress" not in lower and "in progress" not in lower:
            raise RuntimeError(f"ConnectProfile {mac} {remote_service_uuid} a échoué: {message}")
    return {"mac": normalize_mac(mac), "controller": hci, "uuid": remote_service_uuid, "object_path": path}


# AMBIENT LEGACY : Déconnexion ciblée du profil, préférable à la déconnexion globale de l'appareil.
def disconnect_profile(mac: str, remote_service_uuid: str, controller: str = "auto") -> dict:
    path, hci = bluez_device_path(mac, controller)
    cmd = ["busctl", "--system", "call", "org.bluez", path, "org.bluez.Device1", "DisconnectProfile", "s", remote_service_uuid]
    proc = run(cmd, timeout=20)
    return {"ok": proc.returncode == 0, "controller": hci, "message": (proc.stderr or proc.stdout).strip()}


def disconnect_device(mac: str) -> bool:
    proc = run(["bluetoothctl", "disconnect", normalize_mac(mac)], timeout=20)
    return proc.returncode == 0


# AMBIENT LEGACY : Inventaire diagnostique contrôleurs/USB/PCI, sans déduire une capacité double SCO de l'identifiant matériel.
def controller_snapshot() -> dict:
    data: dict[str, object] = {}
    commands = {
        "bluetoothctl_show": ["bluetoothctl", "show"],
        "btmgmt_info": ["btmgmt", "info"],
        "hciconfig": ["hciconfig", "-a"],
        "lsusb": ["lsusb"],
        "lspci": ["lspci", "-nnk"],
    }
    for key, cmd in commands.items():
        if not command_exists(cmd[0]):
            data[key] = {"available": False, "output": None}
            continue
        proc = run(cmd, timeout=15)
        data[key] = {"available": True, "returncode": proc.returncode, "output": (proc.stdout + proc.stderr).strip()}
    tree = run(["busctl", "--system", "tree", "org.bluez", "--no-pager"], timeout=10) if command_exists("busctl") else None
    if tree:
        controllers = sorted(set(re.findall(r"/org/bluez/(hci\d+)", tree.stdout)))
    else:
        controllers = []
    data["controllers"] = controllers
    data["single_controller"] = len(controllers) == 1
    data["dual_sco_support"] = "unknown_until_live_test"
    return data


def has_uuid(device: BluetoothDevice, uuid: str) -> bool:
    return uuid.lower() in {item.lower() for item in device.uuids}
