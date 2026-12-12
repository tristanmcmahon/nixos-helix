"""hamcomp command line. Read-only commands never change anything."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from . import candidates, manifest, match, romscan
from .sources import github
from .paths import Paths, default_paths, ROM_MOUNT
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
        status = match.evaluate(m, index)
        print(f"{'ready' if status.ready else 'needs-rom':10} {m.id:24} {m.platform}")
        for line in status.missing:
            print(f"           needs {line}")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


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
    env = pipeline.toolchain_env(args.nix_file)
    build = pipeline.build(SM64EX, source=args.source, rom=args.rom, scratch=args.scratch,
                           env=env, bwrap=bwrap, python=os.path.realpath(python),
                           mount_preflight=mount)
    print(json.dumps(build.record, indent=1, sort_keys=True))
    return 0 if build.record["checks"]["build"] == "PASS" else 1


def cmd_game(paths: Paths, args) -> int:
    from . import game
    try:
        if args.command == "install":
            import json
            print(json.dumps(game.install(paths, args.game, rom=args.rom), indent=1, sort_keys=True))
        elif args.command == "play":
            game.play(paths, args.game, dry_run=args.dry_run)
        elif args.command == "accept":
            import json
            print(json.dumps(game.accept(paths, args.game, approver=args.approver), indent=1))
    except game.GameError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hamcomp", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("discover", help="show configured paths")
    sub.add_parser("check", help="validate manifests")
    sub.add_parser("storage-check", help="inspect storage identities and headroom without writes")
    sub.add_parser("status", help="match manifests against the ROM archive")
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
        sp.add_argument("game", choices=["sm64ex"])
        if name == "install":
            sp.add_argument("--rom", type=Path, help="override the ROM found in the archive")
        if name == "play":
            sp.add_argument("--dry-run", action="store_true", help="verify and print the command only")
        if name == "accept":
            sp.add_argument("--approver", required=True, help="your name; recorded in the evidence")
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
                   "install": cmd_game, "play": cmd_game, "accept": cmd_game}[args.command]
        if args.command in {"status", "candidates", "crawl"}:
            with checked_state(paths, roms=args.command == "status") as checked:
                return handler(checked, args)
        return handler(paths, args)
    except (candidates.CandidateError, StorageError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
