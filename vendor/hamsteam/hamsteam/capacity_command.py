from __future__ import annotations

import argparse
from pathlib import Path

from . import capacity as capacity_data
from . import removed as removed_data
from .actuator import SteamActuator
from .balance import INELIGIBLE, build_plan as build_balance_plan, write_plan as write_balance_plan
from .cli import GIB, _backfill_priority, _patch_backfill_payload, _prepare_safe_backfill, _rows_with_removed, context, paths
from .packing import path_within, role_for_library
from .plan_schema import load_plan, validate_plan_age, validate_plan_document
from .protection import OWNER_MOVE, dependents, describe, is_protected
from .storage import SafetyError, topology_fingerprint
from .steam import discover as discover_steam


def _role_for_install(installed: dict, storage: dict) -> str | None:
    return role_for_library(installed.get("library", ""), [storage["nvme"], *storage["sata"]])


def _acknowledge_completed_capacity_evictions(root: Path, payload: dict,
                                               discover_fn=discover_steam) -> set[int]:
    planned={int(item["appid"]) for item in payload.get("capacity_evictions",[])}
    if not planned:
        return set()
    live=discover_fn()
    installed={int(appid) for appid in live.get("installed",{})}
    completed=planned-installed
    if completed:
        removed_data.acknowledge_capacity_evictions(paths(root)["observed"],completed)
    return completed


def _promote_backfill_to_installs(payload: dict, storage: dict, config: dict) -> None:
    """Convert safely placed backfill into first-class queued Steam INSTALL actions.

    The backfill selector already uses the current live layout. Ordinary housekeeping moves
    are therefore deferred whenever growth is pending so they cannot consume space that the
    selector reserved for downloads.
    """
    backfill=list(payload.get("backfill",[]))
    if not backfill:
        payload.setdefault("summary", {})["bytes_to_download"] = 0
        return

    selected={int(item["appid"]) for item in backfill}
    retained=[]
    for action in payload.get("actions",[]):
        if action.get("action")=="MOVE":
            payload.setdefault("suppressed_moves",[]).append({
                **action,
                "proposed_destination":action.get("destination"),
                "reason":"NO MOVE — ordinary housekeeping deferred while capacity backfill is pending.",
            })
        else:
            retained.append(action)

    payload["dispositions"]=[item for item in payload.get("dispositions",[])
                             if not (int(item.get("appid",-1)) in selected and
                                     item.get("decision")=="MANUAL_INSTALL")]
    installs=[]
    for item in backfill:
        installs.append({
            "action":"INSTALL",
            "reason_code":"CAPACITY_BACKFILL",
            "appid":int(item["appid"]),
            "name":item["name"],
            "size_bytes":int(item["size_bytes"]),
            "source":None,
            "destination":item["destination"],
            "destination_library":item["destination_library"],
            "reason":"Capacity backfill selected by rating and live-safe tier policy.",
            "confidence":"HIGH",
        })

    payload["actions"]=[*retained,*installs]
    payload["backfill"]=installs
    payload["prediction"]=capacity_data.predict_actions(storage,payload["actions"])
    payload["reserve_status"]=capacity_data.reserve_status(storage,payload["prediction"],config)
    payload["reserve_unresolved"]={role:item for role,item in payload["reserve_status"].items()
                                   if item["deficit_bytes"]>0}
    summary=payload.setdefault("summary",{})
    summary["actions"]=len(payload["actions"])
    summary["bytes_to_move"]=sum(int(a["size_bytes"]) for a in payload["actions"] if a["action"]=="MOVE")
    summary["bytes_reclaimable"]=sum(int(a["size_bytes"]) for a in payload["actions"] if a["action"]=="UNINSTALL")
    summary["bytes_to_download"]=sum(int(a["size_bytes"]) for a in installs)


OWNER_MOVE_MAX_AGE_DAYS = 0.25     # an attended owner move must be applied within six hours of planning


