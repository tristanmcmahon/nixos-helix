from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path

from . import backfill as backfill_data
from . import benchmark as benchmark_data
from . import critics
from . import compatibility as compatibility_data
from . import removed as removed_data
from .actuator import SteamActuator, validate_plan
from .balance import INELIGIBLE, build_plan as build_balance_plan, write_plan as write_balance_plan
from .config import load_config, load_overrides
from .metadata import fetch, load_cache
from .packing import allocate, assign_actions
from .planner import build_rows
from .reporting import write_reports
from .storage import SafetyError, discover, topology_fingerprint, validate_fingerprint
from .steam import discover as discover_steam

INELIGIBLE.add("REMOVED")
GIB=1024**3


def visibility() -> str:
    try:
        result=subprocess.run(["gh","repo","view","--json","visibility","--jq",".visibility"],
                              check=True,text=True,capture_output=True,timeout=10)
        return result.stdout.strip().upper()
    except (FileNotFoundError,subprocess.SubprocessError): return "UNKNOWN"


def paths(root: Path) -> dict:
    return {"config":root/"hamsteam.toml","overrides":root/"overrides.toml",
            "removed":root/"removed-games.json","observed":root/"hamsteam-observed.runtime.json",
            "cache":root/"cache/store","critics":root/"cache/critics","compatibility":root/"cache/linux",
            "benchmark":root/"cache/benchmarks.json",
            "legacy":Path("/mnt/games_nvme/.hamsteam-work/store")}


def context(root: Path, require_writable: bool=True):
    p=paths(root); config=load_config(p["config"]); overrides=load_overrides(p["overrides"])
    storage=discover(config,require_writable=require_writable); steam=discover_steam()
    metadata=load_cache(p["cache"],p["legacy"]); critic_data=critics.load_cache(p["critics"])
    compatibility=compatibility_data.load_cache(p["compatibility"]); benchmark=benchmark_data.load(p["benchmark"])
    return p,config,overrides,storage,steam,metadata,critic_data,compatibility,benchmark


def _backfill_priority(row: dict) -> tuple:
    return backfill_data.priority(row)


def _compatibility_refresh_appids(rows: list[dict]) -> list[int]:
    """Refresh only live titles and genuinely placeable historical candidates."""
    candidates=[]
    for row in rows:
        if row.get("steam_support_component"):
            continue
        installed=bool(row.get("currently_installed"))
        viable_historical=(not installed and row.get("size_gib") is not None and
                           not str(row.get("candidate_status", "")).startswith("EXCLUDED"))
        if installed or viable_historical:
            candidates.append(row)
    candidates.sort(key=lambda row:(not row.get("currently_installed"),
                                    -float(row.get("install_priority") or 0),int(row["appid"])))
    return [int(row["appid"]) for row in candidates]


def _prepare_backfill(rows: list[dict], vacancies: int) -> tuple[list[int], list[int]]:
    """Legacy pure rating selection retained for compatibility tests.

    Live balance uses _prepare_safe_backfill below so a selected replacement must
    also have a safe destination before it counts as filling a vacancy.
    """
    eligible_statuses={"AUTO-SELECTED","RECOMMENDED — NO CRITIC SCORE"}
    pile=[]; original={}
    for row in rows:
        if (not row.get("currently_installed") and not row.get("removed") and
                row.get("candidate_status") in eligible_statuses):
            appid=int(row["appid"]); original[appid]=row["candidate_status"]
            row["candidate_status"]="PILE"
            row["proposed_tier"]=""
            row["placement_reason"]="Available for vacancy-driven backfill."
            pile.append(row)
    ranked=sorted(pile,key=_backfill_priority,reverse=True)
    selected=ranked[:max(0,vacancies)]
    for row in selected:
        row["candidate_status"]=original[int(row["appid"])]
        row["placement_reason"]="Selected from the pile to fill an active-library vacancy; tiering remains allocator-owned."
    return [int(row["appid"]) for row in selected], [int(row["appid"]) for row in ranked]


def _prepare_safe_backfill(rows: list[dict], vacancies: int, storage: dict, config: dict,
                           benchmark: dict, overrides: dict[int,dict]) -> tuple[list[int],list[int],dict[int,str]]:
    return backfill_data.prepare(rows,vacancies,storage,config,benchmark,overrides)


