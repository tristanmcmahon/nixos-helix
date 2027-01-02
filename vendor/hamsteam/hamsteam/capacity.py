from __future__ import annotations

import functools
import os

from .storage import SafetyError
from .packing import path_within, role_for_library, tier_budgets
from .ranking import decision_priority

GIB = 1024 ** 3


@functools.lru_cache(maxsize=None)
def workspace_bytes(path: str) -> int:
    """Allocated bytes under path, counting each hardlinked inode once (0 if absent)."""
    seen, total = set(), 0
    for dirpath, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            if (st.st_dev, st.st_ino) in seen:
                continue
            seen.add((st.st_dev, st.st_ino))
            total += st.st_blocks * 512
    return total


def minimum_free_fractions(storage: dict, config: dict) -> dict[str, float]:
    """Live minimum-free reserve per filesystem role, as a fraction of capacity.

    The class-wide fraction plus any per-drive `[balance.reserve_gib]` reservation:
    space held free on one drive for non-Steam work (e.g. a mod campaign), so
    capacity relief clears it and backfill never refills it.
    """
    extra = config["balance"].get("reserve_gib") or {}
    workspaces = config["balance"].get("reserve_workspace") or {}
    live_roles = [storage["nvme"].role, *(disk.role for disk in storage["sata"])]
    problems = []
    for table_name, table in (("reserve_gib", extra), ("reserve_workspace", workspaces)):
        unknown = sorted(role for role in table if role not in live_roles)
        if unknown:
            problems.append(", ".join(f"balance.{table_name}.{role}" for role in unknown))
    if problems:
        raise SafetyError(f"{'; '.join(problems)} matches no live drive (live: {', '.join(live_roles)})")
    fractions = {}
    for disk in [storage["nvme"], *storage["sata"]]:
        base = config["balance"]["nvme_minimum_free_fraction" if disk.role == "NVME" else "sata_minimum_free_fraction"]
        held = float(extra.get(disk.role, 0.0)) * GIB
        if held and disk.role in workspaces:
            # What the workspace already occupies is no longer free space to hold:
            # the reservation shrinks as the work fills it, so filling it never
            # turns into capacity pressure against other games.
            held = max(0.0, held - workspace_bytes(workspaces[disk.role]))
        fraction = float(base) + held / disk.capacity_bytes
        if not fraction < 1:
            raise SafetyError(f"{disk.role}: reserve_gib plus minimum free fraction exceeds the drive's capacity")
        fractions[disk.role] = fraction
    return fractions


def reserve_status(storage: dict, prediction: dict, config: dict) -> dict[str, dict]:
    fractions = minimum_free_fractions(storage, config)
    disks = {disk.role: disk for disk in [storage["nvme"], *storage["sata"]]}
    status = {}
    for role, disk in disks.items():
        free_bytes = int(prediction[role]["free_bytes"])
        floor_bytes = int(round(disk.capacity_bytes * fractions[role]))
        status[role] = {
            "free_bytes": free_bytes,
            "floor_bytes": floor_bytes,
            "surplus_bytes": max(0, free_bytes - floor_bytes),
            "deficit_bytes": max(0, floor_bytes - free_bytes),
            "reserve_target_fraction": fractions[role],
        }
    return status


def current_reserve_status(storage: dict, config: dict) -> dict[str, dict]:
    prediction = {disk.role: {"free_bytes": disk.available_bytes}
                  for disk in [storage["nvme"], *storage["sata"]]}
    return reserve_status(storage, prediction, config)


def has_pressure(storage: dict, config: dict) -> bool:
    return any(item["deficit_bytes"] > 0 for item in current_reserve_status(storage, config).values())


def retention_value(row: dict) -> float:
    return decision_priority(row)


def retention_priority(row: dict) -> tuple:
    engagement = float(row.get("engagement_priority") or 0.0)
    return (retention_value(row), engagement, -int(row["appid"]))