def _validate_plan(plan: dict, storage: dict, steam: dict, config: dict,
                   overrides: dict[int, dict] | None = None) -> None:
    """Validate only action-relevant live facts, then re-simulate the exact execution order."""
    validate_plan_document(plan)
    validate_plan_age(plan,float(config["plan"]["max_age_days"]))
    if topology_fingerprint(storage) != plan["live_fingerprint"]["state"]["topology"]:
        raise SafetyError("Storage topology changed since planning; run hamSteam again")
    disks={disk.role:disk for disk in [storage["nvme"],*storage["sata"]]}
    games={int(game["appid"]):game for game in plan.get("games",[])}
    evictions={int(item["appid"]):item for item in plan.get("capacity_evictions",[])}
    backfill={int(item["appid"]):item for item in plan.get("backfill",[])}
    active={int(appid) for appid in steam.get("active_appids",[])}
    actions=list(plan.get("actions",[]))

    if plan.get("reserve_unresolved"):
        roles=", ".join(sorted(plan["reserve_unresolved"]))
        raise SafetyError(f"Plan cannot satisfy every reserve ({roles}); refusing apply")

    for action in actions:
        appid=int(action["appid"]); kind=action.get("action")
        if kind not in ("MOVE","UNINSTALL","INSTALL"):
            raise SafetyError(f"Unsupported hamSteam action {kind} for AppID {appid}")
        installed=steam.get("installed",{}).get(appid)
        if appid in active:
            raise SafetyError(f"Steam is actively writing AppID {appid}; apply stopped")

        if kind=="INSTALL":
            if installed:
                raise SafetyError(f"Backfill AppID {appid} is already installed; run hamSteam again")
            destination=action.get("destination")
            if destination not in disks or action.get("destination_library") != disks[destination].target_path:
                raise SafetyError(f"Invalid install destination for AppID {appid}")
            selected=backfill.get(appid)
            if (not selected or selected.get("destination") != destination or
                    int(action.get("size_bytes") or 0)<=0):
                raise SafetyError(f"Install is not backed by the saved safe backfill for AppID {appid}")
            continue

        if not installed or int(installed.get("size_bytes") or 0) != int(action.get("size_bytes") or 0):
            raise SafetyError(f"Installed state or size changed for AppID {appid}; run hamSteam again")
        source=_role_for_install(installed,storage)
        if source != action.get("source"):
            raise SafetyError(f"Source library changed for AppID {appid}; run hamSteam again")
        live=(overrides or {}).get(appid,{})
        protected=games.get(appid,{}).get("protected") or is_protected(live)
        if protected and kind in ("MOVE","UNINSTALL"):
            # Owner decision 2027-01-01: no automatic eviction or relocation of a protected title, checked against the
            # plan's facts AND the live overrides. Only an attended owner move, acknowledging live dependents, passes.
            if not (kind=="MOVE" and action.get("reason_code")==OWNER_MOVE):
                raise SafetyError(f"AppID {appid} is {describe(live) if is_protected(live) else 'protected'}; "
                                  f"refusing automatic {kind.lower()}")
            if plan.get("owner_move")!=action:
                raise SafetyError(f"Owner move provenance mismatch for AppID {appid}")
            missing=set(dependents(live))-set(action.get("acknowledged_dependents") or [])
            if missing:
                raise SafetyError(f"AppID {appid}: specialist dependents not acknowledged: {', '.join(sorted(missing))}")
        if action.get("reason_code")==OWNER_MOVE:
            if plan.get("owner_move")!=action or len(actions)!=1 or plan.get("backfill"):
                raise SafetyError(f"Owner move plan for AppID {appid} must contain exactly that one move")
            validate_plan_age(plan,OWNER_MOVE_MAX_AGE_DAYS)
        if kind=="MOVE":
            destination=action.get("destination")
            if destination not in disks or action.get("destination_library") != disks[destination].target_path:
                raise SafetyError(f"Invalid move destination for AppID {appid}")
            pin=str(live.get("force_tier","")).upper()
            if pin and destination!=pin:
                raise SafetyError(f"AppID {appid} is pinned to {pin}; refusing a move to {destination}")
        elif action.get("reason_code")=="CAPACITY_EVICTION":
            saved=evictions.get(appid); game=games.get(appid,{})
            if not saved or saved.get("source")!=source or game.get("eligibility")!="ELIGIBLE" or game.get("active"):
                raise SafetyError(f"Capacity eviction provenance changed for AppID {appid}")
        else:
            game=games.get(appid,{})
            if (game.get("eligibility") not in INELIGIBLE or
                    game.get("eligibility_confidence")!="HIGH" or action.get("confidence")!="HIGH"):
                raise SafetyError(f"Uninstall is not backed by high-confidence policy for AppID {appid}")

    capacity_data.validate_execution_reserves(storage,actions,config)


