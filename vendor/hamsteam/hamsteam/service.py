from __future__ import annotations

import argparse
import contextlib
import fcntl
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import capacity as capacity_data
from . import removed as removed_data
from .capacity_command import balance as capacity_balance
from .config import load_config
from .root import resolve_root
from .storage import SafetyError, discover as discover_storage
from .steam import ACTIVE_STATE_MASK, discover as discover_steam

GIB=1024**3
# "AppRunning" can get stuck in Steam's own manifest after an unclean exit and never
# clears on its own; the service would then refuse to act forever. The other active bits
# (downloading/validating/staging/committing/...) are cleared promptly by Steam and stay
# trustworthy as reported.
APP_RUNNING_BIT=0x40


def _paths(root: Path) -> dict[str,Path]:
    return {
        "observed":root/"hamsteam-observed.runtime.json",
        "state":root/"hamsteam-service.runtime.json",
    }


def _load_state(path: Path) -> dict:
    if not path.exists(): return {}
    try: return json.loads(path.read_text())
    except (OSError,json.JSONDecodeError): return {}


def _save_state(path: Path, *, pending: bool) -> None:
    payload={"schema_version":1,"last_full_audit":datetime.now(timezone.utc).isoformat(),"pending":bool(pending)}
    path.write_text(json.dumps(payload,indent=2,sort_keys=True)+"\n")


def _full_audit_due(state: dict, interval_hours: float) -> bool:
    if state.get("pending"): return True
    stamp=state.get("last_full_audit")
    if not stamp: return True
    try: last=datetime.fromisoformat(stamp)
    except ValueError: return True
    if last.tzinfo is None: last=last.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)-last >= timedelta(hours=interval_hours)


def _steam_client_running() -> bool:
    uid=os.getuid()
    proc=Path("/proc")
    try: entries=list(proc.iterdir())
    except OSError: return False
    for entry in entries:
        if not entry.name.isdigit(): continue
        try:
            if entry.stat().st_uid != uid: continue
            comm=(entry/"comm").read_text(errors="ignore").strip()
        except (OSError,PermissionError): continue
        if comm=="steam": return True
    return False


def _confirmed_running_appids() -> set[int]:
    """AppIDs with a live same-user process actually reporting SteamAppId/SteamGameId."""
    uid=os.getuid()
    proc=Path("/proc")
    confirmed: set[int]=set()
    try: entries=list(proc.iterdir())
    except OSError: return confirmed
    for entry in entries:
        if not entry.name.isdigit(): continue
        try:
            if entry.stat().st_uid != uid: continue
            data=(entry/"environ").read_bytes()
        except (OSError,PermissionError): continue
        for key in (b"SteamAppId=",b"SteamGameId="):
            pos=data.find(key)
            if pos<0: continue
            value=data[pos+len(key):].split(b"\0",1)[0]
            if value and value not in (b"0",b"-1"):
                try: confirmed.add(int(value))
                except ValueError: pass
    return confirmed


def _steam_game_running() -> bool:
    """Conservatively detect a Steam-launched game from same-user process environments."""
    return bool(_confirmed_running_appids())


def _effective_active_appids(steam: dict) -> set[int]:
    """Active AppIDs, minus any whose only signal is a stale AppRunning manifest bit.

    A title counts as active if it's genuinely running (corroborated by a live process)
    or if any other active bit is set (those are cleared promptly by Steam and don't get
    stuck the way AppRunning can).
    """
    installed=steam.get("installed",{})
    active=set(steam.get("active_appids",[]))
    running_only={appid for appid in active
                  if int(installed.get(appid,{}).get("state_flags",0)) & ACTIVE_STATE_MASK == APP_RUNNING_BIT}
    if not running_only:
        return active
    confirmed=_confirmed_running_appids()
    return active-(running_only-confirmed)


def _observed_changed(observed_path: Path, steam: dict) -> bool:
    previous,_=removed_data.load_observed(observed_path)
    current={int(appid):item for appid,item in steam.get("installed",{}).items()}
    if set(previous)!=set(current): return True
    for appid,item in current.items():
        old=previous.get(appid,{})
        if old.get("current_library") and old.get("current_library")!=item.get("library"):
            return True
        old_size=old.get("size_gib")
        if old_size is not None and abs(float(old_size)-int(item.get("size_bytes") or 0)/GIB)>.05:
            return True
    return False


def _auto_safe(actions: list[dict]) -> bool:
    """Service acts only on steady-state maintenance, never cosmetic housekeeping moves."""
    for action in actions:
        kind=action.get("action"); reason=action.get("reason_code")
        if kind=="INSTALL" and reason=="CAPACITY_BACKFILL": continue
        if kind=="MOVE" and reason=="CAPACITY_REBALANCE": continue
        if kind=="UNINSTALL" and (reason=="CAPACITY_EVICTION" or action.get("confidence")=="HIGH"): continue
        return False
    return True


