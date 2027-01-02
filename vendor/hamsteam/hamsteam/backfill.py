from __future__ import annotations

from .capacity import minimum_free_fractions
from .packing import role_for_library, tier_budgets
from .ranking import decision_priority

GIB = 1024 ** 3
ELIGIBLE_STATUSES = {"AUTO-SELECTED", "RECOMMENDED — NO CRITIC SCORE"}


def priority(row: dict) -> tuple:
    engagement = row.get("engagement_priority") or 0.0
    return (decision_priority(row), engagement, -int(row["appid"]))


def _packing_priority(row: dict) -> float:
    return decision_priority(row)


def _current_role(row: dict, storage: dict) -> str | None:
    return role_for_library(row.get("current_library", ""), [storage["nvme"], *storage["sata"]])


def _place(rows: list[dict], candidates: list[dict], storage: dict, config: dict,
           benchmark: dict, overrides: dict[int, dict]) -> dict[int, str]:
    """Place a candidate set without assuming any existing game will move first.

    This mirrors the normal allocator's tier preferences, but starts from the live
    installed layout and requires both the normal game budget and the live free-space
    reserve to remain valid after each proposed manual install.
    """
    disks = {d.role: d for d in [storage["nvme"], *storage["sata"]]}
    budgets = tier_budgets(storage, config)
    used = {role: 0.0 for role in disks}
    for row in rows:
        if not row.get("currently_installed"):
            continue
        role = _current_role(row, storage)
        if role:
            used[role] += float(row.get("size_gib") or 0.0)

    minimum_free = minimum_free_fractions(storage, config)
    live_room = {
        role: max(0.0, disk.available_bytes / GIB - disk.capacity_bytes / GIB * minimum_free[role])
        for role, disk in disks.items()
    }
    placements: dict[int, str] = {}

    if str(config.get("machine", {}).get("profile", "")).lower() == "steamdeck":
        roles = ["NVME", *(disk.role for disk in storage["sata"])]
        def _forced_role(item: dict) -> str:
            return str(overrides.get(int(item["appid"]), {}).get("force_tier", "")).upper()

        for row in sorted(
            candidates,
            key=lambda item: (bool(_forced_role(item)), _packing_priority(item),
                              -float(item.get("size_gib") or 0.0)),
            reverse=True,
        ):
            appid = int(row["appid"])
            need = float(row.get("size_gib") or 0.0)
            choices = [
                role for role in roles
                if used[role] + need <= budgets[role] and live_room[role] >= need
            ]
            if not choices:
                continue
            forced = str(overrides.get(appid, {}).get("force_tier", "")).upper()
            role = forced if forced in choices else choices[0]
            placements[appid] = role
            used[role] += need
            live_room[role] -= need
        return placements

    nvme_candidates = sorted(
        (row for row in candidates
         if row.get("io_sensitivity") != "LOW" or
         str(overrides.get(int(row["appid"]), {}).get("force_tier", "")).upper() == "NVME"),
        key=lambda row: (
            str(overrides.get(int(row["appid"]), {}).get("force_tier", "")).upper() == "NVME",
            row.get("io_score") or 0.0, _packing_priority(row), -float(row.get("size_gib") or 0.0)),
        reverse=True,
    )
    for row in nvme_candidates:
        appid = int(row["appid"])
        forced = str(overrides.get(appid, {}).get("force_tier", "")).upper()
        if forced.startswith("SSD"):
            continue
        need = float(row.get("size_gib") or 0.0)
        if used["NVME"] + need <= budgets["NVME"] and live_room["NVME"] >= need:
            placements[appid] = "NVME"
            used["NVME"] += need
            live_room["NVME"] -= need

    perf = benchmark.get("results", {})
    sata_roles = [disk.role for disk in storage["sata"]]
    sata_roles.sort(
        key=lambda role: (perf.get(role, {}).get("mixed_qd8_total_iops", 0),
                          perf.get(role, {}).get("randread_qd1_iops", 0)),
        reverse=True,
    )
    remaining = sorted(
        (row for row in candidates if int(row["appid"]) not in placements),
        key=lambda row: (
            str(overrides.get(int(row["appid"]), {}).get("force_tier", "")).upper() in sata_roles,
            _packing_priority(row), row.get("io_score") or 0.0,
            -float(row.get("size_gib") or 0.0)),
        reverse=True,
    )
    for row in remaining:
        appid = int(row["appid"])
        forced = str(overrides.get(appid, {}).get("force_tier", "")).upper()
        if forced == "NVME":
            continue
        need = float(row.get("size_gib") or 0.0)
        choices = [role for role in sata_roles
                   if used[role] + need <= budgets[role] and live_room[role] >= need]
        if forced:
            if forced not in choices:
                continue
            role = forced
        elif not choices:
            continue
        else:
            small_low_io = need < 10 and row.get("io_sensitivity") == "LOW"
            role = min(
                choices,
                key=lambda candidate: (
                    (used[candidate] + need) / budgets[candidate],
                    perf.get(candidate, {}).get("mixed_qd8_total_iops", 0) *
                    (1 if small_low_io else -1),
                ),
            )
        placements[appid] = role
        used[role] += need
        live_room[role] -= need

    return placements


def prepare(rows: list[dict], vacancies: int, storage: dict, config: dict,
            benchmark: dict, overrides: dict[int, dict]) -> tuple[list[int], list[int], dict[int, str]]:
    """Select the highest-rated safely placeable games until vacancies are filled.

    Inclusion is rating-first. Tier assignment keeps the normal allocator's I/O-first
    NVMe policy and SATA balancing, but never depends on a hypothetical move happening
    before the user performs the manual Steam install.
    """
    from .balance import _eligibility  # local import avoids an import cycle

    pile: list[dict] = []
    original_status: dict[int, str] = {}
    for row in rows:
        if (not row.get("currently_installed") and not row.get("removed") and
                row.get("candidate_status") in ELIGIBLE_STATUSES):
            appid = int(row["appid"])
            if _eligibility(row, (overrides or {}).get(appid, {}))[0] != "ELIGIBLE":
                continue
            original_status[appid] = row["candidate_status"]
            row["candidate_status"] = "PILE"
            row["proposed_tier"] = ""
            row["placement_reason"] = "Available for vacancy-driven backfill."
            pile.append(row)

    ranked = sorted(pile, key=priority, reverse=True)
    selected_rows: list[dict] = []
    placements: dict[int, str] = {}
    for candidate in ranked:
        if len(selected_rows) >= max(0, vacancies):
            break
        trial = [*selected_rows, candidate]
        trial_placements = _place(rows, trial, storage, config, benchmark, overrides)
        if len(trial_placements) == len(trial):
            selected_rows = trial
            placements = trial_placements

    selected_ids = [int(row["appid"]) for row in selected_rows]
    for row in selected_rows:
        appid = int(row["appid"])
        row["candidate_status"] = original_status[appid]
        row["proposed_tier"] = placements[appid]
        row["placement_reason"] = (
            "Selected from the pile to fill an active-library vacancy; destination "
            "preserves the live reserve and normal tiering policy."
        )

    return selected_ids, [int(row["appid"]) for row in ranked], placements