class ReportingSteamActuator(SteamActuator):
    def __init__(self, discover_steam, sleep=None, timeout_seconds: int = 14400,
                 cloud_sync_after_install: bool = True):
        kwargs={"timeout_seconds":timeout_seconds}
        if sleep is not None:
            kwargs["sleep"]=sleep
        super().__init__(discover_steam,**kwargs)
        self.cloud_sync_after_install=cloud_sync_after_install

    @staticmethod
    def _install_finished(state: dict, appid: int) -> bool:
        installed=state.get("installed",{}).get(appid)
        return bool(installed and int(installed.get("state_flags",0)) & 0x4 and
                    appid not in state.get("active_appids",[]))

    def apply(self, actions: list[dict], volume_indices: dict[str,int]) -> None:
        installs=[a for a in actions if a.get("action")=="INSTALL"]
        immediate=[a for a in actions if a.get("action")!="INSTALL"]
        print(f"Applying hamSteam plan: {sum(a['action']=='UNINSTALL' for a in immediate)} uninstall(s), "
              f"{sum(a['action']=='MOVE' for a in immediate)} move(s), {len(installs)} download(s) to queue.")

        for index,action in enumerate(immediate,start=1):
            current=self.discover_steam(); appid=int(action["appid"])
            if appid in current.get("active_appids",[]):
                raise SafetyError(f"Steam is actively writing AppID {appid}; apply stopped")
            if action["action"]=="UNINSTALL":
                suffix="; returning to candidate pile" if action.get("reason_code")=="CAPACITY_EVICTION" else ""
                print(f"  [{index}/{len(immediate)}] Uninstalling {action['name']} from {action['source']}{suffix}...")
                self._run("+app_uninstall",str(appid))
                self._wait(lambda state: appid not in state["installed"],f"uninstall {appid}")
                print("    done")
            elif action["action"]=="MOVE":
                destination=action["destination"]
                if destination not in volume_indices:
                    raise SafetyError(f"Steam volume index missing for {destination}")
                print(f"  [{index}/{len(immediate)}] Moving {action['name']}: {action['source']} -> {destination}...")
                self._run("+app_move",str(appid),str(volume_indices[destination]))
                self._wait(lambda state: state["installed"].get(appid,{}).get("library")==action["destination_library"],
                           f"move {appid}")
                print("    done")

        if installs:
            print(f"Queuing {len(installs)} download(s) in Steam:")
        for index,action in enumerate(installs,start=1):
            appid=int(action["appid"]); destination=action["destination"]
            if destination not in volume_indices:
                raise SafetyError(f"Steam volume index missing for {destination}")
            current=self.discover_steam()
            if appid in current.get("installed",{}):
                raise SafetyError(f"Backfill AppID {appid} is already installed; apply stopped")
            size_gib=int(action.get("size_bytes") or 0)/GIB
            print(f"  [{index}/{len(installs)}] {action['name']} ({appid}) -> {destination} ({size_gib:.1f} GiB)")
            self._run("+app_install",str(appid),str(volume_indices[destination]))
        if installs:
            print(f"Queued {len(installs)} download(s); Steam owns download ordering and progress.")
        if installs and self.cloud_sync_after_install:
            print("Waiting for completed installs, then refreshing Steam Cloud saves:")
            for index,action in enumerate(installs,start=1):
                appid=int(action["appid"])
                self._wait(lambda state,app=appid:self._install_finished(state,app),
                           f"install {appid} before Steam Cloud refresh")
                print(f"  [{index}/{len(installs)}] Refreshing {action['name']} ({appid}) from Steam Cloud")
                # Download-only is intentional: a fresh install must not upload empty
                # local state over an existing remote save.
                self._run("+cloud_sync_down",str(appid))
            print(f"Requested Steam Cloud refresh for {len(installs)} completed install(s).")


