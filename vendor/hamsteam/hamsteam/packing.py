from __future__ import annotations

from .ranking import decision_priority


def path_within(path: str, mountpoint: str) -> bool:
    """True if path equals mountpoint or lies beneath it on a path boundary."""
    if not path or not mountpoint:
        return False
    if path == mountpoint:
        return True
    return path.startswith(mountpoint.rstrip("/") + "/")


def tier_budgets(storage: dict, config: dict) -> dict[str, float]:
    gib = 1024 ** 3
    nvme = storage["nvme"]
    budgets = {"NVME": nvme.capacity_bytes/gib - config["nvme"]["ollama_reserve_gib"]
               - config["nvme"]["operational_headroom_gib"] - config["nvme"]["patch_staging_reserve_gib"]}
    for disk in storage["sata"]:
        capacity=disk.capacity_bytes/gib
        budgets[disk.role] = capacity*(1-config["sata"]["permanent_free_fraction"])-config["sata"]["patch_staging_reserve_gib"]
    # Per-drive [balance.reserve_gib] holds, net of what the optional
    # reserve_workspace already occupies (mirrors capacity.minimum_free_fractions).
    balance = config.get("balance", {}) or {}
    holds = balance.get("reserve_gib", {}) or {}
    workspaces = balance.get("reserve_workspace", {}) or {}
    if holds:
        from .capacity import workspace_bytes  # lazy: capacity imports packing
        for role in budgets:
            if role not in holds:
                continue
            held = float(holds[role])
            if role in workspaces:
                held -= workspace_bytes(workspaces[role]) / gib
            budgets[role] -= max(0.0, held)
    # Reserves may meet or exceed capacity: an empty tier has a budget of 0, never less.
    return {role: max(0.0, value) for role, value in budgets.items()}


def _priority(row: dict) -> float:
    # Scored and unscored tracks remain distinct in reports. Packing gives both a
    # transparent common inclusion utility, with engagement carrying unscored games.
    return decision_priority(row)


