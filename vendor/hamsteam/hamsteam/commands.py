from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__
from . import capacity as capacity_data
from .capacity_command import balance as capacity_balance
from .config import load_config
from .plan_schema import load_plan
from .root import resolve_root
from .storage import SafetyError, discover as discover_storage
from .steam import discover as discover_steam

DEFAULT_PLAN_NAME = "hamsteam-balance-plan.json"
LEGACY_COMMANDS = {
    "discover",
    "fetch-metadata",
    "fetch-critics",
    "fetch-linux",
    "benchmark",
    "report",
    "preflight",
    "removed",
}


def _plan_path(root: Path, value: Path | None) -> Path:
    return value.expanduser().resolve() if value else root / DEFAULT_PLAN_NAME


def _saved_plan_status(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "exists": False, "valid": None}
    try:
        payload = load_plan(path)
    except SafetyError as exc:
        return {
            "path": str(path),
            "exists": True,
            "valid": False,
            "error": str(exc),
        }
    return {
        "path": str(path),
        "exists": True,
        "valid": True,
        "schema": payload["schema"],
        "schema_version": payload["schema_version"],
        "generated_at": payload["generated_at"],
        "actions": len(payload["actions"]),
        "reserve_unresolved": sorted(payload.get("reserve_unresolved", {})),
    }


def collect_status(root: Path, plan_path: Path) -> dict[str, Any]:
    config = load_config(root / "hamsteam.toml")
    storage = discover_storage(config, require_writable=False)
    steam = discover_steam(include_usage=False)
    reserves = capacity_data.current_reserve_status(storage, config)
    targets = {}
    for disk in [storage["nvme"], *storage["sata"]]:
        item = reserves[disk.role]
        base = float(config["balance"]["nvme_minimum_free_fraction" if disk.role == "NVME" else "sata_minimum_free_fraction"])
        base_bytes = int(round(disk.capacity_bytes * base))
        targets[disk.role] = {
            "label": disk.label,
            "mountpoint": disk.mountpoint,
            "library": disk.target_path,
            **item,
            "minimum_free_fraction": base,
            "minimum_free_bytes": base_bytes,
            "held_bytes": max(0, item["floor_bytes"] - base_bytes),     # reserve_gib still held free (after any reserve_workspace shrink)
            "healthy": item["deficit_bytes"] == 0,
        }
    return {
        "schema": "hamsteam.status",
        "schema_version": 1,
        "hamsteam_version": __version__,
        "root": str(root),
        "root_disk": storage["root_disk"],
        "root_disk_forbidden": bool(storage.get("root_disk_forbidden", True)),
        "storage_profile": storage.get("profile", "helix"),
        "targets": targets,
        "steam": {
            "root": steam["root"],
            "libraries": steam["libraries"],
            "installed_count": len(steam["installed"]),
            "active_appids": steam["active_appids"],
        },
        "plan": _saved_plan_status(plan_path),
    }


def _print_status(payload: dict[str, Any]) -> None:
    print(f"hamSteam {payload['hamsteam_version']}")
    print(f"Root: {payload['root']}")
    if payload.get("root_disk_forbidden", True):
        print(f"Forbidden root disk: {payload['root_disk']}")
    else:
        print(f"Root storage: {payload['root_disk']} (allowed by Steam Deck profile)")
    print(
        f"Steam: {payload['steam']['installed_count']} installed; "
        f"{len(payload['steam']['active_appids'])} active"
    )
    print("Reserves:")
    for role, item in payload["targets"].items():
        state = "OK" if item["healthy"] else "PRESSURE"
        line = (f"  {role}: {state}; {item['free_bytes'] / 1024**3:.1f} GiB free, "
                f"{item['floor_bytes'] / 1024**3:.1f} GiB required")
        if "minimum_free_bytes" in item:
            parts = [f"{item['minimum_free_fraction'] * 100:g}% minimum {item['minimum_free_bytes'] / 1024**3:.1f}"]
            if item.get("held_bytes"):
                parts.append(f"reserve_gib hold {item['held_bytes'] / 1024**3:.1f}")
            line += " (" + " + ".join(parts) + ")"
        if not item["healthy"]:
            line += f"; short {item['deficit_bytes'] / 1024**3:.1f} GiB"
        print(line)
    plan = payload["plan"]
    if not plan["exists"]:
        print(f"Plan: none ({plan['path']})")
    elif plan["valid"]:
        unresolved = ", ".join(plan["reserve_unresolved"]) or "none"
        print(
            f"Plan: schema {plan['schema_version']}; {plan['actions']} action(s); "
            f"unresolved reserves: {unresolved}"
        )
    else:
        print(f"Plan: INVALID — {plan['error']}")


