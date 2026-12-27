"""Hash the ROM archive, read-only, with a cache keyed on file identity.

N64 dumps exist in three byte orders; decomps expect big-endian (.z64), so N64
images are normalised before hashing. Plain files and single-member zips are
supported; anything else is skipped rather than guessed at.
"""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import subprocess
import time
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

CHUNK = 1 << 20
ROM_SUFFIXES = {".z64", ".v64", ".n64", ".sfc", ".smc", ".gba", ".gb", ".gbc", ".nds",
                ".nes", ".iso", ".bin", ".md", ".gen", ".zip"}
ZIP_MEMBER_SUFFIXES = ROM_SUFFIXES - {".zip"}
# First four bytes of the three N64 byte orders.
N64_Z64 = bytes.fromhex("80371240")
N64_V64 = bytes.fromhex("37804012")
N64_N64 = bytes.fromhex("40123780")


def _swap16(block: bytes) -> bytes:
    out = bytearray(block)
    out[0::2], out[1::2] = block[1::2], block[0::2]
    return bytes(out)


def _swap32(block: bytes) -> bytes:
    out = bytearray(block)
    out[0::4], out[1::4], out[2::4], out[3::4] = block[3::4], block[2::4], block[1::4], block[0::4]
    return bytes(out)


def sha1_stream(stream, on_chunk=None) -> str:
    """SHA-1 of a stream, normalising N64 byte order to big-endian.

    ``on_chunk`` (optional) is called after every chunk read, for progress only.
    """
    head = stream.read(4)
    fix = {N64_V64: _swap16, N64_N64: _swap32}.get(head)
    digest = hashlib.sha1()
    buffer = head
    while True:
        data = stream.read(CHUNK)
        if on_chunk is not None:
            on_chunk()
        buffer += data
        # Swaps work on whole 4-byte groups, so carry any remainder forward.
        keep = len(buffer) % 4 if data else 0
        body, buffer = buffer[: len(buffer) - keep], buffer[len(buffer) - keep :]
        if fix:
            aligned = len(body) - len(body) % 4  # only the final chunk can be ragged
            body = fix(body[:aligned]) + body[aligned:]
        digest.update(body)
        if not data:
            return digest.hexdigest()


def hash_file(path: Path, on_chunk=None) -> str | None:
    """Hash a ROM file or the sole member of a zip; None when unsupported."""
    if path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                members = [
                    m for m in archive.infolist()
                    if not m.is_dir()
                    and PurePosixPath(m.filename).suffix.lower() in ZIP_MEMBER_SUFFIXES
                ]
                if len(members) != 1:
                    return None
                with archive.open(members[0]) as stream:
                    return sha1_stream(stream, on_chunk)
        except ZIP_CONTENT_ERRORS:              # a bad zip is unsupported; an I/O error stays an
                                                # OSError, so the caller records it unreadable and retries
            return None
    with path.open("rb") as stream:
        return sha1_stream(stream, on_chunk)