def _patch_backfill_payload(payload: dict, source_rows: list[dict], selected: list[int],
                            placements: dict[int,str], storage: dict) -> list[dict]:
    selected_set=set(selected)
    source={int(row["appid"]):row for row in source_rows}
    games={int(game["appid"]):game for game in payload["games"]}
    targets={disk.role:disk.target_path for disk in [storage["nvme"],*storage["sata"]]}
    payload["dispositions"]=[item for item in payload["dispositions"]
                             if not (int(item.get("appid",-1)) in selected_set and
                                     item.get("decision")=="MANUAL_INSTALL")]
    backfill=[]
    for appid in selected:
        tier=placements[appid]
        game=games[appid]
        original=source[appid]
        game["candidate_status"]=original["candidate_status"]
        game["proposed_tier"]=tier
        game["migration_action"]="INSTALL_NVME" if tier=="NVME" else f"INSTALL_{tier}"
        game["placement_reason"]=("Selected from the pile to fill an active-library vacancy; "
                                  "destination preserves the live reserve and normal tiering policy.")
        item={"appid":appid,"name":game["name"],
              "size_bytes":int(round(float(game.get("size_gib") or 0.0)*GIB)),
              "source":None,"destination":tier,"destination_library":targets[tier],
              "decision":"MANUAL_INSTALL",
              "reason":"Vacancy backfill; manual Steam installation is intentionally required."}
        payload["dispositions"].append(item)
        backfill.append(item)
    payload["backfill"]=backfill
    return backfill


def _rows_with_removed(p: dict, steam: dict, metadata: dict, config: dict, overrides: dict,
                       benchmark: dict, critic_data: dict,
                       compatibility: dict | None=None) -> tuple[list[dict],dict[int,dict],dict[int,dict],list[dict],int,int]:
    rows=build_rows(steam,metadata,config,overrides,benchmark,critic_data,compatibility)
    installed=set(int(appid) for appid in steam.get("installed",{}))
    newly_removed,target_active_count,active_count=removed_data.reconcile(
        p["removed"],p["observed"],rows,installed,overrides)
    removed=removed_data.load(p["removed"])
    removed_data.mark_rows(rows,removed)
    return rows,removed,removed_data.merge_overrides(overrides,removed),newly_removed,target_active_count,active_count


def plan(root: Path) -> dict:
    p,config,overrides,storage,steam,metadata,critic_data,compatibility,benchmark=context(root)
    expected={d.role:d.path for d in [storage["nvme"],*storage["sata"]]}
    if benchmark_data.is_stale(benchmark,config["benchmark"]["max_age_days"],expected):
        print("WARNING: benchmark cache is absent/stale or hardware identity changed; I/O confidence is reduced.")
    rows,_,effective_overrides,newly_removed,target_active_count,active_count=_rows_with_removed(
        p,steam,metadata,config,overrides,benchmark,critic_data,compatibility)
    vacancies=max(0,target_active_count-active_count)
    selected,_,placements=_prepare_safe_backfill(rows,vacancies,storage,config,benchmark,effective_overrides)
    for entry in newly_removed:
        print(f"Detected Steam uninstall: {entry['name']} ({entry['appid']}); added to removed-games.json.")
    allocation=allocate(rows,storage,config,benchmark,effective_overrides)
    for row in rows:
        appid=int(row["appid"])
        if appid in placements:
            row["proposed_tier"]=placements[appid]
    assign_actions(rows,storage)
    summary=write_reports(root,rows,storage,steam,allocation,benchmark,config,visibility())
    print("HAMSTEAM PLAN\n")
    print(f"Root disk:\n  {storage['root_disk']} — FORBIDDEN")
    for disk in [storage["nvme"],*storage["sata"]]:
        print(f"\n{disk.role}:\n  {disk.model or disk.path}\n  budget: {allocation['budgets'][disk.role]:.1f} GiB\n  planned: {allocation['used'][disk.role]:.1f} GiB")
    print(f"\nActive library target: {target_active_count}; installed active: {active_count}; vacancies: {vacancies}")
    print(f"Safely placeable backfill selected: {len(selected)}")
    if len(selected)<vacancies:
        print(f"Backfill shortfall: {vacancies-len(selected)} vacancy/vacancies cannot currently be filled without violating capacity or reserve policy.")
    print(f"Manual review: {summary['manual']}")
    print(f"Migration steps: {summary['migration_steps']}")
    print("\nNO CHANGES HAVE BEEN MADE.")
    return summary