def _doctor(root: Path, plan_path: Path) -> tuple[dict[str, Any], int]:
    checks: list[dict[str, str]] = []

    def run(name: str, check: Callable[[], str]) -> Any:
        try:
            detail = check()
        except (OSError, RuntimeError, ValueError) as exc:
            checks.append({"name": name, "state": "FAIL", "detail": str(exc)})
            return None
        checks.append({"name": name, "state": "PASS", "detail": detail})
        return True

    config: dict[str, Any] | None = None
    storage: dict[str, Any] | None = None

    def check_config() -> str:
        nonlocal config
        config = load_config(root / "hamsteam.toml")
        return str(root / "hamsteam.toml")

    def check_storage() -> str:
        nonlocal storage
        assert config is not None
        storage = discover_storage(config, require_writable=False)
        roles = [storage["nvme"].role, *(disk.role for disk in storage["sata"])]
        return ", ".join(roles)

    def check_steam_executable() -> str:
        executable = shutil.which("steam")
        if executable is None:
            raise RuntimeError("steam executable was not found")
        return executable

    run("configuration", check_config)
    if config is not None:
        run("storage topology", check_storage)
    if config is not None and storage is not None:
        run(
            "writable targets",
            lambda: (
                discover_storage(config, require_writable=True)
                and "all target parents writable"
            ),
        )
    run(
        "Steam discovery",
        lambda: f"{len(discover_steam(include_usage=False)['installed'])} installed",
    )
    run("Steam executable", check_steam_executable)

    if plan_path.exists():
        def check_plan() -> str:
            payload = load_plan(plan_path)
            return f"{payload['schema']} v{payload['schema_version']}"

        run(
            "saved plan schema",
            check_plan,
        )
    else:
        checks.append(
            {
                "name": "saved plan schema",
                "state": "SKIP",
                "detail": f"no saved plan at {plan_path}",
            }
        )

    failed = sum(item["state"] == "FAIL" for item in checks)
    payload = {
        "schema": "hamsteam.doctor",
        "schema_version": 1,
        "hamsteam_version": __version__,
        "root": str(root),
        "checks": checks,
        "healthy": failed == 0,
    }
    return payload, 1 if failed else 0


def _print_doctor(payload: dict[str, Any]) -> None:
    print(f"hamSteam {payload['hamsteam_version']} doctor")
    for item in payload["checks"]:
        print(f"{item['state']:4}  {item['name']}: {item['detail']}")
    print("READY" if payload["healthy"] else "NOT READY")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hamsteam",
        description="Capacity-first Steam storage planning and maintenance",
    )
    parser.add_argument("--version", action="version", version=f"hamSteam {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    plan = subcommands.add_parser("plan", help="write a fresh read-only capacity plan")
    plan.add_argument("--root", type=Path)
    plan.add_argument("--move", type=int, metavar="APPID", help="plan an attended owner move of one installed title")
    plan.add_argument("--to", metavar="ROLE", help="destination drive for --move (NVME, SSD_A, ...)")
    plan.add_argument("--acknowledge-dependents", action="store_true",
                      help="with --move: proceed although specialist Hams depend on this title")

    apply = subcommands.add_parser("apply", help="validate and apply an exact saved plan")
    apply.add_argument("--root", type=Path)
    apply.add_argument("--plan", type=Path)
    apply.add_argument("--yes", action="store_true", help="confirm non-interactively")

    status = subcommands.add_parser("status", help="show live storage, Steam and plan state")
    status.add_argument("--root", type=Path)
    status.add_argument("--plan", type=Path)
    status.add_argument("--json", action="store_true")

    doctor = subcommands.add_parser("doctor", help="verify configuration and apply readiness")
    doctor.add_argument("--root", type=Path)
    doctor.add_argument("--plan", type=Path)
    doctor.add_argument("--json", action="store_true")
    return parser


def _legacy(argv: list[str]) -> int | None:
    command = argv[0]
    if command == "service":
        from .service import main as service_main

        return service_main(argv[1:])
    if command == "balance":
        print(
            "warning: 'hamsteam balance' is deprecated; use 'hamsteam plan' "
            "or 'hamsteam apply'",
            file=sys.stderr,
        )
        rest = argv[1:]
        if "--apply" in rest:
            return main(["apply", *(item for item in rest if item != "--apply")])
        return main(["plan", *rest])
    if command in LEGACY_COMMANDS:
        print(
            f"warning: 'hamsteam {command}' is an unadvertised compatibility command",
            file=sys.stderr,
        )
        from .cli import main as legacy_main

        if "--root" not in argv:
            argv = [*argv, "--root", str(resolve_root())]
        return legacy_main(argv)
    return None


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if not args_list:
        args_list = ["plan"]
    elif "--apply" in args_list and args_list[0].startswith("-"):
        args_list = ["apply", *(item for item in args_list if item != "--apply")]
    elif args_list[0].startswith("-") and args_list[0] not in {"-h", "--help", "--version"}:
        args_list = ["plan", *args_list]

    legacy_result = _legacy(args_list)
    if legacy_result is not None:
        return legacy_result

    parser = build_parser()
    args = parser.parse_args(args_list)
    root = resolve_root(args.root)
    plan_path = _plan_path(root, getattr(args, "plan", None))

    try:
        if args.command == "plan":
            if args.move is not None:
                if not args.to:
                    parser.error("--move requires --to")
                from .owner_move import plan_move
                plan_move(root, args.move, args.to, args.acknowledge_dependents)
                return 0
            if args.to or args.acknowledge_dependents:
                parser.error("--to and --acknowledge-dependents require --move")
            capacity_balance(root, apply=False)
            return 0
        if args.command == "apply":
            capacity_balance(root, apply=True, yes=args.yes, plan_path=plan_path)
            return 0
        if args.command == "status":
            payload = collect_status(root, plan_path)
            if args.json:
                print(json.dumps(payload, indent=2, sort_keys=True))
            else:
                _print_status(payload)
            return 0
        payload, exit_code = _doctor(root, plan_path)
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            _print_doctor(payload)
        return exit_code
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    return 2
