from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

GIB = 1024 ** 3


class SafetyError(RuntimeError):
    pass


@dataclass
class Filesystem:
    name: str
    path: str
    parent_disk: str
    label: str
    uuid: str
    model: str
    rotational: bool
    fstype: str
    mountpoint: str
    options: str
    capacity_bytes: int
    used_bytes: int
    available_bytes: int
    role: str = ""
    target_path: str = ""

    def serialise(self) -> dict:
        return asdict(self)


def _json_command(*args: str) -> dict:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return json.loads(result.stdout)


def _flatten(nodes: list[dict], parent: str = "") -> list[tuple[dict, str]]:
    output = []
    for node in nodes:
        disk = node.get("path", "") if node.get("type") == "disk" else parent
        output.append((node, disk))
        output.extend(_flatten(node.get("children") or [], disk))
    return output


def _flatten_mounts(nodes: list[dict]) -> list[dict]:
    output = []
    for node in nodes:
        output.append(node)
        output.extend(_flatten_mounts(node.get("children") or []))
    return output


def root_parent(root_source: str, flattened: list[tuple[dict, str]]) -> str:
    source = root_source.split("[")[0]
    for node, parent in flattened:
        if node.get("path") == source:
            return parent or source
    raise SafetyError(f"Cannot resolve physical parent for root source {root_source}")


def ensure_not_root_disk(target_parent: str, root_disk: str) -> None:
    if not root_disk or target_parent == root_disk:
        raise SafetyError(f"Steam target resolves to forbidden root physical disk {root_disk}")


def _deck_filesystem(library: Path, role: str, require_writable: bool) -> Filesystem:
    library = library.expanduser().resolve()
    if not library.exists():
        raise SafetyError(f"Steam Deck library does not exist: {library}")
    if require_writable and not os.access(library, os.W_OK):
        raise SafetyError(f"Steam Deck library is not writable: {library}")

    stats = os.statvfs(library)
    capacity = int(stats.f_blocks * stats.f_frsize)
    available = int(stats.f_bavail * stats.f_frsize)
    used = int(capacity - stats.f_bfree * stats.f_frsize)

    source = str(library)
    fstype = ""
    options = ""
    try:
        mounts = _json_command(
            "findmnt", "--json", "--target", str(library),
            "-o", "TARGET,SOURCE,FSTYPE,OPTIONS",
        )
        row = (mounts.get("filesystems") or [{}])[0]
        source = str(row.get("source") or source).split("[")[0]
        fstype = str(row.get("fstype") or "")
        options = str(row.get("options") or "")
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, json.JSONDecodeError):
        pass

    label = "STEAM_DECK_INTERNAL" if role == "NVME" else f"STEAM_DECK_{role}"
    return Filesystem(
        name=Path(source).name,
        path=source,
        parent_disk=source,
        label=label,
        uuid=source,
        model="Steam Deck internal storage" if role == "NVME" else "Steam Deck additional library",
        rotational=False,
        fstype=fstype,
        mountpoint=str(library),
        options=options,
        capacity_bytes=capacity,
        used_bytes=used,
        available_bytes=available,
        role=role,
        target_path=str(library),
    )


def _discover_steamdeck(config: dict, require_writable: bool) -> dict:
    from .steam import discover as discover_steam

    steam = discover_steam(include_usage=False)
    libraries: list[Path] = []
    seen_devices: set[int] = set()
    for raw in steam["libraries"]:
        path = Path(raw).expanduser().resolve()
        try:
            device = path.stat().st_dev
        except OSError as exc:
            raise SafetyError(f"Cannot stat Steam Deck library {path}: {exc}") from exc
        if device in seen_devices:
            continue
        seen_devices.add(device)
        libraries.append(path)

    if not libraries:
        raise SafetyError("No Steam Deck library was discovered")

    nvme = _deck_filesystem(libraries[0], "NVME", require_writable)
    sata = [
        _deck_filesystem(path, f"SSD_{index:02d}", require_writable)
        for index, path in enumerate(libraries[1:], 1)
    ]

    root_source = "/"
    try:
        root_mount = _json_command(
            "findmnt", "--json", "--target", "/",
            "-o", "TARGET,SOURCE,FSTYPE,OPTIONS",
        )
        root_row = (root_mount.get("filesystems") or [{}])[0]
        root_source = str(root_row.get("source") or "/").split("[")[0]
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, json.JSONDecodeError):
        pass

    return {
        "root_partition": root_source,
        "root_disk": root_source,
        "root_disk_forbidden": False,
        "profile": "steamdeck",
        "nvme": nvme,
        "sata": sata,
        "all_filesystems": [nvme, *sata],
    }