def _summary(payload: dict) -> str:
    actions=payload.get("actions",[])
    evictions=sum(a.get("reason_code")=="CAPACITY_EVICTION" for a in actions)
    moves=sum(a.get("reason_code")=="CAPACITY_REBALANCE" for a in actions)
    installs=sum(a.get("action")=="INSTALL" for a in actions)
    reclaimed=sum(int(a.get("size_bytes") or 0) for a in actions if a.get("action")=="UNINSTALL")/GIB
    queued=sum(int(a.get("size_bytes") or 0) for a in actions if a.get("action")=="INSTALL")/GIB
    parts=[]
    if evictions: parts.append(f"{evictions} capacity eviction(s), {reclaimed:.1f} GiB reclaimed")
    if moves: parts.append(f"{moves} required rebalance move(s)")
    if installs: parts.append(f"{installs} download(s), {queued:.1f} GiB queued")
    return "; ".join(parts) or f"{len(actions)} maintenance action(s)"


def _defer(reason: str) -> int:
    """Say in the journal why this run did nothing; a silent "Finished" hid a stuck service for days."""
    print(f"hamSteam maintenance: deferred: {reason}",file=sys.stderr)
    return 0


def _names(appids: set[int], steam: dict, limit: int = 4) -> str:
    installed=steam.get("installed",{})
    names=[(f"{installed[a]['name']} ({a})" if installed.get(a,{}).get("name") else f"AppID {a}") for a in sorted(appids)]
    return ", ".join(names[:limit])+(f" and {len(names)-limit} more" if len(names)>limit else "")


def maintain(root: Path) -> int:
    root=root.resolve()
    runtime=Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))
    runtime.mkdir(parents=True,exist_ok=True)
    lock_path=runtime/"hamsteam-maintain.lock"
    lock_fd=os.open(lock_path,os.O_CREAT|os.O_RDWR,0o600)
    try:
        try: fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return 0

        config=load_config(root/"hamsteam.toml")
        service_cfg=config.get("service",{})
        audit_hours=float(service_cfg.get("full_audit_interval_hours",24.0))
        auto_apply=bool(service_cfg.get("auto_apply",True))
        paths=_paths(root); state=_load_state(paths["state"])

        # Cheap probe: no recursive ancillary-size scan and absolutely no attempt to wake Steam.
        storage=discover_storage(config,require_writable=False)
        steam=discover_steam(include_usage=False)
        client_running=_steam_client_running()
        active=_effective_active_appids(steam)
        if active:
            return _defer("Steam is writing "+_names(active,steam))
        if client_running and _steam_game_running():
            return _defer("a Steam game is running")
        pressure=capacity_data.has_pressure(storage,config)
        changed=_observed_changed(paths["observed"],steam)
        if not pressure and not changed and not _full_audit_due(state,audit_hours):
            return 0

        # With automatic maintenance enabled there is no value in a heavy audit while Steam is
        # closed: the service deliberately refuses to wake it. Retry the cheap probe next timer.
        if auto_apply and not client_running:
            return _defer("Steam is closed and hamSteam never wakes it"+("; reserve pressure is waiting" if pressure else ""))

        # Full planning is infrequent: state changed, reserve pressure, pending work, or daily audit.
        planning_output=io.StringIO()
        with contextlib.redirect_stdout(planning_output):
            payload=capacity_balance(root,apply=False)
        actions=list(payload.get("actions",[]))
        if not actions:
            _save_state(paths["state"],pending=False)
            return 0
        if not _auto_safe(actions):
            _save_state(paths["state"],pending=False)
            return _defer("the plan needs an attended apply: "+_summary(payload))
        if not auto_apply:
            _save_state(paths["state"],pending=True)
            return _defer("auto_apply is off; pending: "+_summary(payload))

        # Recheck idleness immediately before acting. A game/download may have started during planning.
        if not _steam_client_running():
            _save_state(paths["state"],pending=True)
            return _defer("Steam closed during planning")
        latest=discover_steam(include_usage=False)
        if _effective_active_appids(latest) or _steam_game_running():
            _save_state(paths["state"],pending=True)
            return _defer("Steam became busy during planning")

        apply_output=io.StringIO()
        with contextlib.redirect_stdout(apply_output):
            capacity_balance(root,apply=True,yes=True)
        _save_state(paths["state"],pending=False)
        print("hamSteam maintenance: "+_summary(payload),file=sys.stderr)
        return 0
    except (SafetyError,RuntimeError,OSError,ValueError) as error:
        print(f"hamSteam maintenance error: {error}",file=sys.stderr)
        return 1
    finally:
        try: os.close(lock_fd)
        except OSError: pass


def main(argv: list[str]|None=None) -> int:
    parser=argparse.ArgumentParser(description="quiet hamSteam maintenance service")
    parser.add_argument("--root",type=Path)
    args=parser.parse_args(argv)
    return maintain(resolve_root(args.root))


if __name__=="__main__":
    raise SystemExit(main())
