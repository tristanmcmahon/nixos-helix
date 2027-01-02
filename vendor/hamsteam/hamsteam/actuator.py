from __future__ import annotations

import shutil
import subprocess
import time

from .balance import INELIGIBLE, live_fingerprint
from .plan_schema import validate_plan_document
from .storage import SafetyError, topology_fingerprint


class SteamActuator:
    """Small, foreground-only wrapper around Steam-supported console actions."""

    def __init__(self, discover_steam, sleep=time.sleep, timeout_seconds: int = 14400):
        self.discover_steam=discover_steam; self.sleep=sleep; self.timeout_seconds=timeout_seconds
        self.steam=shutil.which("steam")
        if not self.steam: raise RuntimeError("Steam executable was not found")

    def _run(self, *arguments: str) -> None:
        subprocess.run([self.steam, "-console", *arguments], check=True)

    def _wait(self, predicate, description: str) -> None:
        deadline=time.monotonic()+self.timeout_seconds
        while time.monotonic() < deadline:
            if predicate(self.discover_steam()): return
            self.sleep(2)
        raise RuntimeError(f"Timed out waiting for Steam to finish {description}")

    def apply(self, actions: list[dict], volume_indices: dict[str, int]) -> None:
        for action in actions:
            current=self.discover_steam()
            if action["appid"] in current.get("active_appids", []):
                raise SafetyError(f"Steam is actively writing AppID {action['appid']}; apply stopped")
            if action["action"] == "UNINSTALL":
                self._run(f"+app_uninstall", str(action["appid"]))
                self._wait(lambda steam: action["appid"] not in steam["installed"], f"uninstall {action['appid']}")
            elif action["action"] == "MOVE":
                if action["destination"] not in volume_indices:
                    raise SafetyError(f"Steam volume index missing for {action['destination']}")
                self._run("+app_move", str(action["appid"]), str(volume_indices[action["destination"]]))
                self._wait(lambda steam: steam["installed"].get(action["appid"],{}).get("library") == action["destination_library"],
                           f"move {action['appid']}")
            else:
                raise SafetyError(f"Unsupported automatic action {action['action']}")


def validate_plan(plan: dict, storage: dict, steam: dict) -> None:
    validate_plan_document(plan)
    if topology_fingerprint(storage) != plan["live_fingerprint"]["state"]["topology"]:
        raise SafetyError("Storage topology changed since balance planning; generate a fresh plan")
    if live_fingerprint(storage, steam)["sha256"] != plan["live_fingerprint"]["sha256"]:
        raise SafetyError("Steam or filesystem state changed since balance planning; generate a fresh plan")
    disks={disk.role:disk for disk in [storage["nvme"],*storage["sata"]]}
    games={game["appid"]:game for game in plan.get("games",[])}
    active=set(steam.get("active_appids",[]))
    for action in plan.get("actions",[]):
        appid=action.get("appid"); installed=steam["installed"].get(appid)
        if action.get("action") not in ("MOVE","UNINSTALL"):
            raise SafetyError(f"Balance plan contains unsupported action for AppID {appid}")
        if not installed or installed["size_bytes"] != action.get("size_bytes"):
            raise SafetyError(f"Installed state or size no longer matches AppID {appid}")
        if appid in active:
            raise SafetyError(f"Steam is actively writing AppID {appid}")
        source=next((role for role,disk in disks.items()
                     if installed["library"] == disk.target_path or installed["library"].startswith(disk.mountpoint)),None)
        if source != action.get("source"):
            raise SafetyError(f"Source library no longer matches AppID {appid}")
        if action["action"] == "MOVE":
            destination=action.get("destination")
            if destination not in disks or action.get("destination_library") != disks[destination].target_path:
                raise SafetyError(f"Destination is not a registered balance target for AppID {appid}")
        else:
            game=games.get(appid,{})
            if (game.get("eligibility") not in INELIGIBLE or
                    game.get("eligibility_confidence") != "HIGH" or action.get("confidence") != "HIGH"):
                raise SafetyError(f"Uninstall is not backed by high-confidence ineligibility for AppID {appid}")
