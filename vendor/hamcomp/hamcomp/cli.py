"""hamcomp command line. Read-only commands never change anything."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from . import asset_roots, candidates, manifest, match, romscan
from .sources import github
from .paths import Paths, default_paths, ROM_MOUNT, DISCOVERY_MOUNT
from .storage import checked_state, storage_check, StorageError


def cmd_discover(paths: Paths, _args) -> int:
    for label, path in (("roms", paths.roms), ("state", paths.state), ("workspace", paths.workspace), ("manifests", paths.manifests)):
        print(f"{label:10} {path}  {'ok' if path.exists() else 'MISSING'}")
    return 0


def cmd_storage_check(paths: Paths, _args) -> int:
    info = storage_check(paths)
    print("PASS: mounted NAS directories and fixed-size workspace image (kernel-enforced ceiling)")
    for key, value in info.items():
        print(f"{key}: {value}")
    print("UNQUALIFIED: SMB writes, publication and recovery on the real host")
    return 0


def cmd_check(paths: Paths, _args) -> int:
    manifests, errors = manifest.load_dir(paths.manifests)
    print(f"{len(manifests)} valid manifest(s)")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


def _index(paths: Paths) -> dict[str, list[str]] | None:
    if not paths.roms.is_dir():
        print(f"error: ROM directory {paths.roms} is unavailable; nothing changed", file=sys.stderr)
        return None
    return romscan.scan(paths.roms, paths.hash_cache,
                        logical_root=ROM_MOUNT if paths.production else None)


def cmd_status(paths: Paths, _args) -> int:
    manifests, errors = manifest.load_dir(paths.manifests)
    index = _index(paths)
    if index is None:
        return 2
    for m in sorted(manifests, key=lambda m: m.id):
        status = match.evaluate(m, index, paths.roms)
        print(f"{'ready' if status.ready else 'needs-rom':10} {m.id:24} {m.platform}")
        for line in status.missing:
            print(f"           needs {line}")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


def _print_progress(info: dict) -> None:
    """One progress line on stderr (never stdout, so --json stays clean)."""
    print(f"inventory: {info['examined']} examined "
          f"({info['hashed']} hashed, {info['cached']} cached, {info['unsupported']} "
          f"unsupported, {info['skipped']} skipped, {info['unreadable']} unreadable) "
          f"in {info['directory']} | elapsed {info['elapsed']:.0f}s, "
          f"budget left {info['remaining']:.0f}s", file=sys.stderr, flush=True)


def cmd_inventory(paths: Paths, args) -> int:
    if not paths.roms.is_dir():
        print(f"error: ROM directory {paths.roms} is unavailable; nothing changed", file=sys.stderr)
        return 2
    show = not getattr(args, "quiet", False) and (
        getattr(args, "progress", False) or sys.stderr.isatty())
    progress = romscan.inventory(paths.roms, paths.state, paths.hash_cache,
                                 max(0.0, args.budget_seconds),
                                 logical_root=ROM_MOUNT if paths.production else None,
                                 progress=_print_progress if show else None)
    if args.json:
        print(json.dumps(progress, indent=1, sort_keys=True))
    else:
        state = "complete" if progress["complete"] else f"deferred ({progress['deferred']})"
        print(f"inventory {state}: {progress['hashed']} hashed, {progress['unsupported']} "
              f"unsupported, {progress['skipped']} skipped, {progress['unreadable']} unreadable")
    return 0


def cmd_candidates(paths: Paths, args) -> int:
    queue = paths.candidates
    if args.action == "add":
        added = candidates.add(queue, args.repo, args.source, args.url or "", args.note or "")
        print("added" if added else "already known; sighting recorded")
    elif args.action in ("approve", "reject"):
        candidates.decide(queue, args.repo, "approved" if args.action == "approve" else "rejected")
        print(f"{args.repo}: {args.action}d")
    else:
        for c in candidates.listing(queue, args.state):
            print(f"{c['state']:9} {c['repo']}  ({len(c['sightings'])} sighting(s))")
    return 0


def cmd_crawl(paths: Paths, args) -> int:
    try:
        if args.source == "github":
            topics = args.topic or github.DEFAULT_TOPICS
            results = [f for topic in topics for f in github.search_topic(topic, pages=args.pages)]
        else:
            results = [f for name in args.list for f in github.list_repo(name)]
    except github.DiscoveryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    known = {c["repo"].lower() for c in candidates.listing(paths.candidates)}
    fresh = {f.repo.lower() for f in results} - known
    print(f"{len(results)} hit(s), {len(fresh)} new")
    for f in results:
        if args.dry_run:
            print(f"{'new' if f.repo.lower() in fresh else 'known':6} {f.repo}  {f.note}")
        else:
            candidates.add(paths.candidates, f.repo, f.source, f.url, f.note)
    return 0


def cmd_build(paths: Paths, args) -> int:
    """Supervised sm64ex build attempt. Explicit inputs; nothing is fetched."""
    import json, shutil
    from . import pipeline
    from .recipes import SM64EX
    if args.recipe != "sm64ex":
        print("error: unknown recipe", file=sys.stderr)
        return 2
    if args.rom is None:
        print("needs Super Mario 64 (US, sha1 9bef1128717f958171a4afac3ed78ee2bb4e86ce); nothing built")
        return 1
    bwrap, python = shutil.which("bwrap"), shutil.which("python3")
    if not bwrap or not python:
        print("error: bubblewrap and python3 are required", file=sys.stderr)
        return 2
    mount = "SKIPPED"
    if paths.production:
        # Unattended-grade admission: the scratch must live inside the verified
        # fixed-size workspace, whose ceiling the kernel enforces.
        workspace = paths.workspace
        if args.scratch.resolve().parent != workspace:
            print(f"error: scratch must be a direct child of {workspace}", file=sys.stderr)
            return 2
        storage_check(paths)
        mount = "PASS"
    from . import worklock
    # The workspace work lock: compile-pending's start-of-run sweep must never
    # remove this build's scratch.
    with worklock.held(paths.workspace if paths.production else args.scratch.resolve().parent) as held:
        if held is False:
            print("error: a compile-pending run is building; try again when it has finished",
                  file=sys.stderr)
            return 1
        env = pipeline.toolchain_env(args.nix_file)
        build = pipeline.build(SM64EX, source=args.source, rom=args.rom, scratch=args.scratch,
                               env=env, bwrap=bwrap, python=os.path.realpath(python),
                               mount_preflight=mount)
    print(json.dumps(build.record, indent=1, sort_keys=True))
    return 0 if build.record["checks"]["build"] == "PASS" else 1


def cmd_game(paths: Paths, args) -> int:
    from . import game, metrics
    actor = "claude" if os.environ.get("CLAUDECODE") else "owner"   # who typed the command (metrics only, never a gate)
    if not game.known_game(paths, args.game):
        print("error: unknown game", file=sys.stderr)
        return 1
    try:
        if args.command == "install":
            import json
            from . import worklock
            # The same lock as compile-pending: its start-of-run sweep must never
            # remove a concurrent attended install's scratch or stage.
            with worklock.held(paths.workspace) as held:
                if held is False:
                    print("error: a compile-pending run is building; try again when it has "
                          "finished (or stop it: systemctl stop hamcomp-compile)", file=sys.stderr)
                    return 1
                print(json.dumps(game.install(paths, args.game, rom=args.rom), indent=1, sort_keys=True))
                metrics.record(paths.state, args.game, "install-staged", actor, terminal=True)
        elif args.command == "play":
            if not args.dry_run:
                metrics.record(paths.state, args.game, "launch", actor, terminal=sys.stdin.isatty())
            game.play(paths, args.game, dry_run=args.dry_run, profile=getattr(args, "profile", None))
        elif args.command == "accept":
            import json
            print(json.dumps(game.accept(paths, args.game, approver=args.approver), indent=1))
            metrics.record(paths.state, args.game, "accepted", "owner", terminal=sys.stdin.isatty())
    except game.GameError as exc:
        if args.command == "install":
            metrics.record(paths.state, args.game, "build-failed", actor, terminal=True, note=str(exc))
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


MAX_STORE = 8 * 1024 * 1024
FUNNEL_KEYS = ("discovered", "screened", "researched", "qualified", "playable")


def _read_store(path: Path, label: str, reasons: dict, key: str):
    """Entries of a JSON object store, or None (reason recorded). Never writes."""
    try:
        if path.stat().st_size > MAX_STORE:
            raise ValueError("too large")
        data = json.loads(path.read_text())
        if label == "catalogue":
            data = data["candidates"]
        if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
            raise ValueError("unexpected shape")
        return data
    except FileNotFoundError:
        reasons[key] = f"the {label} store {path} does not exist"
    except (OSError, ValueError, KeyError, TypeError):
        reasons[key] = f"the {label} store {path} is unreadable or corrupt"
    return None


def _playable_count(paths: Paths, reasons: dict):
    """Manifests whose ROM requirements are all present. Hashes in memory only."""
    try:
        if not paths.manifests.is_dir():
            reasons["playable"] = f"manifest directory {paths.manifests} is unavailable"
            return None
        if not paths.roms.is_dir():
            reasons["playable"] = f"ROM directory {paths.roms} is unavailable"
            return None
        manifests, _errors = manifest.load_dir(paths.manifests)
        try:
            cache = json.loads(paths.hash_cache.read_text())
            if not isinstance(cache, dict):
                cache = {}
        except (OSError, ValueError):
            cache = {}
        logical = ROM_MOUNT if paths.production else None
        index: dict[str, list[str]] = {}
        for collection, found in asset_roots.walk(paths.roms):
            path = Path(found.path)
            if not asset_roots.scannable(collection, path, romscan.ROM_SUFFIXES):
                continue
            info = path.stat()
            entry = cache.get(str(logical / path.relative_to(paths.roms)) if logical else str(path))
            if (isinstance(entry, dict) and entry.get("size") == info.st_size
                    and entry.get("mtime_ns") == info.st_mtime_ns):
                digest = entry.get("sha1")
            else:
                digest = romscan.hash_file(path)
            if isinstance(digest, str):
                index.setdefault(digest, []).append(str(path))
        return sum(1 for m in manifests if match.evaluate(m, index, paths.roms).ready)
    except (OSError, ValueError):
        reasons["playable"] = "the manifests or ROM archive could not be read"
        return None


def funnel(paths: Paths) -> tuple[dict, dict]:
    """(counts, reasons) for the discovery-to-play funnel. Read-only."""
    reasons: dict[str, str] = {}
    override = os.environ.get("HAMCOMP_DISCOVERY")
    directory = Path(override) if override else (DISCOVERY_MOUNT if paths.production else paths.state)
    seen = _read_store(directory / "catalogue.json", "catalogue", reasons, "catalogue")
    queue = _read_store(paths.candidates, "candidate queue", reasons, "queue")
    counts: dict[str, int | None] = {k: None for k in FUNNEL_KEYS}
    if seen is not None:
        counts["screened"] = sum(1 for v in seen.values() if isinstance(v.get("provenance"), dict))
        counts["researched"] = sum(1 for v in seen.values() if isinstance(v.get("research"), dict))
    if seen is not None or queue is not None:
        keys = {str(k).lower() for s in (seen, queue) if s is not None for k in s}
        counts["discovered"] = len(keys)
    if queue is not None:
        counts["qualified"] = sum(1 for v in queue.values() if v.get("state") == "approved")
    counts["playable"] = _playable_count(paths, reasons)
    why = {}
    if seen is None:
        for key in ("screened", "researched"):
            why[key] = reasons["catalogue"]
    if counts["discovered"] is None:
        why["discovered"] = f"{reasons['catalogue']}; {reasons['queue']}"
    if queue is None:
        why["qualified"] = reasons["queue"]
    if "playable" in reasons:
        why["playable"] = reasons["playable"]
    return counts, why


def cmd_progress(paths: Paths, args) -> int:
    counts, why = funnel(paths)
    if args.json:
        print(json.dumps(counts, sort_keys=True))
        for key, reason in why.items():
            print(f"{key}: unknown, {reason}", file=sys.stderr)
        return 0
    for key in FUNNEL_KEYS:
        print(f"{key:11} {counts[key] if counts[key] is not None else 'unknown'}")
        if key in why:
            print(f"            unknown because {why[key]}")
    return 0


def cmd_metrics(paths: Paths, args) -> int:
    import json
    from . import metrics
    rep = metrics.report(metrics.load(paths.state))
    if args.json:
        print(json.dumps(rep, indent=1, sort_keys=True))
        return 0
    if not rep:
        print("no preparation events recorded yet")
    for game, m in sorted(rep.items()):
        mins = "unknown" if m["minutes_to_first_launch"] is None else f"{m['minutes_to_first_launch']} min"
        print(f"{game:24} first launch {mins}; owner commands {m['owner_terminal_commands']}; approvals {m['owner_approvals']}; "
              f"interventions {m['interventions']}; unattended {m['unattended_successes']}; failures {m['failures']} "
              f"(recovered {m['failures_recovered']}); accepted {'yes' if m['accepted'] else 'no'}")
    return 0


def cmd_production(paths: Paths, args) -> int:
    """Per-title production snapshot; writes only state/production/status.json with --write."""
    from . import game
    with checked_state(paths) as checked:        # same NAS identity checks as the other state commands
        workspace_ok = True
        if paths.production:
            try:
                storage_check(paths)
            except (StorageError, OSError):
                workspace_ok = False             # workspace facts become null, never guessed
        snapshot = game.production_snapshot(checked, workspace_ok=workspace_ok)
        text = json.dumps(snapshot, sort_keys=True, indent=1) + "\n"
        if args.write:
            game.write_production_status(checked, text)
    if args.json:
        sys.stdout.write(text)
    elif args.write:
        print("wrote production/status.json")
    else:
        for gid, g in snapshot["games"].items():
            print(f"{gid:24} {g['stage']:9} {g['blocker'] or ''}")
    return 0


def cmd_compile_pending(paths: Paths, args) -> int:
    """Unattended build, verify, stage and smoke of pending definitions; never publishes."""
    from . import compile_pending as compile_mod
    if args.max_games < 1 or args.max_seconds <= 0:
        print("error: --max-games and --max-seconds must be positive", file=sys.stderr)
        return 2
    return compile_mod.run(paths, max_games=args.max_games, max_seconds=args.max_seconds,
                           dry_run=args.dry_run)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hamcomp", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    progress = sub.add_parser("progress", help="read-only discovered-to-playable funnel counts")
    progress.add_argument("--json", action="store_true", help="print one JSON object")
    production = sub.add_parser("production", help="per-title production status snapshot")
    production.add_argument("--json", action="store_true", help="print the snapshot as JSON")
    production.add_argument("--write", action="store_true",
                            help="atomically write state/production/status.json (the only write)")
    met = sub.add_parser("metrics", help="preparation friction per game: time to first launch, owner commands, approvals")
    met.add_argument("--json", action="store_true")
    sub.add_parser("discover", help="show configured paths")
    sub.add_parser("check", help="validate manifests")
    sub.add_parser("storage-check", help="inspect storage identities and headroom without writes")
    sub.add_parser("status", help="match manifests against the ROM archive")
    inv = sub.add_parser("inventory", help="resumable, time-budgeted inventory of the ROM archive")
    inv.add_argument("--budget-seconds", type=float, default=600)
    inv.add_argument("--json", action="store_true", help="print progress.json")
    inv.add_argument("--progress", action="store_true",
                     help="print progress to stderr even when it is not a TTY")
    inv.add_argument("--quiet", action="store_true", help="never print progress")
    cand = sub.add_parser("candidates", help="manage the discovery queue")
    cand.add_argument("action", choices=["list", "add", "approve", "reject"])
    cand.add_argument("repo", nargs="?")
    cand.add_argument("--source", default="manual")
    cand.add_argument("--url")
    cand.add_argument("--note")
    cand.add_argument("--state", choices=candidates.STATES)
    build = sub.add_parser("build", help="supervised build attempt in a fresh scratch directory")
    build.add_argument("recipe", choices=["sm64ex"])
    build.add_argument("--source", type=Path, required=True, help="pinned public source tree (e.g. nix-build recipes/sm64ex.nix -A source)")
    build.add_argument("--nix-file", type=Path, default=Path("recipes/sm64ex.nix"))
    build.add_argument("--scratch", type=Path, required=True, help="fresh empty directory")
    build.add_argument("--rom", type=Path, help="your verified ROM; never fetched")
    for name, help_text in (("install", "build, independently verify, stage and smoke-test a game"),
                            ("play", "launch the installed game (saves on the NAS)"),
                            ("accept", "after you have played: attest and publish to the NAS library")):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("game", help="sm64ex, or an id with manifests/ID.toml and recipes/ID.nix")
        if name == "install":
            sp.add_argument("--rom", type=Path, help="override the ROM found in the archive")
        if name == "play":
            sp.add_argument("--dry-run", action="store_true", help="verify and print the command only")
            sp.add_argument("--profile", help="a named runtime profile the manifest declares (default: its default profile)")
        if name == "accept":
            sp.add_argument("--approver", required=True, help="your name; recorded in the evidence")
    pending = sub.add_parser("compile-pending",
                             help="unattended: build, verify, stage and smoke definitions not yet "
                                  "built, while the gaming arbiter is idle; never publishes")
    pending.add_argument("--max-games", type=int, default=1, help="games attempted per run (default 1)")
    pending.add_argument("--max-seconds", type=float, default=3 * 3600,
                         help="wall-clock budget for the run (default 3 h)")
    pending.add_argument("--dry-run", action="store_true",
                         help="show what is pending and why others are skipped; change nothing")
    crawl = sub.add_parser("crawl", help="propose candidates from a discovery source")
    crawl.add_argument("source", choices=["github", "list"])
    crawl.add_argument("--topic", action="append", help="GitHub topic (repeatable)")
    crawl.add_argument("--list", action="append", default=[], metavar="OWNER/REPO",
                       help="curated list repository whose README links to projects")
    crawl.add_argument("--pages", type=int, default=2)
    crawl.add_argument("--dry-run", action="store_true", help="show what would be queued; change nothing")
    return parser


def main(argv: list[str] | None = None, paths: Paths | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = paths or default_paths()
    if args.command == "candidates" and args.action != "list" and not args.repo:
        print("error: this action needs a repo (owner/name)", file=sys.stderr)
        return 2
    if args.command == "crawl" and args.source == "list" and not args.list:
        print("error: 'crawl list' needs --list OWNER/REPO", file=sys.stderr)
        return 2
    try:
        handler = {"discover": cmd_discover, "check": cmd_check, "status": cmd_status,
                   "candidates": cmd_candidates, "crawl": cmd_crawl,
                   "storage-check": cmd_storage_check, "build": cmd_build,
                   "install": cmd_game, "play": cmd_game, "accept": cmd_game,
                   "progress": cmd_progress, "production": cmd_production, "metrics": cmd_metrics, "inventory": cmd_inventory,
                   "compile-pending": cmd_compile_pending}[args.command]
        if args.command in {"status", "candidates", "crawl", "inventory"}:
            with checked_state(paths, roms=args.command in {"status", "inventory"}) as checked:
                return handler(checked, args)
        return handler(paths, args)
    except (candidates.CandidateError, StorageError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