def allocate(rows: list[dict], storage: dict, config: dict, benchmark: dict, overrides: dict[int, dict]) -> dict:
    budgets = tier_budgets(storage, config); used = {tier: 0.0 for tier in budgets}
    candidates = [r for r in rows if r["candidate_status"] in ("AUTO-SELECTED", "RECOMMENDED — NO CRITIC SCORE")]
    if str(config.get("machine", {}).get("profile", "")).lower() == "steamdeck":
        roles = ["NVME", *(disk.role for disk in storage["sata"])]
        def _has_force(item: dict) -> bool:
            return bool(str(overrides.get(item["appid"], {}).get("force_tier", "")))
        # Owner-forced rows are placed first so first-fit of higher-priority
        # rows cannot consume the space they were forced into. Rows without a
        # force_tier keep exactly the previous relative order.
        for row in sorted(
            candidates,
            key=lambda item: (_has_force(item), _priority(item), -float(item.get("size_gib") or 0.0)),
            reverse=True,
        ):
            need = float(row.get("size_gib") or 0.0)
            forced = str(overrides.get(row["appid"], {}).get("force_tier", "")).upper()
            choices = [role for role in roles if budgets[role] > 0 and used[role] + need <= budgets[role]]
            prefix = ""
            if forced and forced not in choices:
                if forced == "NVME":
                    why = "does not fit the NVME budget"
                elif forced in roles:
                    why = f"{forced} budget cannot hold it"
                elif forced.startswith("SSD"):
                    why = "no such SATA role"
                else:
                    why = "unsupported tier"
                prefix = f"force_tier {forced} not honored: {why}; "
            if not choices:
                row["candidate_status"] = "EXCLUDED CAPACITY"
                row["placement_reason"] = prefix + "Did not fit the Steam Deck safe storage budget."
                continue
            role = forced if forced in choices else choices[0]
            row["proposed_tier"] = role
            used[role] += need
            row["placement_reason"] = prefix + (
                "Steam Deck profile prefers internal storage first, then additional "
                "Steam libraries, while preserving configured free-space reserves."
            )
        return {"budgets": budgets, "used": used}
    # Scarce NVMe: benefit first, then inclusion priority per GiB. LOW-I/O is only
    # considered when the owner explicitly forces NVMe (mirrors backfill).
    def _forced_nvme(r):
        return str(overrides.get(r["appid"], {}).get("force_tier", "")).upper() == "NVME"
    nvme_candidates = sorted((r for r in candidates if r["io_sensitivity"] != "LOW" or _forced_nvme(r)),
                             key=lambda r:(_forced_nvme(r), r["io_score"], _priority(r), -r["size_gib"]), reverse=True)
    for row in nvme_candidates:
        override = overrides.get(row["appid"], {})
        if str(override.get("force_tier", "")).upper().startswith("SSD"): continue
        need = row["size_gib"]
        if budgets["NVME"] > 0 and used["NVME"]+need <= budgets["NVME"]:
            row["proposed_tier"]="NVME"; used["NVME"]+=need
            row["placement_reason"]="I/O model indicates plausible NVMe benefit; actual bytes fit inside the tier budget after disjoint reserves."
    # Prefer better measured SATA for bigger/update-heavier games, weakest tier for small simple games.
    perf = benchmark.get("results", {})
    sata_roles = [disk.role for disk in storage["sata"]]
    sata_roles.sort(key=lambda role:(perf.get(role,{}).get("mixed_qd8_total_iops",0),
                                     perf.get(role,{}).get("randread_qd1_iops",0)), reverse=True)
    remaining = sorted((r for r in candidates if not r["proposed_tier"]),
                       key=lambda r:(str(overrides.get(r["appid"], {}).get("force_tier", "")).upper() in sata_roles,
                                     _priority(r), r["io_score"], -r["size_gib"]), reverse=True)
    for row in remaining:
        forced = str(overrides.get(row["appid"], {}).get("force_tier", "")).upper()
        need = row["size_gib"]
        choices = [role for role in sata_roles if budgets[role] > 0 and used[role]+need <= budgets[role]]
        prefix = ""
        if forced and forced not in choices:
            if forced == "NVME":
                why = "does not fit the NVME budget"
            elif forced in sata_roles:
                why = f"{forced} budget cannot hold it"
            elif forced.startswith("SSD"):
                why = "no such SATA role"
            else:
                why = "unsupported tier"
            prefix = f"force_tier {forced} not honored: {why}; "
        if forced in choices: role=forced
        elif not choices:
            row["candidate_status"]="EXCLUDED CAPACITY"; row["placement_reason"]=prefix+"Did not fit any safe per-filesystem budget."
            continue
        else:
            # Balance by projected utilisation, not raw bytes. Performance is only
            # a tie-breaker: weak SATA remains useful for small, low-I/O titles.
            small_low_io = row["size_gib"] < 10 and row["io_sensitivity"] == "LOW"
            role=min(choices,key=lambda x:((used[x]+need)/budgets[x],
                     perf.get(x,{}).get("mixed_qd8_total_iops",0) * (1 if small_low_io else -1)))
        row["proposed_tier"]=role; used[role]+=need
        row["placement_reason"]=prefix+"SATA default; tier chosen using measured performance, size, and remaining safe capacity."
    return {"budgets":budgets,"used":used}


def path_within(path: str, mountpoint: str) -> bool:
    """True when path is the mountpoint or lies beneath it (path-boundary match)."""
    if not mountpoint or not path:
        return False
    if path == mountpoint:
        return True
    base = mountpoint.rstrip("/")
    return path == base or path.startswith(base + "/")


def role_for_library(path: str, disks) -> str | None:
    """Role owning path: exact target_path match first, else longest mountpoint."""
    if not path:
        return None
    disks = list(disks)
    for disk in disks:
        if path == disk.target_path:
            return disk.role
    best_role, best_len = None, -1
    for disk in disks:
        if path_within(path, disk.mountpoint):
            length = len(disk.mountpoint.rstrip("/"))
            if length > best_len:
                best_role, best_len = disk.role, length
    return best_role