def preflight(root: Path, plan_path: Path) -> None:
    config=load_config(root/"hamsteam.toml"); actual=discover(config)
    payload=json.loads(plan_path.read_text()); validate_fingerprint(payload["topology"],topology_fingerprint(actual))
    generated=dt.datetime.fromisoformat(payload["generated_at"])
    if dt.datetime.now(dt.timezone.utc)-generated > dt.timedelta(days=config["plan"]["max_age_days"]):
        raise SafetyError("Plan is stale; regenerate it before review or execution")
    print("PREFLIGHT PASSED (planning validation only; no execution mode exists).")


def balance(root: Path, apply: bool=False, yes: bool=False, plan_path: Path | None=None) -> dict:
    plan_path=plan_path or root/"hamsteam-balance-plan.json"
    if apply:
        if not plan_path.exists():
            raise SafetyError(f"Balance plan does not exist: {plan_path}; run balance first")
        payload=json.loads(plan_path.read_text())
        _,config,_,storage,steam,_,_,_,_=context(root,require_writable=True)
        validate_plan(payload,storage,steam)
        actions=payload["actions"]
        print(f"Validated saved plan: {len(actions)} actions, "
              f"{payload['summary']['bytes_to_move']/1024**3:.2f} GiB to move, "
              f"{payload['summary']['bytes_reclaimable']/1024**3:.2f} GiB reclaimable.")
        if not actions:
            print("Current layout is good enough. Nothing to apply.")
            return payload
        if not yes and input("Apply these Steam-supported actions? [y/N] ").strip().lower() not in ("y","yes"):
            print("No changes made."); return payload
        volumes={disk.role:steam["library_indices"].get(disk.target_path)
                 for disk in [storage["nvme"],*storage["sata"]]}
        if any(value is None for value in volumes.values()):
            raise SafetyError("A target Steam library has no stable volume index")
        SteamActuator(discover_steam,timeout_seconds=config["balance"]["steam_action_timeout_seconds"]).apply(actions,volumes)
        print("All supported actions completed and were verified by live Steam discovery.")
        return payload
    p,config,overrides,storage,steam,metadata,critic_data,compatibility,benchmark=context(root,require_writable=False)
    rows,removed,effective_overrides,newly_removed,target_active_count,active_count=_rows_with_removed(
        p,steam,metadata,config,overrides,benchmark,critic_data,compatibility)
    vacancies=max(0,target_active_count-active_count)
    selected,pile,placements=_prepare_safe_backfill(
        rows,vacancies,storage,config,benchmark,effective_overrides)
    payload=build_balance_plan(rows,storage,steam,config,benchmark,effective_overrides)
    payload["removed_games"]=[removed[appid] for appid in sorted(removed)]
    payload["newly_removed_games"]=newly_removed
    payload["active_library"]={"target_count":target_active_count,"installed_count":active_count,
                               "vacancies":vacancies,"pile_appids":pile}
    _patch_backfill_payload(payload,rows,selected,placements,storage)
    json_path,report_path=write_balance_plan(root,payload)
    if newly_removed:
        print("Detected Steam removals:")
        for entry in newly_removed:
            print(f"  {entry['name']} ({entry['appid']}) -> graveyard")
        print()
    print(report_path.read_text())
    print(f"\nActive library: {active_count}/{target_active_count}; vacancies: {vacancies}")
    if payload["backfill"]:
        print("Backfill selected through rating + live-safe tier allocator:")
        games={int(g["appid"]):g for g in payload["games"]}
        for item in sorted(payload["backfill"],key=lambda d:_backfill_priority(games[int(d["appid"])]),reverse=True):
            game=games[int(item["appid"])]; priority=game.get("install_priority")
            linux=game.get("linux_compatibility_tier","UNKNOWN")
            print(f"  {game['name']} (priority {'n/a' if priority is None else f'{priority:.2f}'}, Linux {linux}) -> {item.get('destination')}")
    if len(payload["backfill"])<vacancies:
        print(f"Backfill shortfall: {vacancies-len(payload['backfill'])} vacancy/vacancies have no candidate that currently fits without violating capacity or reserve policy.")
    elif not vacancies:
        print("No backfill required.")
    print(f"Structured plan: {json_path}")
    print("NO STEAM CHANGES HAVE BEEN MADE.")
    return payload


def show_removed(root: Path) -> dict[int,dict]:
    removed=removed_data.load(paths(root)["removed"])
    if not removed:
        print("No games have been explicitly removed.")
        return removed
    print("REMOVED GAMES")
    for appid,entry in sorted(removed.items(),key=lambda item:item[1].get("removed_at", "")):
        score=entry.get("desirability_score")
        linux=entry.get("linux_compatibility_tier") or "UNKNOWN"
        priority=entry.get("install_priority")
        print(f"{appid}: {entry.get('name')} — removed {entry.get('removed_at')} — score {'n/a' if score is None else score} — install priority {'n/a' if priority is None else priority} — Linux {linux} — {entry.get('reason')}")
    return removed