def discover(config: dict, require_writable: bool = True) -> dict:
    if str(config.get("machine", {}).get("profile", "")).lower() == "steamdeck":
        return _discover_steamdeck(config, require_writable)
    lsblk = _json_command(
        "lsblk", "--json", "--bytes", "-e7",
        "-o", "NAME,PATH,SIZE,TYPE,FSTYPE,LABEL,UUID,MODEL,SERIAL,ROTA,MOUNTPOINTS"
    )
    mounts = _json_command("findmnt", "--json", "--bytes", "-o", "TARGET,SOURCE,FSTYPE,OPTIONS,SIZE,USED,AVAIL")
    flattened = _flatten(lsblk["blockdevices"])
    mount_rows = _flatten_mounts(mounts["filesystems"])
    root = next((m for m in mount_rows if m.get("target") == "/"), None)
    if not root:
        raise SafetyError("Root mount was not found")
    forbidden = root_parent(root["source"], flattened)
    disk_models = {node.get("path", ""): (node.get("model") or "").strip()
                   for node, _ in flattened if node.get("type") == "disk"}
    mount_by_source = {m["source"].split("[")[0]: m for m in mount_rows}
    filesystems = []
    for node, parent in flattened:
        path = node.get("path", "")
        mount = mount_by_source.get(path)
        if not mount or not node.get("fstype"):
            continue
        filesystems.append(Filesystem(
            name=node.get("name", ""), path=path, parent_disk=parent or path,
            label=node.get("label") or "", uuid=node.get("uuid") or "",
            model=(node.get("model") or "").strip() or disk_models.get(parent, ""), rotational=bool(node.get("rota")),
            fstype=node.get("fstype") or "", mountpoint=mount.get("target") or "",
            options=mount.get("options") or "", capacity_bytes=int(mount.get("size") or node.get("size") or 0),
            used_bytes=int(mount.get("used") or 0), available_bytes=int(mount.get("avail") or 0),
        ))
    nvme_matches = [f for f in filesystems if f.label == config["nvme"]["label"]]
    if len(nvme_matches) != 1:
        raise SafetyError(f"Expected exactly one {config['nvme']['label']} filesystem; found {len(nvme_matches)}")
    nvme = nvme_matches[0]
    nvme.role = "NVME"; nvme.target_path = str(Path(nvme.mountpoint) / "SteamLibrary")
    sata = [f for f in filesystems if f.label.startswith(config["sata"]["label_prefix"])]
    sata.sort(key=lambda f: f.label)
    if not sata:
        raise SafetyError("No labelled SATA SSD targets were found")
    for target in [nvme, *sata]:
        ensure_not_root_disk(target.parent_disk, forbidden)
        if not target.mountpoint:
            raise SafetyError(f"Target {target.label} is not mounted")
        if "ro" in target.options.split(","):
            raise SafetyError(f"Target {target.label} is mounted read-only")
        if target.rotational:
            raise SafetyError(f"Target {target.label} is rotational, not SSD storage")
    for target in sata:
        suffix = target.label.removeprefix(config["sata"]["label_prefix"])
        target.role = f"SSD_{suffix}"
        target.target_path = str(Path(target.mountpoint) / config["sata"]["library_subdirectory"])
        writable_parent = Path(target.target_path).parent
        if require_writable and (not writable_parent.exists() or not os.access(writable_parent, os.W_OK)):
            raise SafetyError(f"Target parent is not writable: {writable_parent}")
    if require_writable and not os.access(nvme.mountpoint, os.W_OK):
        raise SafetyError(f"NVMe mount is not writable: {nvme.mountpoint}")
    return {
        "root_partition": root["source"].split("[")[0], "root_disk": forbidden,
        "root_disk_forbidden": True, "profile": "helix",
        "nvme": nvme, "sata": sata, "all_filesystems": filesystems,
    }


def topology_fingerprint(storage: dict) -> dict:
    return {
        "root_disk": storage["root_disk"],
        "targets": {f.role: {"path": f.path, "parent_disk": f.parent_disk, "uuid": f.uuid,
                              "label": f.label, "mountpoint": f.mountpoint}
                    for f in [storage["nvme"], *storage["sata"]]},
    }


def validate_fingerprint(expected: dict, actual: dict) -> None:
    if expected != actual:
        raise SafetyError("Storage topology changed since plan generation")