def _current_role(row: dict, storage: dict) -> str | None:
    return role_for_library(row.get("current_library", ""), [storage["nvme"], *storage["sata"]])


def _row_size_bytes(row: dict) -> int:
    exact = row.get("installed_size_bytes")
    if exact is not None:
        return int(exact)
    return int(round(float(row.get("size_gib") or 0.0) * GIB))


def predict_actions(storage: dict, actions: list[dict]) -> dict:
    """Project target filesystem usage for the exact action list."""
    disks = {disk.role: disk for disk in [storage["nvme"], *storage["sata"]]}
    used = {role: disk.used_bytes for role, disk in disks.items()}
    available = {role: disk.available_bytes for role, disk in disks.items()}
    for action in actions:
        size = int(action.get("size_bytes") or 0)
        kind = action.get("action")
        source = action.get("source")
        destination = action.get("destination")
        if kind == "UNINSTALL" and source in disks:
            used[source] -= size; available[source] += size
        elif kind == "MOVE" and source in disks and destination in disks:
            used[source] -= size; available[source] += size
            used[destination] += size; available[destination] -= size
        elif kind == "INSTALL" and destination in disks:
            used[destination] += size; available[destination] -= size
    return {role: {"capacity_bytes": disk.capacity_bytes, "used_bytes": used[role],
                   "free_bytes": available[role], "utilisation": used[role] / disk.capacity_bytes}
            for role, disk in disks.items()}