def simulate_migration(rows: list[dict], storage: dict) -> dict:
    disks={"NVME":storage["nvme"],**{d.role:d for d in storage["sata"]}}
    free={role:disk.available_bytes/1024**3 for role,disk in disks.items()}
    actionable=[r for r in rows if r["migration_action"].startswith(("MOVE_","INSTALL_")) or
                (r["migration_action"]=="REMOVE_OR_LEAVE_UNINSTALLED" and r["currently_installed"])]
    def current_role(row):
        return role_for_library(row["current_library"], disks.values())
    def order(row):
        source=current_role(row); action=row["migration_action"]
        if action.startswith("MOVE_TO_SSD") and source=="NVME": return 0
        if action=="REMOVE_OR_LEAVE_UNINSTALLED" and source=="NVME": return 1
        if action.startswith(("MOVE_TO_SSD","INSTALL_SSD")): return 2
        return 3
    actionable.sort(key=lambda r:(order(r),-r["size_gib"]))
    snapshots=[]
    pending=list(actionable)
    while pending:
        # Preserve the preferred order where possible, but do not fail a safe
        # plan merely because a later move first needs to free its destination.
        selected=None
        for index,candidate in enumerate(pending):
            action=candidate["migration_action"]
            destination=candidate["proposed_tier"] or None
            if (action.startswith(("MOVE_","INSTALL_")) and
                    free[destination] < float(candidate["size_gib"])):
                continue
            selected=index; break
        if selected is None:
            blocked=", ".join(str(row["appid"]) for row in pending)
            raise ValueError(f"no remaining migration step fits current destination space: {blocked}")
        row=pending.pop(selected); number=len(snapshots)+1
        action=row["migration_action"]; size=float(row["size_gib"]); source=current_role(row)
        destination=row["proposed_tier"] or None
        before=dict(free); during=dict(free)
        if action.startswith("MOVE_"):
            if source is None: raise ValueError(f"move source is not a target tier for {row['appid']}")
            during[destination]-=size  # Source is deliberately still occupied until verification.
            free=dict(during); free[source]+=size
        elif action.startswith("INSTALL_"):
            during[destination]-=size; free=dict(during)
        else:
            if source is not None: free[source]+=size
            during=dict(before)
        if min(during.values()) < -1e-9 or min(free.values()) < -1e-9:
            raise ValueError(f"physical capacity exceeded at step {number}")
        snapshots.append({"step":number,"row":row,"source":source,"destination":destination,
                          "before":before,"during_copy":during,"after_verified_source_removal":dict(free)})
    return {"initial_free":{role:disk.available_bytes/1024**3 for role,disk in disks.items()},
            "final_free":free,"steps":snapshots,
            "minimum_nvme_free":min([storage["nvme"].available_bytes/1024**3]+[s["during_copy"]["NVME"] for s in snapshots]+[s["after_verified_source_removal"]["NVME"] for s in snapshots])}


def migration_action(row: dict, storage: dict) -> str:
    if not row["proposed_tier"]:
        return "REMOVE_OR_LEAVE_UNINSTALLED" if not row["candidate_status"].startswith("MANUAL") else "MANUAL_REVIEW"
    target = storage["nvme"] if row["proposed_tier"]=="NVME" else next(x for x in storage["sata"] if x.role==row["proposed_tier"])
    if not row["currently_installed"]:
        return "INSTALL_NVME" if target.role=="NVME" else f"INSTALL_{target.role}"
    current = row["current_library"]
    if current == target.target_path or (target.role=="NVME" and path_within(current, target.mountpoint)):
        return "KEEP"
    return "MOVE_TO_NVME" if target.role=="NVME" else f"MOVE_TO_{target.role}"


def assign_actions(rows: list[dict], storage: dict) -> None:
    for row in rows: row["migration_action"] = migration_action(row, storage)
