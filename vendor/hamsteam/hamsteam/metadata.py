from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request
from pathlib import Path


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load_cache(cache_dir: Path, legacy_dir: Path | None = None) -> dict[int, dict]:
    records = {}
    cache_dir.mkdir(parents=True, exist_ok=True)
    for path in cache_dir.glob("*.json"):
        try:
            item = json.loads(path.read_text())
            records[int(item["appid"])] = item
        except (ValueError, KeyError, json.JSONDecodeError):
            continue
    if legacy_dir and legacy_dir.exists():
        for path in legacy_dir.glob("*.json"):
            try:
                raw = json.loads(path.read_text()); appid = int(next(iter(raw)))
                if appid in records: continue
                response = raw[str(appid)]
                records[appid] = {
                    "appid": appid, "retrieved_at": dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(),
                    "source": "Steam Store appdetails", "success": bool(response.get("success")),
                    "http_status": 200, "data": response.get("data") or {}, "legacy_import": True,
                }
            except (ValueError, KeyError, json.JSONDecodeError):
                continue
    return records


def stale(record: dict | None, max_age_days: int) -> bool:
    if not record: return True
    try: stamp = dt.datetime.fromisoformat(record["retrieved_at"])
    except (KeyError, ValueError): return True
    return dt.datetime.now(dt.timezone.utc) - stamp > dt.timedelta(days=max_age_days)


def _fetch_deck_compatibility(appid: int) -> dict:
    """Fetch Valve's published Steam Deck compatibility result for one AppID."""
    url = (
        "https://store.steampowered.com/saleaction/"
        f"ajaxgetdeckappcompatibilityreport?nAppID={appid}&l=english"
    )
    request = urllib.request.Request(
        url, headers={"User-Agent": "hamSteam Steam Deck planner"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.load(response)
        results = payload.get("results") or {}
        return {
            "retrieved_at": _now(),
            "source": "Steam Deck compatibility report",
            "success": bool(payload.get("success")) and bool(results),
            "resolved_category": int(results.get("resolved_category") or 0),
            "resolved_items": list(results.get("resolved_items") or []),
        }
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as error:
        return {
            "retrieved_at": _now(),
            "source": "Steam Deck compatibility report",
            "success": False,
            "resolved_category": 0,
            "resolved_items": [],
            "error": str(error),
        }


def fetch(appids: list[int], cache_dir: Path, existing: dict[int, dict], max_age_days: int,
          delay_seconds: float, include_deck: bool = False) -> dict[int, dict]:
    cache_dir.mkdir(parents=True, exist_ok=True)

    def needs_fetch(appid: int) -> bool:
        current = existing.get(appid)
        return stale(current, max_age_days) or (include_deck and not (current or {}).get("deck"))

    pending = [appid for appid in appids if needs_fetch(appid)]
    total = len(pending)
    for index, appid in enumerate(pending, 1):
        suffix = " + Deck compatibility" if include_deck else ""
        print(f"[{index}/{total}] Fetching Steam Store metadata for AppID {appid}{suffix}...", flush=True)
        url = f"https://store.steampowered.com/api/appdetails?appids={appid}&cc=nz&l=en"
        status = None
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                status = response.status; raw = json.load(response)[str(appid)]
            item = {"appid": appid, "retrieved_at": _now(), "source": "Steam Store appdetails",
                    "success": bool(raw.get("success")), "http_status": status, "data": raw.get("data") or {}}
            if include_deck:
                item["deck"] = _fetch_deck_compatibility(appid)
            # Only replace valid cached metadata with an API-level success.
            if item["success"] or appid not in existing:
                existing[appid] = item
                (cache_dir/f"{appid}.json").write_text(json.dumps(item, indent=2, sort_keys=True))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            if appid not in existing:
                item = {"appid": appid, "retrieved_at": _now(), "source": "Steam Store appdetails",
                        "success": False, "http_status": getattr(error, "code", status), "error": str(error), "data": {}}
                existing[appid] = item
                (cache_dir/f"{appid}.json").write_text(json.dumps(item, indent=2, sort_keys=True))
            if getattr(error, "code", None) == 429:
                break
        time.sleep(delay_seconds)
    return existing