def validate_execution_reserves(
    storage: dict, actions: list[dict], config: dict
) -> dict[str, dict]:
    """Prove that the exact action order never consumes a target reserve.

    Existing pressure may be repaired by an uninstall or a move away from the
    pressured filesystem. Every move/install destination must remain above its
    floor at the instant it consumes space, and every filesystem must satisfy
    its reserve in the final state.
    """
    disks = {disk.role: disk for disk in [storage["nvme"], *storage["sata"]]}
    fractions = minimum_free_fractions(storage, config)
    available = {role: int(disk.available_bytes) for role, disk in disks.items()}
    floors = {
        role: int(round(disks[role].capacity_bytes * fractions[role]))
        for role in disks
    }
    for role, fraction in fractions.items():
        if not 0.0 <= fraction <= 1.0:
            raise SafetyError(f"Invalid reserve fraction for {role}: {fraction}")
        if available[role] < 0:
            raise SafetyError(f"Live {role} free space is negative")

    execution = [action for action in actions if action.get("action") != "INSTALL"]
    execution.extend(action for action in actions if action.get("action") == "INSTALL")
    for action in execution:
        try:
            size = int(action["size_bytes"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SafetyError("Plan action has invalid size_bytes") from exc
        if size <= 0:
            raise SafetyError("Plan action size_bytes must be positive")

        kind = action.get("action")
        source = action.get("source")
        destination = action.get("destination")
        if kind == "UNINSTALL":
            if source is None:
                # Title in an unmanaged library: credits no managed filesystem.
                continue
            if source not in available:
                raise SafetyError(f"Unknown uninstall source {source!r}")
            available[source] += size
            continue
        if kind not in {"MOVE", "INSTALL"}:
            raise SafetyError(f"Unsupported hamSteam action {kind!r}")
        if destination not in available:
            raise SafetyError(f"Unknown destination {destination!r}")
        if kind == "MOVE" and source not in available:
            raise SafetyError(f"Unknown move source {source!r}")

        projected = available[destination] - size
        if projected < floors[destination]:
            raise SafetyError(
                f"Live {destination} reserve would be violated; run hamsteam plan again"
            )
        available[destination] = projected
        if kind == "MOVE":
            available[source] += size

    short = [role for role in disks if available[role] < floors[role]]
    if short:
        raise SafetyError(
            "Live final state would still violate reserve on " + ", ".join(short)
        )
    return {
        role: {
            "free_bytes": available[role],
            "floor_bytes": floors[role],
            "surplus_bytes": available[role] - floors[role],
        }
        for role in disks
    }


def _prediction(storage: dict, actions: list[dict]) -> dict:
    return predict_actions(storage, actions)


def _is_manual(row: dict) -> bool:
    return str(row.get("candidate_status", "")).startswith("MANUAL")


def _evictable_rows(rows: list[dict], storage: dict, excluded: set[int]) -> list[dict]:
    result = []
    for row in rows:
        appid = int(row["appid"])
        if appid in excluded or not row.get("currently_installed") or row.get("active"):
            continue
        if row.get("eligibility") != "ELIGIBLE" or _is_manual(row) or row.get("protected"):
            continue
        if _row_size_bytes(row) > 0 and _current_role(row, storage):
            result.append(row)
    return result


def _eviction_action(row: dict, storage: dict) -> dict:
    role = _current_role(row, storage)
    value = retention_value(row)
    source = "critic+engagement" if row.get("desirability_score") is not None else "engagement-only"
    linux = row.get("linux_compatibility_score")
    linux_detail = ""
    if linux is not None:
        linux_detail = f"; Linux likelihood {float(linux):.0f}/100 ({row.get('linux_compatibility_tier', 'unknown')})"
    reason = ("CAPACITY EVICTION — filesystem reserve is below target and no safe redistribution repairs it first; "
              f"retention utility {value:.2f} ({source}{linux_detail}).")
    row["capacity_eviction"] = True
    row["candidate_status"] = "PILE — CAPACITY"
    row["proposed_tier"] = ""
    row["migration_action"] = "CAPACITY_EVICT"
    row["placement_reason"] = reason
    return {"action": "UNINSTALL", "reason_code": "CAPACITY_EVICTION", "appid": int(row["appid"]),
            "name": row["name"], "size_bytes": _row_size_bytes(row), "source": role,
            "destination": None, "destination_library": None, "reason": reason, "confidence": "HIGH"}


def _relief_move(rows: list[dict], storage: dict, prediction: dict, config: dict,
                 excluded: set[int], moved: set[int],
                 overrides: dict[int, dict] | None = None,
                 planned_moves: list[dict] | None = None) -> dict | None:
    status = reserve_status(storage, prediction, config)
    deficits = {role: item["deficit_bytes"] for role, item in status.items() if item["deficit_bytes"] > 0}
    if not deficits:
        return None
    source = max(deficits, key=deficits.get); deficit = deficits[source]
    targets = {disk.role: disk.target_path for disk in [storage["nvme"], *storage["sata"]]}
    try:
        budgets = tier_budgets(storage, config)
    except KeyError:
        # Config without nvme/sata budget sections: no tier budget is defined.
        budgets = {role: float("inf") for role in targets}
    placed_gib = {role: 0.0 for role in targets}
    planned = {int(m["appid"]): m for m in (planned_moves or [])}
    for placed_row in rows:
        if not placed_row.get("currently_installed"):
            continue
        role = _current_role(placed_row, storage)
        if role is None:
            continue
        move = planned.get(int(placed_row["appid"]))
        if move is not None and move.get("destination") in placed_gib:
            role = move["destination"]
        placed_gib[role] += _row_size_bytes(placed_row) / GIB
    choices = []
    for row in rows:
        appid = int(row["appid"])
        if appid in excluded or appid in moved or row.get("active") or not row.get("currently_installed"):
            continue
        if row.get("eligibility") != "ELIGIBLE" or _is_manual(row) or row.get("protected"):
            # Capacity relief never relocates a protected title (e.g. modded Fallout 4 or Skyrim): it moves another
            # title or evicts instead. Ordinary tier moves of protected titles are planned as before (manual apply only).
            continue
        if _current_role(row, storage) != source:
            continue
        size = _row_size_bytes(row)
        pin = str((overrides or {}).get(appid, {}).get("force_tier", "")).upper()
        for destination, item in status.items():
            if destination == source or size <= 0 or item["surplus_bytes"] < size:
                continue
            if pin and destination != pin:
                continue
            if placed_gib[destination] + size / GIB > budgets[destination]:
                continue
            same_class = source.startswith("SSD_") and destination.startswith("SSD_")
            fit = (0, size - deficit, size) if size >= deficit else (1, deficit - size, -size)
            choices.append((fit, 0 if same_class else 1, appid, destination, row, size))
    if not choices:
        return None
    _, _, appid, destination, row, size = min(choices, key=lambda item: (item[0], item[1], item[2], item[3]))
    reason = (f"CAPACITY REBALANCE — move surviving title from {source} to {destination} so configured "
              "free-space reserves can be restored before evicting another game.")
    return {"action": "MOVE", "reason_code": "CAPACITY_REBALANCE", "appid": appid, "name": row["name"],
            "size_bytes": size, "source": source, "destination": destination,
            "destination_library": targets[destination], "reason": reason,
            "confidence": row.get("io_confidence") or "MEDIUM"}


def apply_pressure(payload: dict, storage: dict, config: dict,
                   overrides: dict[int, dict] | None = None) -> dict:
    if not has_pressure(storage, config):
        payload["capacity_pressure"] = False
        payload["reserve_status"] = reserve_status(storage, payload["prediction"], config)
        payload["capacity_evictions"] = []; payload["capacity_moves"] = []; payload["reserve_unresolved"] = {}
        return payload
    retained = []
    for action in payload.get("actions", []):
        if action.get("action") == "UNINSTALL": retained.append(action)
        elif action.get("action") == "MOVE":
            payload.setdefault("suppressed_moves", []).append({**action,
                "proposed_destination": action.get("destination"),
                "reason": "NO MOVE — ordinary housekeeping deferred during capacity-pressure planning."})
    evictions = []; moves = []
    excluded = {int(action["appid"]) for action in retained}; moved: set[int] = set()
    prediction = _prediction(storage, retained)
    for _ in range(len(payload["games"]) * 3 + 1):
        status = reserve_status(storage, prediction, config)
        if not any(item["deficit_bytes"] > 0 for item in status.values()): break
        move = _relief_move(payload["games"], storage, prediction, config, excluded, moved,
                            overrides, moves)
        if move is not None:
            moves.append(move); moved.add(int(move["appid"]))
            prediction = _prediction(storage, [*retained, *evictions, *moves]); continue
        deficits = {role: item["deficit_bytes"] for role, item in status.items()
                    if item["deficit_bytes"] > 0}
        short_role = max(deficits, key=deficits.get)
        candidates = [r for r in _evictable_rows(payload["games"], storage, excluded | moved)
                      if _current_role(r, storage) == short_role]
        if not candidates: break
        row = min(candidates, key=retention_priority); evictions.append(_eviction_action(row, storage))
        excluded.add(int(row["appid"])); prediction = _prediction(storage, [*retained, *evictions, *moves])
    actions = [*retained, *evictions, *moves]; prediction = _prediction(storage, actions)
    status = reserve_status(storage, prediction, config)
    payload["capacity_pressure"] = True; payload["capacity_evictions"] = evictions; payload["capacity_moves"] = moves
    payload["actions"] = actions; payload["prediction"] = prediction; payload["reserve_status"] = status
    payload["reserve_unresolved"] = {role: item for role, item in status.items() if item["deficit_bytes"] > 0}
    payload.setdefault("summary", {})["actions"] = len(actions)
    payload["summary"]["bytes_to_move"] = sum(int(a["size_bytes"]) for a in actions if a["action"] == "MOVE")
    payload["summary"]["bytes_reclaimable"] = sum(int(a["size_bytes"]) for a in actions if a["action"] == "UNINSTALL")
    payload["summary"]["download_bytes_avoidable"] = 0
    payload["summary"]["bytes_to_download"] = 0
    return payload