def _capacity_balance(root: Path) -> dict:
    p,config,overrides,storage,steam,metadata,critic_data,compatibility,benchmark=context(root,require_writable=False)
    rows,removed,effective_overrides,newly_removed,target_active_count,active_count=_rows_with_removed(
        p,steam,metadata,config,overrides,benchmark,critic_data,compatibility)
    active={int(appid) for appid in steam.get("active_appids",[])}
    for row in rows:
        appid=int(row["appid"]); row["active"]=appid in active
        install=steam.get("installed",{}).get(appid)
        row["installed_size_bytes"]=int(install["size_bytes"]) if install else None

    pressure=capacity_data.has_pressure(storage,config)
    selected=[]; pile=[]; placements={}
    if not pressure:
        selected,pile,placements=_prepare_safe_backfill(rows,len(rows),storage,config,benchmark,effective_overrides)

    payload=build_balance_plan(rows,storage,steam,config,benchmark,effective_overrides)
    payload["removed_games"]=[removed[appid] for appid in sorted(removed)]
    payload["newly_removed_games"]=newly_removed
    payload["active_library"]={"mode":"capacity-first","installed_count":active_count,
                               "legacy_target_count":target_active_count,"pile_appids":pile}

    if pressure:
        capacity_data.apply_pressure(payload,storage,config,effective_overrides)
        payload["backfill"]=[]
    else:
        payload["capacity_pressure"]=False
        payload["capacity_evictions"]=[]; payload["capacity_moves"]=[]; payload["reserve_unresolved"]={}
        _patch_backfill_payload(payload,rows,selected,placements,storage)
        _promote_backfill_to_installs(payload,storage,config)
        if not payload.get("backfill"):
            payload["prediction"]=capacity_data.predict_actions(storage,payload.get("actions",[]))
            payload["reserve_status"]=capacity_data.reserve_status(storage,payload["prediction"],config)
            payload["reserve_unresolved"]={role:item for role,item in payload["reserve_status"].items()
                                           if item["deficit_bytes"]>0}
            payload.setdefault("summary",{})["bytes_to_download"]=0

    json_path,report_path=write_balance_plan(root,payload)
    if newly_removed:
        print("Detected Steam removals:")
        for entry in newly_removed: print(f"  {entry['name']} ({entry['appid']}) -> graveyard")
        print()
    print(report_path.read_text())

    current=capacity_data.current_reserve_status(storage,config)
    if pressure:
        print("\nCAPACITY PRESSURE")
        for role,item in current.items():
            if item["deficit_bytes"]:
                print(f"  {role}: {item['deficit_bytes']/GIB:.2f} GiB below configured free-space reserve")
        reclaimed=sum(int(a["size_bytes"]) for a in payload.get("capacity_evictions",[]))/GIB
        moved=sum(int(a["size_bytes"]) for a in payload.get("capacity_moves",[]))/GIB
        print(f"Relief plan: {len(payload.get('capacity_evictions',[]))} eviction(s) returning to pile, "
              f"{len(payload.get('capacity_moves',[]))} balancing move(s); {reclaimed:.2f} GiB evicted, {moved:.2f} GiB moved.")
        if payload.get("reserve_unresolved"):
            details=", ".join(f"{r} short {v['deficit_bytes']/GIB:.2f} GiB" for r,v in payload["reserve_unresolved"].items())
            print(f"UNRESOLVED: {details}. Apply will refuse this plan.")
        else:
            print("Predicted post-apply state satisfies every configured free-space reserve.")
    elif payload.get("backfill"):
        print("\nSpare capacity available; automatic Steam backfill queued on --apply:")
        games={int(g["appid"]):g for g in payload["games"]}
        for item in sorted(payload["backfill"],key=lambda d:_backfill_priority(games[int(d["appid"])]),reverse=True):
            game=games[int(item["appid"])]
            score=game.get("desirability_score")
            print(f"  {game['name']} ({'unscored' if score is None else f'{score:.2f}'}) -> {item['destination']}")
    else:
        print("\nCapacity healthy. No safe additions or pressure-relief actions required.")
    print(f"Structured plan: {json_path}")
    print("NO STEAM CHANGES HAVE BEEN MADE.")
    return payload


