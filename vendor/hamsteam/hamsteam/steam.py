from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

UPDATE_REQUIRED = 0x2
ACTIVE_STATE_MASK = (0x40 | 0x100 | 0x400 | 0x800 | 0x10000 | 0x20000 |
                     0x40000 | 0x80000 | 0x100000 | 0x200000 | 0x400000)


def parse_flat_vdf(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(errors="replace").splitlines():
        match = re.match(r'\s*"([^"]+)"\s+"([^"]*)"', line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def parse_playtime(path: Path) -> dict[int, dict]:
    records = {}
    appid = None; last_played = 0
    for line in path.read_text(errors="replace").splitlines():
        key = re.match(r'^\s*"(\d+)"\s*$', line)
        if key:
            appid = int(key.group(1)); last_played = 0
        last = re.search(r'"LastPlayed"\s+"(\d+)"', line)
        if last:
            last_played = int(last.group(1))
        play = re.search(r'"Playtime"\s+"(\d+)"', line)
        if play and appid is not None:
            records[appid] = {"minutes": int(play.group(1)), "last_played": last_played}
    return records


def _has_entries(path: Path) -> bool:
    try:
        with os.scandir(path) as entries:
            return next(entries, None) is not None
    except OSError:               # includes a stray file named like an AppID: stay conservative
        return True


def discover(home: Path | None = None, include_usage: bool = True) -> dict:
    """Discover Steam state without waking the client.

    `include_usage=False` skips recursive `du` over compatdata/shader/workshop trees and is
    intended for the periodic service probe. Normal interactive planning keeps the richer
    ancillary-byte accounting.
    """
    home = home or Path.home()
    candidates = [home/".local/share/Steam", home/".steam/steam",
                  home/".var/app/com.valvesoftware.Steam/data/Steam"]
    steam_root = next((p.resolve() for p in candidates if p.exists()), None)
    if not steam_root:
        raise RuntimeError("Steam installation was not found")
    library_vdf = steam_root/"steamapps/libraryfolders.vdf"
    paths = [steam_root]
    if library_vdf.exists():
        for value in re.findall(r'"path"\s+"([^"]+)"', library_vdf.read_text(errors="replace")):
            p = Path(value.replace("\\\\", "\\"))
            if p not in paths: paths.append(p)
    userdata = []
    for config in (steam_root/"userdata").glob("*/config/localconfig.vdf"):
        account_id = config.parents[1].name
        userdata.append({"account_id": account_id, "path": str(config), "apps": parse_playtime(config)})
    installed = {}; active_appids=set(); library_usage={}; work_dirs=[]
    for library in paths:
        for manifest in (library/"steamapps").glob("appmanifest_*.acf"):
            data = parse_flat_vdf(manifest)
            if not data.get("appid"): continue
            appid = int(data["appid"])
            state=int(data.get("StateFlags", "0") or 0)
            installed[appid] = {
                "name": data.get("name", ""), "size_bytes": int(data.get("SizeOnDisk", 0)),
                "library": str(library), "manifest": str(manifest),
                "install_dir": str(library/"steamapps/common"/data.get("installdir", "")), "state_flags": state,
            }
            if state & ACTIVE_STATE_MASK: active_appids.add(appid)
        for work in (library/"steamapps/downloading", library/"steamapps/temp"):
            if work.exists():
                work_dirs.extend((int(path.name), path) for path in work.iterdir() if path.name.isdigit())
        categories={}
        if include_usage:
            category_paths=[library/"steamapps"/name for name in
                            ("compatdata","shadercache","workshop","downloading","temp")]
            existing=[path for path in category_paths if path.exists()]
            if existing:
                try:
                    output=subprocess.run(["du","-sb","--",*[str(path) for path in existing]],check=True,
                                          text=True,capture_output=True).stdout
                    for line in output.splitlines():
                        size,path=line.split("\t",1); categories[Path(path).name]=int(size)
                except (OSError,subprocess.SubprocessError,ValueError):
                    categories={}
        library_usage[str(library)]=categories
    # Steam leaves an EMPTY downloading/temp folder behind after an update completes. Counting it as active made the
    # quiet service defer forever, silently. A work folder marks a title active when it holds anything, when the title
    # has no manifest yet (a fresh install) or when an update is required; the manifest's active bits count as before.
    for appid, path in work_dirs:
        # UpdateRequired (0x2) with a work folder means an update is queued or about to start: stay conservative.
        if appid not in installed or _has_entries(path) or installed[appid]["state_flags"] & UPDATE_REQUIRED:
            active_appids.add(appid)
    return {"root": str(steam_root), "libraries": [str(p) for p in paths],
            "library_indices": {str(path): index for index,path in enumerate(paths)},
            "library_usage":library_usage,"accounts": userdata, "installed": installed,
            "active_appids": sorted(active_appids)}
