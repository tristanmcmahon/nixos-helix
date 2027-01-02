from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from .capacity import minimum_free_fractions
from .packing import allocate, assign_actions, path_within, role_for_library
from .plan_schema import stamp_plan, validate_plan_document
from .protection import dependents, describe, is_protected
from .storage import topology_fingerprint

GIB = 1024 ** 3
INELIGIBLE = {"DEAD", "LINUX_UNPLAYABLE", "REDUNDANT"}


def live_fingerprint(storage: dict, steam: dict) -> dict:
    installed = {str(appid): {"library": item["library"], "size_bytes": item["size_bytes"]}
                 for appid, item in sorted(steam["installed"].items())}
    payload = {
        "topology": topology_fingerprint(storage),
        "filesystems": {disk.role: {"used_bytes": disk.used_bytes,
                                     "available_bytes": disk.available_bytes}
                        for disk in [storage["nvme"], *storage["sata"]]},
        "installed": installed,
        "active_appids": sorted(steam.get("active_appids", [])),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return {"sha256": hashlib.sha256(encoded).hexdigest(), "state": payload}


def _eligibility(row: dict, override: dict) -> tuple[str, str, str]:
    value = str(override.get("eligibility", "ELIGIBLE")).upper()
    confidence = str(override.get("eligibility_confidence", "HIGH" if value == "ELIGIBLE" else "UNCERTAIN")).upper()
    reason = override.get("eligibility_reason") or override.get("reason") or "No high-confidence ineligibility evidence."
    compatibility = str(override.get("linux_compatibility", "")).upper()
    if compatibility == "UNPLAYABLE":
        value = "LINUX_UNPLAYABLE" if confidence == "HIGH" else "UNCERTAIN"
    elif compatibility == "UNCERTAIN":
        value, confidence = "UNCERTAIN", "UNCERTAIN"
    duplicate = str(override.get("edition_decision", "")).upper()
    if duplicate == "REDUNDANT":
        value = "REDUNDANT" if confidence == "HIGH" else "UNCERTAIN"
    elif duplicate == "UNCERTAIN":
        value, confidence = "UNCERTAIN", "UNCERTAIN"
    if value in INELIGIBLE and confidence != "HIGH":
        value = "UNCERTAIN"
    if override.get("exclude") and "eligibility" not in override:
        value, confidence = "REDUNDANT", "HIGH"
    return value, confidence, reason


def _role(row: dict, storage: dict) -> str | None:
    current = row.get("current_library", "")
    best, best_len = None, -1
    for disk in [storage["nvme"], *storage["sata"]]:
        if current == disk.target_path:
            return disk.role
        if path_within(current, disk.mountpoint) and len(disk.mountpoint.rstrip("/")) > best_len:
            best, best_len = disk.role, len(disk.mountpoint.rstrip("/"))
    return best


def _prediction(storage: dict, actions: list[dict]) -> dict:
    disks = {d.role: d for d in [storage["nvme"], *storage["sata"]]}
    used = {role: disk.used_bytes for role, disk in disks.items()}
    available = {role: disk.available_bytes for role, disk in disks.items()}
    for action in actions:
        size = action["size_bytes"]
        if action["action"] == "MOVE":
            used[action["source"]] -= size
            used[action["destination"]] += size
            available[action["source"]] += size
            available[action["destination"]] -= size
        elif action["action"] == "UNINSTALL":
            if action["source"] in used:
                used[action["source"]] -= size
                available[action["source"]] += size
    return {role: {"capacity_bytes": disk.capacity_bytes, "used_bytes": used[role],
                   "free_bytes": available[role],
                   "utilisation": used[role]/disk.capacity_bytes}
            for role, disk in disks.items()}


def _safe_order(actions: list[dict], storage: dict, minimum_free: dict[str,float]) -> tuple[list[dict],list[dict]]:
    disks={d.role:d for d in [storage["nvme"],*storage["sata"]]}
    available={role:disk.available_bytes for role,disk in disks.items()}
    pending=list(actions); ordered=[]
    while pending:
        selected=None
        for index,action in enumerate(pending):
            if action["action"] == "UNINSTALL": selected=index; break
            destination=action["destination"]
            floor=disks[destination].capacity_bytes*minimum_free[destination]
            if available[destination]-action["size_bytes"] >= floor:
                selected=index; break
        if selected is None: break
        action=pending.pop(selected); ordered.append(action)
        if action["action"] == "UNINSTALL":
            if action["source"] in available:
                available[action["source"]] += action["size_bytes"]
        else:
            available[action["destination"]] -= action["size_bytes"]
            available[action["source"]] += action["size_bytes"]
    return ordered,pending


def build_plan(rows: list[dict], storage: dict, steam: dict, config: dict,
               benchmark: dict, overrides: dict[int, dict]) -> dict:
    rows = copy.deepcopy(rows)
    active = set(steam.get("active_appids", []))
    eligible_for_packing = []
    target_paths={d.role:d.target_path for d in [storage["nvme"], *storage["sata"]]}
    for row in rows:
        override = overrides.get(row["appid"], {})
        eligibility, confidence, reason = _eligibility(row, override)
        if row.get("steam_support_component"):
            eligibility, confidence = "SYSTEM_COMPONENT", "HIGH"
            reason = "Steam-managed runtime or shared support package; preserve in place."
        row.update({"eligibility": eligibility, "eligibility_confidence": confidence,
                    "eligibility_reason": reason,
                    "duplicate_family": override.get("duplicate_family", ""),
                    "edition_decision": override.get("edition_decision", ""),
                    "protected": is_protected(override),
                    "dependents": dependents(override),
                    "active": row["appid"] in active})
        if eligibility == "SYSTEM_COMPONENT":
            row["candidate_status"] = "EXCLUDED STEAM SUPPORT COMPONENT"
        elif eligibility == "ELIGIBLE":
            # Existing eligible installs are preserved regardless of historical
            # playtime; ranking controls new installs, not surprise deletion.
            if (row["currently_installed"]
                    and not row["candidate_status"].startswith("MANUAL")
                    and not row["candidate_status"].startswith("EXCLUDED STEAM DECK POLICY")):
                row["candidate_status"] = "AUTO-SELECTED"
            if row["candidate_status"] in ("AUTO-SELECTED", "RECOMMENDED — NO CRITIC SCORE"):
                eligible_for_packing.append(row)
        elif eligibility == "UNCERTAIN":
            row["candidate_status"] = "MANUAL REVIEW — ELIGIBILITY UNCERTAIN"
        else:
            row["candidate_status"] = f"INELIGIBLE — {eligibility}"

    allocation = allocate(eligible_for_packing, storage, config, benchmark, overrides)
    assign_actions(eligible_for_packing, storage)
    cfg = config["balance"]
    sata = storage["sata"]
    sata_util = {d.role: d.used_bytes/d.capacity_bytes for d in sata}
    sata_spread = max(sata_util.values())-min(sata_util.values()) if sata else 0.0
    actions, suppressed, dispositions = [], [], []
    for row in rows:
        source = _role(row, storage)
        proposed = row.get("proposed_tier") or source
        size_bytes = int((steam["installed"].get(row["appid"]) or {}).get("size_bytes") or
                         round((row.get("size_gib") or 0)*GIB))
        base = {"appid": row["appid"], "name": row["name"], "size_bytes": size_bytes,
                "source": source, "destination": proposed,
                "destination_library": target_paths.get(proposed)}
        if row["eligibility"] in INELIGIBLE:
            if row["currently_installed"] and row["eligibility_confidence"] == "HIGH":
                if row["active"]:
                    dispositions.append({**base, "decision": "WAIT_FOR_DOWNLOAD", "reason": "Steam is actively writing this title."})
                elif row.get("protected"):
                    dispositions.append({**base, "decision": "KEEP", "reason": "PROTECTED — owner override forbids automatic uninstall."})
                elif size_bytes <= 0:
                    dispositions.append({**base, "decision": "KEEP",
                                         "reason": "NO UNINSTALL - installed size unknown; left in place."})
                else:
                    actions.append({**base, "action": "UNINSTALL", "reason": row["eligibility_reason"],
                                    "confidence": "HIGH"})
            else:
                dispositions.append({**base, "decision": "DO_NOT_INSTALL", "reason": row["eligibility_reason"]})
            continue
        if row["eligibility"] == "UNCERTAIN":
            dispositions.append({**base, "decision": "UNCERTAIN", "reason": row["eligibility_reason"]})
            continue
        action = row.get("migration_action", "")
        if row["active"] and action.startswith("MOVE_"):
            dispositions.append({**base, "decision": "WAIT_FOR_DOWNLOAD", "reason": "Steam is actively writing this title."})
            continue
        if row["currently_installed"] and source is None:
            dispositions.append({**base, "decision": "KEEP",
                                 "reason": "NO MOVE - current library is not on a managed disk; left in place."})
            continue
        if not row["currently_installed"]:
            if action.startswith("INSTALL_"):
                dispositions.append({**base, "decision": "MANUAL_INSTALL", "reason": "Desired install; automatic installation is intentionally unsupported."})
            continue
        if not action.startswith("MOVE_"):
            dispositions.append({**base, "decision": "KEEP", "reason": "Current placement matches the proposed tier."})
            continue
        if row.get("protected"):
            # Owner decision 2027-01-01: no automatic relocation of a protected title, not even to honour its pin.
            dispositions.append({**base, "decision": "KEEP",
                                 "reason": f"PROTECTED — {describe(overrides.get(row['appid'], {}))}; automatic relocation "
                                           "is forbidden. Use an attended owner move (hamsteam plan --move) if it must move."})
            continue
        move_reason = ""
        meaningful = False
        force_tier = str(overrides.get(row["appid"], {}).get("force_tier", "")).upper()
        if force_tier and force_tier == proposed and force_tier != source and not row["active"]:
            meaningful, move_reason = True, f"FORCED — owner force_tier override pins this title to {force_tier}."
        elif source == "NVME" and row["io_sensitivity"] == "LOW":
            meaningful, move_reason = True, "DEMOTE — low-I/O workload has negligible NVMe benefit."
        elif source != "NVME" and proposed == "NVME" and row["io_sensitivity"] == "HIGH":
            meaningful, move_reason = True, "PROMOTE — high-confidence storage-latency-sensitive workload."
        elif source and source.startswith("SSD_") and proposed.startswith("SSD_"):
            fullest=max(sata_util,key=sata_util.get); emptiest=min(sata_util,key=sata_util.get)
            if (sata_spread >= cfg["sata_rebalance_threshold_fraction"] and
                    source == fullest and proposed == emptiest):
                meaningful, move_reason = True, f"SATA rebalance — utilisation spread is {sata_spread:.1%}."
        if size_bytes/GIB > cfg["max_marginal_move_gib"] and not (
                source == "NVME" and row["io_sensitivity"] == "LOW"):
            meaningful = False
            move_reason = f"NO MOVE — {size_bytes/GIB:.1f} GiB migration cost exceeds the marginal-move limit."
        if meaningful and size_bytes <= 0:
            dispositions.append({**base, "decision": "KEEP",
                                 "reason": "NO MOVE - installed size unknown; left in place."})
        elif meaningful:
            actions.append({**base, "action": "MOVE", "reason": move_reason, "confidence": row["io_confidence"]})
        else:
            reason = move_reason or "NO MOVE — current layout is within the churn threshold."
            interesting = (source == "NVME" or proposed == "NVME" or
                           size_bytes/GIB >= cfg["interesting_suppressed_move_gib"] or
                           sata_spread >= cfg["sata_rebalance_threshold_fraction"]*.8)
            if interesting:
                suppressed.append({**base, "proposed_destination": proposed, "reason": reason})
            dispositions.append({**base, "decision": "KEEP", "reason": reason})

    prediction = _prediction(storage, actions)
    minimum_free = minimum_free_fractions(storage, config)
    # Greedy pass: non-MOVE actions (e.g. UNINSTALL) are always kept and counted;
    # each MOVE is kept only if it leaves its destination at or above the floor
    # on top of everything already kept.
    kept=[a for a in actions if a["action"] != "MOVE"]
    kept_ids={id(a) for a in kept}
    for action in actions:
        if action["action"] != "MOVE":
            continue
        trial=_prediction(storage, [a for a in actions if id(a) in kept_ids] + [action])
        dest=trial[action["destination"]]
        if dest["free_bytes"] / dest["capacity_bytes"] < minimum_free[action["destination"]]:
            suppressed.append({**action, "proposed_destination": action["destination"],
                               "reason": "NO MOVE — destination reserve would be violated."})
        else:
            kept_ids.add(id(action))
    safe_actions=[a for a in actions if id(a) in kept_ids]
    if len(safe_actions) != len(actions):
        actions=safe_actions; prediction=_prediction(storage, actions)
    actions,unordered=_safe_order(actions,storage,minimum_free)
    for action in unordered:
        suppressed.append({**action,"proposed_destination":action.get("destination"),
                           "reason":"NO MOVE — no execution order preserves every destination reserve."})
    prediction=_prediction(storage,actions)
    fingerprint=live_fingerprint(storage, steam)
    disks=[]
    for disk in [storage["nvme"], *storage["sata"]]:
        ancillary=sum(steam.get("library_usage",{}).get(disk.target_path,{}).values())
        disks.append({**disk.serialise(), "installed_count": sum(_role(r, storage)==disk.role for r in rows),
                      "installed_bytes": sum(int(round((r.get("size_gib") or 0)*GIB)) for r in rows if _role(r,storage)==disk.role),
                      "ancillary_bytes":ancillary,
                      "reserve_target_fraction": minimum_free[disk.role]})
    return stamp_plan({"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "live_fingerprint": fingerprint, "storage": disks, "prediction": prediction,
            "allocation": allocation, "actions": actions, "suppressed_moves": suppressed,
            "dispositions": dispositions, "games": rows,
            "summary": {"actions": len(actions), "bytes_to_move": sum(a["size_bytes"] for a in actions if a["action"]=="MOVE"),
                        "bytes_reclaimable": sum(a["size_bytes"] for a in actions if a["action"]=="UNINSTALL"),
                        "download_bytes_avoidable": 0}})


def render(plan: dict) -> str:
    def gib(value): return value/GIB
    lines=["# hamSteam on-demand balance", "", f"Generated: `{plan['generated_at']}`", "",
           "**READ-ONLY PLAN. No Steam operation has been performed.**", "",
           "hamSteam balancing is intentionally on-demand. It does not monitor or continuously rearrange Steam storage.", "",
           "## Storage summary", "", "| Tier | Label | Mount | Games | Installed GiB | Ancillary GiB | Capacity GiB | Used GiB | Free GiB | Used | Reserve | Predicted used |",
           "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for disk in plan["storage"]:
        predicted=plan["prediction"][disk["role"]]
        lines.append(f"| {disk['role']} | {disk['label']} | `{disk['mountpoint']}` | {disk['installed_count']} | {gib(disk['installed_bytes']):.1f} | {gib(disk['ancillary_bytes']):.1f} | {gib(disk['capacity_bytes']):.1f} | {gib(disk['used_bytes']):.1f} | {gib(disk['available_bytes']):.1f} | {disk['used_bytes']/disk['capacity_bytes']:.1%} | {disk['reserve_target_fraction']:.0%} | {predicted['utilisation']:.1%} |")
    groups={key:[] for key in ("ELIGIBLE","DEAD","LINUX_UNPLAYABLE","REDUNDANT","UNCERTAIN")}
    for game in plan["games"]: groups.setdefault(game["eligibility"],[]).append(game)
    lines += ["", "## Eligibility", ""]
    for key, games in groups.items(): lines.append(f"- {key}: {len(games)}")
    lines += ["", "## Linux compatibility and install priority", "",
              "Unknown compatibility is neutral. This score affects both backfill selection and capacity-eviction order.", "",
              "| App ID | Game | Linux | Confidence | Base desirability | Install / retention | Evidence |",
              "|---:|---|---:|---|---:|---:|---|"]
    compatibility_games=[game for game in plan["games"]
                         if not game.get("steam_support_component") and
                         (game.get("currently_installed") or
                          game.get("candidate_status") in {"AUTO-SELECTED","RECOMMENDED — NO CRITIC SCORE","PILE","PILE — CAPACITY"})]
    for game in sorted(compatibility_games,key=lambda item:(-float(item.get("install_priority") or 0),int(item["appid"]))):
        base=game.get("desirability_score")
        lines.append(f"| {game['appid']} | {game['name'].replace('|','/')} | {float(game.get('linux_compatibility_score',50)):.0f} ({game.get('linux_compatibility_tier','UNKNOWN')}) | {game.get('linux_compatibility_confidence','LOW')} | {'—' if base is None else base} | {game.get('install_priority','—')} | {game.get('linux_compatibility_evidence','').replace('|','/')} |")
    removals=[a for a in plan["actions"] if a["action"]=="UNINSTALL"]
    lines += ["", "## Removal candidates", ""]
    lines += ([f"- {a['name']} (`{a['appid']}`, {gib(a['size_bytes']):.2f} GiB): {a['reason']}" for a in removals] or ["None."])
    duplicate=[g for g in plan["games"] if g.get("duplicate_family")]
    lines += ["", "## Duplicate groups", ""]
    if duplicate:
        families={}
        for game in duplicate: families.setdefault(game["duplicate_family"],[]).append(game)
        for family,games in families.items():
            canonical=[g["name"] for g in games if g.get("edition_decision")=="KEEP_CANONICAL"]
            redundant=[g for g in games if g.get("edition_decision")=="REDUNDANT"]
            distinct=[g["name"] for g in games if g.get("edition_decision")=="KEEP_DISTINCT"]
            impact=sum(int(round((g.get("size_gib") or 0)*GIB)) for g in redundant)
            lines.append(f"- {family}: canonical={', '.join(canonical) or 'not declared'}; redundant={', '.join(g['name'] for g in redundant) or 'none'}; distinct={', '.join(distinct) or 'none'}; space impact={gib(impact):.2f} GiB.")
    else: lines.append("None declared.")
    lines += ["", "## NVMe", ""]
    for game in plan["games"]:
        source=role_for_library(
            game.get("current_library",""),
            [SimpleNamespace(role=d["role"], mountpoint=d["mountpoint"], target_path=d.get("target_path") or "")
             for d in plan["storage"]])
        action=next((a for a in plan["actions"] if a["appid"]==game["appid"]),None)
        if source=="NVME":
            decision="DEMOTE" if action and action["source"]=="NVME" else "KEEP"
            lines.append(f"- {decision} — {game['name']}: {action['reason'] if action else game['io_evidence']}")
        elif action and action["destination"]=="NVME":
            lines.append(f"- PROMOTE — {game['name']}: {action['reason']}")
    lines += ["", "## SATA balancing", ""]
    sata_moves=[a for a in plan["actions"] if a["action"]=="MOVE" and a["source"].startswith("SSD_") and a["destination"].startswith("SSD_")]
    lines += ([f"- {a['name']}: {a['source']} → {a['destination']} ({gib(a['size_bytes']):.2f} GiB) — {a['reason']}" for a in sata_moves] or ["No meaningful SATA-to-SATA moves recommended."])
    lines += ["", "## Suppressed moves", ""]
    lines += ([f"- {a['name']}: {a['reason']}" for a in plan["suppressed_moves"]] or ["None."])
    lines += ["", "## Action queue", ""]
    lines += ([f"- {a['action']} {a['name']} (`{a['appid']}`): {a['source']} → {a.get('destination') or 'NONE'}; {a['reason']}" for a in plan["actions"]] or ["Current layout is good enough. No moves or removals recommended."])
    summary=plan["summary"]
    lines += ["", "## Totals", "", f"- Bytes to move: {gib(summary['bytes_to_move']):.2f} GiB",
              f"- Bytes reclaimable: {gib(summary['bytes_reclaimable']):.2f} GiB",
              f"- Download bytes avoidable: {gib(summary['download_bytes_avoidable']):.2f} GiB", ""]
    return "\n".join(lines)


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


def write_plan(root: Path, plan: dict, *, stem: str = "hamsteam-balance") -> tuple[Path, Path]:
    validate_plan_document(plan)
    json_path=root/f"{stem}-plan.json"; report_path=root/f"{stem}-report.md"
    # Render before touching disk so a render failure leaves existing files intact.
    report_text=render(plan)+"\n"
    json_text=json.dumps(plan, indent=2, sort_keys=True)+"\n"
    _atomic_write_text(json_path, json_text)
    _atomic_write_text(report_path, report_text)
    return json_path, report_path
