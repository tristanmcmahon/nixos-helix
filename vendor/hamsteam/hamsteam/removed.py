from __future__ import annotations

import datetime as dt
import json
import os
import stat
import tempfile
from pathlib import Path

from .support import is_steam_support_component


POLICY_REMOVALS = {"DEAD", "LINUX_UNPLAYABLE", "REDUNDANT"}


def _atomic_write(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` atomically: a crash or power loss leaves the old file or the new one, never a truncated one.

    The new file keeps an existing file's permission bits; a new file gets the usual umask default (0666 & ~umask), as
    ``Path.write_text`` would. On any failure the target is untouched and the temporary file is removed."""
    path = Path(os.path.realpath(path))     # a symlinked state file is updated where it lives, never replaced by a copy
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        # os.umask is the only portable way to read the umask; hamSteam is single-threaded, so the brief change is safe.
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    try:
        dirfd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(dirfd)
    except OSError:
        pass
    finally:
        os.close(dirfd)


def load(path: Path) -> dict[int, dict]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    entries = payload.get("removed", payload if isinstance(payload, list) else [])
    return {int(entry["appid"]): entry for entry in entries}


def save(path: Path, removed: dict[int, dict]) -> None:
    payload = {"schema_version": 1, "removed": [removed[appid] for appid in sorted(removed)]}
    _atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _policy_removal(override: dict) -> bool:
    eligibility = str(override.get("eligibility", "")).upper()
    compatibility = str(override.get("linux_compatibility", "")).upper()
    edition = str(override.get("edition_decision", "")).upper()
    return (eligibility in POLICY_REMOVALS or compatibility == "UNPLAYABLE" or
            edition == "REDUNDANT" or bool(override.get("exclude")))


def load_observed(path: Path) -> tuple[dict[int, dict], int | None]:
    if not path.exists():
        return {}, None
    payload = json.loads(path.read_text())
    entries = payload.get("installed", {})
    installed = {int(appid): dict(value) for appid, value in entries.items()}
    target = payload.get("target_active_count")
    return installed, int(target) if target is not None else None


def _observed_row(row: dict) -> dict:
    return {
        "appid": int(row["appid"]),
        "name": row.get("name"),
        "desirability_score": row.get("desirability_score"),
        "engagement_priority": row.get("engagement_priority"),
        "install_priority": row.get("install_priority"),
        "linux_compatibility_score": row.get("linux_compatibility_score"),
        "linux_compatibility_tier": row.get("linux_compatibility_tier"),
        "linux_compatibility_confidence": row.get("linux_compatibility_confidence"),
        "critic_score": row.get("critic_score"),
        "play_hours": row.get("play_hours"),
        "io_sensitivity": row.get("io_sensitivity"),
        "size_gib": row.get("size_gib"),
        "current_library": row.get("current_library", ""),
        "steam_support_component": bool(row.get("steam_support_component")),
    }


def save_observed(path: Path, rows: list[dict], installed_appids: set[int], target_active_count: int) -> None:
    by_appid = {int(row["appid"]): row for row in rows}
    installed = {str(appid): _observed_row(by_appid[appid])
                 for appid in sorted(installed_appids) if appid in by_appid}
    payload = {"schema_version": 3, "target_active_count": int(target_active_count), "installed": installed}
    _atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def acknowledge_capacity_evictions(path: Path, appids: set[int]) -> None:
    """Remove hamSteam-initiated capacity evictions from the observed baseline.

    This prevents the next reconciliation from mistaking an automatic pressure-relief
    uninstall for an explicit user removal. Capacity-evicted titles remain eligible pile
    members and may return later if ranking and free space allow it.
    """
    if not appids or not path.exists():
        return
    payload = json.loads(path.read_text())
    installed = dict(payload.get("installed", {}))
    changed = False
    for appid in appids:
        if str(appid) in installed:
            installed.pop(str(appid), None)
            changed = True
    if changed:
        payload["installed"] = installed
        payload["schema_version"] = max(int(payload.get("schema_version", 3)), 3)
        _atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _snapshot(row: dict, reason: str) -> dict:
    return {
        "appid": int(row["appid"]),
        "name": row.get("name", f"App {row['appid']}"),
        "removed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "reason": reason,
        "desirability_score": row.get("desirability_score"),
        "engagement_priority": row.get("engagement_priority"),
        "install_priority": row.get("install_priority"),
        "linux_compatibility_score": row.get("linux_compatibility_score"),
        "linux_compatibility_tier": row.get("linux_compatibility_tier"),
        "linux_compatibility_confidence": row.get("linux_compatibility_confidence"),
        "critic_score": row.get("critic_score"),
        "play_hours": row.get("play_hours"),
        "io_sensitivity": row.get("io_sensitivity"),
        "size_gib": row.get("size_gib"),
        "library_at_removal": row.get("current_library", ""),
        "steam_support_component": bool(row.get("steam_support_component")),
    }


def _count_active(appids: set[int], removed: dict[int, dict], overrides: dict[int, dict]) -> int:
    return sum(1 for appid in appids if appid not in removed and not _policy_removal(overrides.get(appid, {})))


def forgive_reinstalled(removed: dict[int, dict], previous: dict[int, dict],
                        installed_appids: set[int]) -> list[dict]:
    """Drop graveyard entries the owner reinstalled by hand; mutates ``removed``.

    A graveyard title that is installed now but was absent from the previous observed
    snapshot can only be a deliberate reinstall. Titles also in the previous snapshot
    (legacy data) are left alone.
    """
    installed = {int(appid) for appid in installed_appids}
    prior = {int(appid) for appid in previous}
    forgiven = []
    for appid in sorted(int(a) for a in removed):
        if appid in installed and appid not in prior:
            entry = removed.pop(appid, None)
            if entry is None:
                entry = removed.pop(str(appid), None)
            if entry is not None:
                forgiven.append(entry)
    return forgiven


def reconcile(path: Path, observed_path: Path, rows: list[dict], installed_appids: set[int],
              overrides: dict[int, dict]) -> tuple[list[dict], int, int]:
    """Detect explicit Steam-side uninstalls and retain legacy count metadata.

    Capacity and ranking now own the active-library size. The historical target count is
    kept only for compatibility and diagnostics; it is not a packing constraint.
    """
    previous, target_active_count = load_observed(observed_path)
    removed = load(path)
    by_appid = {int(row["appid"]): row for row in rows}
    newly = []

    if target_active_count is None:
        baseline = set(previous) if observed_path.exists() else set(installed_appids)
        target_active_count = _count_active(baseline, removed, overrides)

    if observed_path.exists():
        for appid in sorted(set(previous) - installed_appids):
            if appid in removed:
                continue
            source = previous.get(appid) or by_appid.get(appid) or {}
            if source.get("steam_support_component") or is_steam_support_component(appid, source.get("name")):
                continue
            if _policy_removal(overrides.get(appid, {})):
                continue
            # The observed snapshot is sufficient evidence. Manifest-only installs
            # may never acquire a localconfig playtime row and therefore disappear
            # from today's planner rows as soon as Steam removes the manifest.
            entry = _snapshot(source, "Uninstalled in Steam")
            removed[appid] = entry
            newly.append(entry)
        forgiven = forgive_reinstalled(removed, previous, installed_appids)
        if newly or forgiven:
            save(path, removed)

    active_count = _count_active(installed_appids, removed, overrides)
    save_observed(observed_path, rows, installed_appids, target_active_count)
    return newly, target_active_count, active_count


def mark_rows(rows: list[dict], removed: dict[int, dict]) -> None:
    for row in rows:
        entry = removed.get(int(row["appid"]))
        row["removed"] = bool(entry)
        row["removed_record"] = entry or None
        if entry:
            row["candidate_status"] = "REMOVED"
            row["proposed_tier"] = ""
            row["placement_reason"] = "Explicitly removed from the active library; excluded from automatic backfill."


def merge_overrides(overrides: dict[int, dict], removed: dict[int, dict]) -> dict[int, dict]:
    merged = {appid: dict(value) for appid, value in overrides.items()}
    for appid, entry in removed.items():
        current = dict(merged.get(appid, {}))
        current.update({
            "eligibility": "REMOVED",
            "eligibility_confidence": "HIGH",
            "eligibility_reason": entry.get("reason") or "Explicitly removed from the active library.",
        })
        merged[appid] = current
    return merged
