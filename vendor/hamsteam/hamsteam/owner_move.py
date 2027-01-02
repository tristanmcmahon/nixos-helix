"""The attended owner move: the only way to relocate a protected title (owner decision 2027-01-01).

``hamsteam plan --move APPID --to ROLE [--acknowledge-dependents]`` writes a separate one-action plan
(``hamsteam-owner-move-plan.json``); ``hamsteam apply --plan <that file>`` executes it after the usual live checks. The quiet
service never applies it: it only reads the default plan, and OWNER_MOVE is not an automatic reason code.

Dependency checks: a title whose override names specialist Hams (``dependents``) is refused unless the owner passes
``--acknowledge-dependents``; apply re-checks the live dependents against the acknowledged ones. A move against a live
``force_tier`` pin is refused (change the pin first). The plan expires after six hours.
"""
from __future__ import annotations

from pathlib import Path

from . import capacity
from .balance import build_plan, write_plan
from .capacity_command import _role_for_install
from .cli import _rows_with_removed, context
from .protection import OWNER_MOVE, dependents
from .storage import SafetyError

STEM = "hamsteam-owner-move"


def owner_move_actions(payload: dict, storage: dict, steam: dict, config: dict, overrides: dict,
                       appid: int, to_role: str, acknowledge: bool) -> dict:
    disks = {disk.role: disk for disk in [storage["nvme"], *storage["sata"]]}
    to_role = to_role.upper()
    if to_role not in disks:
        raise SafetyError(f"Unknown destination {to_role}; managed drives: {', '.join(sorted(disks))}")
    installed = steam.get("installed", {}).get(appid)
    if not installed:
        raise SafetyError(f"AppID {appid} is not installed")
    if appid in set(steam.get("active_appids", [])):
        raise SafetyError(f"Steam is actively writing AppID {appid}; try again later")
    source = _role_for_install(installed, storage)
    if source is None:
        raise SafetyError(f"AppID {appid} is not in a managed library")
    if source == to_role:
        raise SafetyError(f"AppID {appid} is already on {to_role}")
    override = overrides.get(appid, {})
    pin = str(override.get("force_tier", "")).upper()
    if pin and pin != to_role:
        raise SafetyError(f"AppID {appid} is pinned to {pin}; change its force_tier before moving it to {to_role}")
    names = dependents(override)
    if names and not acknowledge:
        raise SafetyError(f"AppID {appid} is depended on by {', '.join(names)}; moving it may break them. "
                          "Re-run with --acknowledge-dependents only after checking those Hams")
    size = int(installed.get("size_bytes") or 0)
    if size <= 0:
        raise SafetyError(f"AppID {appid} has no known installed size")
    move = {"action": "MOVE", "reason_code": OWNER_MOVE, "appid": appid, "name": installed.get("name") or f"AppID {appid}",
            "size_bytes": size, "source": source, "destination": to_role,
            "destination_library": disks[to_role].target_path, "acknowledged_dependents": names,
            "reason": "Attended owner-directed move." + (f" Dependents acknowledged: {', '.join(names)}." if names else ""),
            "confidence": "HIGH"}
    payload["actions"] = [move]
    payload["owner_move"] = move
    # The report shows only this attended move: drop the planner's KEEP for this title and any suppressed tier moves.
    payload["dispositions"] = [d for d in payload.get("dispositions") or [] if d.get("appid") != appid]
    payload["suppressed_moves"] = []
    payload["backfill"] = []
    payload["capacity_evictions"] = []
    payload["capacity_moves"] = []
    payload["prediction"] = capacity.predict_actions(storage, payload["actions"])
    payload["reserve_status"] = capacity.reserve_status(storage, payload["prediction"], config)
    payload["reserve_unresolved"] = {}
    capacity.validate_execution_reserves(storage, payload["actions"], config)
    payload.setdefault("summary", {}).update(actions=1, bytes_to_move=size, bytes_reclaimable=0, bytes_to_download=0)
    return payload


def plan_move(root: Path, appid: int, to_role: str, acknowledge: bool) -> dict:
    p, config, overrides, storage, steam, metadata, critics, compatibility, benchmark = context(root)
    rows, _removed, effective, *_ = _rows_with_removed(p, steam, metadata, config, overrides, benchmark, critics, compatibility)
    payload = build_plan(rows, storage, steam, config, benchmark, effective)
    owner_move_actions(payload, storage, steam, config, overrides, appid, to_role, acknowledge)
    path, report = write_plan(root, payload, stem=STEM)
    print(report.read_text())
    print(f"Owner move plan: {path}")
    print(f"Apply within six hours with: hamsteam apply --plan {path}")
    return payload