def scan(roms: Path, cache_path: Path, *, logical_root: Path | None = None) -> dict[str, list[str]]:
    """Return {sha1: [paths]} for the archive, hashing only new or changed files."""
    try:
        cache = json.loads(cache_path.read_text())
    except (OSError, json.JSONDecodeError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    fresh: dict[str, dict] = {}
    for path in sorted(roms.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in ROM_SUFFIXES:
            continue
        stat = path.stat()
        key = str(logical_root / path.relative_to(roms)) if logical_root else str(path)
        entry = cache.get(key)
        if (
            isinstance(entry, dict)
            and type(entry.get("size")) is int
            and type(entry.get("mtime_ns")) is int
            and "sha1" in entry
            and entry["size"] == stat.st_size
            and entry["mtime_ns"] == stat.st_mtime_ns
        ):
            fresh[key] = entry
            continue
        # Unsupported files are cached with a null digest so they are not retried.
        fresh[key] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha1": hash_file(path)}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(fresh, indent=1, sort_keys=True))
    tmp.replace(cache_path)  # publish only a complete cache
    index: dict[str, list[str]] = {}
    for path, entry in fresh.items():
        if entry["sha1"]:
            index.setdefault(entry["sha1"], []).append(path)
    return index


# --- Persistent, budgeted, resumable inventory -------------------------------

HELIX_RESOURCES = "/run/current-system/sw/bin/helix-resources"
SKIP_TOP_NAMES = {"naomi", "atomiswave", "neo-geo"}
CARTRIDGE_EXTS = {".z64", ".v64", ".n64", ".sfc", ".smc", ".nes", ".pce", ".gb", ".gbc",
                  ".gba", ".md", ".gen"}
UNSUPPORTED_EXTS = {".chd", ".rvz", ".wbfs", ".cso", ".gcz", ".7z", ".rar", ".lha", ".pbp",
                    ".nsp", ".xci", ".pkg", ".cdi"}
SKIPPED_EXTS = {".png", ".jpg", ".mp4", ".txt", ".nfo", ".xml", ".dat", ".cfg", ".m3u",
                ".cue", ".srm", ".nvm"}
SAVE_EVERY = 200
PROGRESS_INTERVAL = 2.0  # seconds between progress callbacks
PROGRESS_DIR_WIDTH = 60


def _display_dir(rel: str) -> str:
    """Directory relative to the archive root, truncated (keeping the tail) to ~60 chars."""
    rel = "." if rel in ("", ".") else rel.replace(os.sep, "/")
    if len(rel) <= PROGRESS_DIR_WIDTH:
        return rel
    return "..." + rel[-(PROGRESS_DIR_WIDTH - 3):]
ZIP_CONTENT_ERRORS = (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error,
                      lzma.LZMAError, UnicodeDecodeError)
ZIP_ERRORS = (OSError,) + ZIP_CONTENT_ERRORS


def _skip_top(name: str) -> bool:
    low = name.lower()
    return low.startswith("mame") or low in SKIP_TOP_NAMES


def _zip_has_cartridge(path: str) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return any(PurePosixPath(n).suffix.lower() in CARTRIDGE_EXTS for n in archive.namelist())
    except ZIP_ERRORS:
        return False


def _enumerate(roms: Path, tick=None) -> tuple[list[dict], int, int]:
    """(files to inventory, skipped count, total files seen). Read-only, no symlinks.

    ``tick(directory, seen, skipped)`` (optional) is called per directory, for progress only.
    """
    found: list[dict] = []
    skipped = seen = 0
    for top in sorted(os.scandir(roms), key=lambda e: e.name):
        if _skip_top(top.name) or not top.is_dir(follow_symlinks=False):
            continue
        stack = [top.path]
        while stack:
            current = stack.pop()
            if tick is not None:
                tick(current, seen, skipped)
            try:
                with os.scandir(current) as it:
                    children = sorted(it, key=lambda e: e.name)
            except OSError:
                continue
            for entry in children:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                seen += 1
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in SKIPPED_EXTS:
                    skipped += 1
                    continue
                item = {"path": Path(entry.path), "platform": top.name, "ext": ext.lstrip("."),
                        "rel": Path(entry.path).relative_to(roms).as_posix(),
                        "size": 0, "mtime_ns": 0, "err": None}
                try:
                    info = entry.stat(follow_symlinks=False)
                    item["size"], item["mtime_ns"] = info.st_size, info.st_mtime_ns
                except OSError as exc:
                    item["err"] = type(exc).__name__
                found.append(item)
    cartridge = {f["platform"] for f in found if "." + f["ext"] in CARTRIDGE_EXTS}
    for f in found:
        if f["platform"] not in cartridge and f["ext"] == "zip" and not f["err"] \
                and _zip_has_cartridge(str(f["path"])):
            cartridge.add(f["platform"])
    for f in found:
        f["cartridge"] = f["platform"] in cartridge
    found.sort(key=lambda f: (not f["cartridge"], f["size"], f["rel"]))
    return found, skipped, seen


def _read_json(path: Path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _gaming() -> bool:
    if not os.path.exists(HELIX_RESOURCES):
        return False
    try:
        out = subprocess.run([HELIX_RESOURCES, "status"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "gaming" in out.lower().split()


def load_inventory(path: Path) -> dict:
    data = _read_json(path)
    if isinstance(data, dict) and data.get("schema") == 1 and isinstance(data.get("files"), dict):
        return data
    return {"schema": 1, "files": {}}


def sha1_index(inventory: dict) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for rel, rec in sorted(inventory.get("files", {}).items()):
        if isinstance(rec, dict) and rec.get("status") == "hashed" and rec.get("sha1"):
            index.setdefault(rec["sha1"], []).append(rel)
    return index


def _progress(files: dict, skipped: int, seen: int, bytes_hashed: int,
              deferred: str | None) -> dict:
    platforms: dict[str, dict] = {}
    totals = {"hashed": 0, "unsupported": 0, "unreadable": 0}
    for rec in files.values():
        p = platforms.setdefault(rec["platform"], {"files": 0, "hashed": 0, "unsupported": 0,
                                                   "unreadable": 0, "unsupported_exts": {}})
        p["files"] += 1
        p[rec["status"]] += 1
        totals[rec["status"]] += 1
        if rec["status"] == "unsupported":
            p["unsupported_exts"][rec["ext"]] = p["unsupported_exts"].get(rec["ext"], 0) + 1
    return {"schema": 1, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "complete": deferred is None, "deferred": deferred, "files_seen": seen,
            "hashed": totals["hashed"], "unsupported": totals["unsupported"], "skipped": skipped,
            "unreadable": totals["unreadable"], "bytes_hashed": bytes_hashed,
            "platforms": platforms}


def inventory(roms: Path, state: Path, cache_path: Path, budget_seconds: float = 600, *,
              logical_root: Path | None = None, clock=time.monotonic,
              progress=None) -> dict:
    """Resumable, time-budgeted, read-only inventory of ``roms``; returns progress.

    ``progress`` (default None: silent) is called with a dict (examined, hashed, cached,
    unsupported, skipped, unreadable, directory, elapsed, remaining) at most once per
    PROGRESS_INTERVAL seconds of ``clock``, including mid-file while hashing. It never
    affects what is scanned or recorded, and ``clock`` is only read extra when it is set.
    """
    directory = state / "inventory"
    inv_path, prog_path = directory / "inventory.json", directory / "progress.json"
    previous = load_inventory(inv_path)["files"]
    cache = _read_json(cache_path)
    if not isinstance(cache, dict):
        cache = {}
    counts = {"hashed": 0, "cached": 0, "unsupported": 0, "unreadable": 0}
    live = {"began": None, "started": None, "last": None, "dir": "", "examined": 0,
            "skipped": 0}

    def emit(force: bool = False) -> None:
        now = clock()
        if live["last"] is not None and now - live["last"] < PROGRESS_INTERVAL and not force:
            return
        live["last"] = now
        elapsed = now - live["began"]
        spent = 0.0 if live["started"] is None else now - live["started"]
        progress({"examined": live["examined"], "hashed": counts["hashed"],
                  "cached": counts["cached"], "unsupported": counts["unsupported"],
                  "skipped": live["skipped"], "unreadable": counts["unreadable"],
                  "directory": live["dir"], "elapsed": elapsed,
                  "remaining": max(0.0, budget_seconds - spent)})

    def tick(current: str, seen_now: int, skipped_now: int) -> None:
        live["dir"] = _display_dir(os.path.relpath(current, roms))
        live["examined"], live["skipped"] = seen_now, skipped_now
        emit()

    if progress is not None:
        live["began"] = clock()
        found, skipped, seen = _enumerate(roms, tick)
        live["skipped"], live["examined"] = skipped, skipped
    else:
        found, skipped, seen = _enumerate(roms)
    existing = {f["rel"] for f in found}
    files: dict[str, dict] = {}
    visited: set[str] = set()
    state_box = {"bytes": 0, "deferred": None, "since": 0}
    started = clock()
    live["started"] = started
    hashed_now = 0

    def save(final: bool) -> None:
        done = final and state_box["deferred"] is None
        # Until the walk finishes, keep earlier hashed records not yet revisited.
        merged = {} if done else {
            rel: rec for rel, rec in previous.items()
            if rel in existing and rel not in visited and isinstance(rec, dict)
            and rec.get("status") == "hashed"}
        merged.update(files)
        prog = _progress(merged, skipped, seen, state_box["bytes"],
                         state_box["deferred"] if final else None)
        prog["complete"] = done
        _write_atomic(cache_path, json.dumps(cache, indent=1, sort_keys=True))
        _write_atomic(inv_path, json.dumps({"schema": 1, "files": merged}, indent=1, sort_keys=True))
        _write_atomic(prog_path, json.dumps(prog, indent=1, sort_keys=True))

    for f in found:
        rel = f["rel"]
        rec = {"platform": f["platform"], "size": f["size"], "mtime_ns": f["mtime_ns"],
               "status": None, "sha1": None, "ext": f["ext"]}
        key = str(logical_root / rel) if logical_root else str(f["path"])
        prev = previous.get(rel)
        cached = cache.get(key)
        reused = False
        if progress is not None:
            live["dir"] = _display_dir(os.path.dirname(rel))
        if f["err"]:
            rec.update(status="unreadable", error=f["err"])
        elif "." + f["ext"] in UNSUPPORTED_EXTS:
            rec["status"] = "unsupported"
        elif (isinstance(prev, dict) and prev.get("status") == "hashed" and prev.get("sha1")
              and prev.get("size") == f["size"] and prev.get("mtime_ns") == f["mtime_ns"]):
            rec.update(status="hashed", sha1=prev["sha1"])
            reused = True
        elif (isinstance(cached, dict) and "sha1" in cached and cached.get("size") == f["size"]
              and cached.get("mtime_ns") == f["mtime_ns"]
              and (cached["sha1"] is None or isinstance(cached["sha1"], str))):
            if cached["sha1"]:
                rec.update(status="hashed", sha1=cached["sha1"])
                reused = True
            else:
                rec["status"] = "unsupported"
        else:
            if _gaming():
                state_box["deferred"] = "gaming"
                break
            if hashed_now > 0 and clock() - started >= budget_seconds:
                state_box["deferred"] = "budget"
                break
            try:
                if progress is None:
                    digest = hash_file(f["path"])
                else:
                    digest = hash_file(f["path"], emit)
            except OSError as exc:
                rec.update(status="unreadable", error=type(exc).__name__)
            else:
                hashed_now += 1
                state_box["bytes"] += f["size"]
                cache[key] = {"size": f["size"], "mtime_ns": f["mtime_ns"], "sha1": digest}
                rec.update(status="hashed" if digest else "unsupported", sha1=digest)
        files[rel] = rec
        visited.add(rel)
        if progress is not None:
            counts["cached" if reused else rec["status"]] += 1
            live["examined"] += 1
            emit()
        state_box["since"] += 1
        if state_box["since"] >= SAVE_EVERY:
            state_box["since"] = 0
            save(False)
    save(True)
    return json.loads(prog_path.read_text())