def balance(root: Path,apply: bool=False,yes: bool=False,plan_path: Path|None=None) -> dict:
    plan_path=plan_path or root/"hamsteam-balance-plan.json"
    if not apply:
        return _capacity_balance(root)
    if not plan_path.exists():
        raise SafetyError(f"Balance plan does not exist: {plan_path}; run hamSteam first")
    payload=load_plan(plan_path)
    _,config,overrides,storage,steam,_,_,_,_=context(root,require_writable=True)
    print("Validating live disk state and saved hamSteam plan...")
    _validate_plan(payload,storage,steam,config,overrides)
    actions=payload.get("actions",[])
    print(f"Validated: {len(actions)} action(s), {payload['summary'].get('bytes_reclaimable',0)/GIB:.2f} GiB reclaimable, "
          f"{payload['summary'].get('bytes_to_move',0)/GIB:.2f} GiB to move, "
          f"{payload['summary'].get('bytes_to_download',0)/GIB:.2f} GiB to download.")
    if not actions:
        print("No hamSteam actions required."); return payload
    if not yes and input("Apply this hamSteam plan through Steam? [y/N] ").strip().lower() not in ("y","yes"):
        print("No changes made."); return payload
    volumes={disk.role:steam["library_indices"].get(disk.target_path) for disk in [storage["nvme"],*storage["sata"]]}
    if any(value is None for value in volumes.values()):
        raise SafetyError("A target Steam library has no stable volume index")
    cloud_sync_enabled=bool(config["balance"].get("cloud_sync_after_install",True))
    actuator=ReportingSteamActuator(
        lambda:discover_steam(include_usage=False),
        timeout_seconds=config["balance"]["steam_action_timeout_seconds"],
        cloud_sync_after_install=cloud_sync_enabled,
    )
    planned_evictions={int(item["appid"]) for item in payload.get("capacity_evictions",[])}
    try:
        actuator.apply(actions,volumes)
    except BaseException:
        try:
            _acknowledge_completed_capacity_evictions(root,payload)
        except Exception:
            pass
        raise
    completed=_acknowledge_completed_capacity_evictions(root,payload)
    if completed != planned_evictions:
        missing=", ".join(str(appid) for appid in sorted(planned_evictions-completed))
        raise SafetyError(f"Steam apply returned but capacity eviction state is inconsistent ({missing}); inspect before rerunning")
    if completed:
        print(f"Returned {len(completed)} capacity-evicted title(s) to the candidate pile; graveyard unchanged.")
    installs=sum(1 for action in actions if action.get("action")=="INSTALL")
    if installs and cloud_sync_enabled:
        print(f"Steam operations verified; {installs} replacement download(s) completed and "
              "their Steam Cloud refreshes were requested.")
    elif installs:
        print(f"Steam operations verified; {installs} replacement download(s) handed to Steam's queue.")
    else:
        print("Steam operations completed and were verified.")
    print("Run hamSteam again to verify the new steady state.")
    return payload


def main(argv: list[str]|None=None) -> int:
    parser=argparse.ArgumentParser(description="hamSteam capacity-first balance")
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--plan",type=Path,default=None)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--yes",action="store_true")
    args=parser.parse_args(argv)
    try:
        balance(args.root,args.apply,args.yes,args.plan)
    except (SafetyError,RuntimeError) as error:
        parser.error(str(error))
    return 0