def main(argv: list[str] | None=None) -> int:
    parser=argparse.ArgumentParser(description="On-demand Steam storage auditor and allocator")
    parser.add_argument("command",choices=["discover","fetch-metadata","fetch-critics","fetch-linux","benchmark","plan","report","preflight","balance","removed"])
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--plan",type=Path,default=Path("steam-storage-plan.json"))
    parser.add_argument("--apply",action="store_true",help="apply the exact saved balance plan using supported Steam operations")
    parser.add_argument("--yes",action="store_true",help="confirm a balance apply non-interactively")
    args=parser.parse_args(argv)
    try:
        if args.command=="discover":
            _,_,_,storage,steam,_,_,_,_=context(args.root)
            print(json.dumps({"storage":topology_fingerprint(storage),"steam":{"root":steam["root"],"libraries":steam["libraries"],"accounts":[a["account_id"] for a in steam["accounts"]]}},indent=2))
        elif args.command=="fetch-metadata":
            p,config,_,_,steam,metadata,_,_,_=context(args.root)
            appids=sorted({appid for account in steam["accounts"] for appid,record in account["apps"].items() if record["minutes"]>config["eligibility"]["minimum_play_hours"]*60})
            fetch(
                appids,
                p["cache"],
                metadata,
                config["metadata"]["cache_max_age_days"],
                config["metadata"]["request_delay_seconds"],
                include_deck=str(config.get("machine", {}).get("profile", "")).lower() == "steamdeck",
            )
            print(f"Metadata cache contains {len(metadata)} records.")
        elif args.command=="fetch-critics":
            p,config,overrides,_,steam,metadata,critic_data,_,_=context(args.root)
            appids=sorted({appid for account in steam["accounts"] for appid,record in account["apps"].items()
                           if record["minutes"]>config["eligibility"]["minimum_play_hours"]*60 and
                           not ((metadata.get(appid) or {}).get("data") or {}).get("metacritic")})
            identities=dict(metadata)
            for appid in appids:
                data=dict((identities.get(appid) or {}).get("data") or {})
                install=steam["installed"].get(appid) or {}
                name=(overrides.get(appid) or {}).get("name") or data.get("name") or install.get("name")
                if name and not data.get("name"):
                    data["name"]=name
                    identities[appid]={**(identities.get(appid) or {}),"data":data}
            critics.fetch(appids,identities,p["critics"],critic_data,config["metadata"]["request_delay_seconds"],
                          config["metadata"]["cache_max_age_days"])
            print(f"Verified external critic cache contains {sum(x.get('score') is not None for x in critic_data.values())} records.")
        elif args.command=="fetch-linux":
            p,config,overrides,_,steam,metadata,critic_data,compatibility,benchmark=context(args.root)
            rows=build_rows(steam,metadata,config,overrides,benchmark,critic_data,compatibility)
            appids=_compatibility_refresh_appids(rows)
            print(f"Refreshing Linux evidence for {len(appids)} live/placeable title(s); installed titles first.")
            def progress(index:int,total:int,appid:int,state:str) -> None:
                if index==1 or index%10==0 or index==total:
                    print(f"  {index}/{total}: AppID {appid} — {state}")
            compatibility_data.fetch(appids,p["compatibility"],compatibility,
                                     config["metadata"]["cache_max_age_days"],
                                     config["metadata"].get("compatibility_request_delay_seconds",.5),
                                     progress)
            print(f"Linux compatibility cache contains {sum(x.get('success') for x in compatibility.values())} records.")
        elif args.command=="benchmark":
            p,_,_,storage,_,_,_,_,_=context(args.root)
            result=benchmark_data.run(storage,p["benchmark"])
            print(f"Recorded {len(result['results'])} filesystem benchmarks in {p['benchmark']}.")
        elif args.command in ("plan","report"): plan(args.root)
        elif args.command=="balance": balance(args.root,args.apply,args.yes,
                                                args.plan if args.plan != Path("steam-storage-plan.json") else None)
        elif args.command=="removed": show_removed(args.root)
        else: preflight(args.root,args.plan)
    except (SafetyError,RuntimeError,subprocess.CalledProcessError) as error:
        parser.error(str(error))
    return 0
