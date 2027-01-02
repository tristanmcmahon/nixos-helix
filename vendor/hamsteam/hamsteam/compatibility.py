from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path


TIER_SCORES = {
    "BORKED": 0.0,
    "UNPLAYABLE": 0.0,
    "BRONZE": 40.0,
    "UNKNOWN": 50.0,
    "UNCERTAIN": 50.0,
    "SILVER": 65.0,
    "PLAYABLE": 75.0,
    "GOLD": 85.0,
    "WORKS": 90.0,
    "PLATINUM": 100.0,
    "NATIVE": 100.0,
}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load_cache(cache_dir: Path) -> dict[int, dict]:
    records: dict[int, dict] = {}
    cache_dir.mkdir(parents=True, exist_ok=True)
    for path in cache_dir.glob("*.json"):
        try:
            item = json.loads(path.read_text())
            records[int(item["appid"])] = item
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue
    return records


def stale(record: dict | None, max_age_days: int) -> bool:
    if not record:
        return True
    try:
        stamp = dt.datetime.fromisoformat(record["retrieved_at"])
    except (KeyError, ValueError):
        return True
    return dt.datetime.now(dt.timezone.utc) - stamp > dt.timedelta(days=max_age_days)


def fetch(appids: list[int], cache_dir: Path, existing: dict[int, dict],
          max_age_days: int, delay_seconds: float,
          progress: Callable[[int, int, int, str], None] | None=None) -> dict[int, dict]:
    """Refresh explicit ProtonDB summaries without making normal planning networked."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    total = len(appids)
    for index, appid in enumerate(appids, 1):
        if not stale(existing.get(appid), max_age_days):
            if progress:
                progress(index, total, appid, "cached")
            continue
        url = f"https://www.protondb.com/api/v1/reports/summaries/{appid}.json"
        request = urllib.request.Request(
            url, headers={"User-Agent": "hamSteam Linux compatibility planner"}
        )
        status = None
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                status = response.status
                summary = json.load(response)
            item = {
                "appid": appid,
                "retrieved_at": _now(),
                "source": "ProtonDB summary",
                "source_url": f"https://www.protondb.com/app/{appid}",
                "success": True,
                "http_status": status,
                "summary": summary,
            }
            existing[appid] = item
            (cache_dir / f"{appid}.json").write_text(
                json.dumps(item, indent=2, sort_keys=True) + "\n"
            )
            if progress:
                progress(index, total, appid, str(summary.get("tier") or "fetched"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            # Keep a valid older result. A transient refresh failure is not evidence
            # that a game stopped working.
            if appid not in existing:
                item = {
                    "appid": appid,
                    "retrieved_at": _now(),
                    "source": "ProtonDB summary",
                    "source_url": f"https://www.protondb.com/app/{appid}",
                    "success": False,
                    "http_status": getattr(error, "code", status),
                    "error": str(error),
                    "summary": {},
                }
                existing[appid] = item
                (cache_dir / f"{appid}.json").write_text(
                    json.dumps(item, indent=2, sort_keys=True) + "\n"
                )
            if getattr(error, "code", None) == 429:
                if progress:
                    progress(index, total, appid, "rate limited")
                break
            if progress:
                progress(index, total, appid, "unavailable")
        time.sleep(delay_seconds)
    return existing


def _confidence(value: str, total: int) -> str:
    mapped = {
        "STRONG": "HIGH",
        "MODERATE": "MEDIUM",
        "LOW": "LOW",
        "WEAK": "LOW",
    }.get(value.upper(), "LOW")
    return "LOW" if total < 3 else mapped


def evaluate(data: dict, override: dict, record: dict | None) -> dict:
    """Return a conservative 0-100 Linux likelihood score and its provenance.

    Fifty is deliberately neutral. Windows-only Steam metadata says that Proton is
    required, not that Proton will fail, so missing evidence never becomes a penalty.
    """
    explicit = str(override.get("linux_compatibility", "")).strip().upper()
    if explicit:
        tier = explicit if explicit in TIER_SCORES else "UNCERTAIN"
        confidence = "LOW" if tier in {"UNKNOWN", "UNCERTAIN"} else str(
            override.get("linux_compatibility_confidence", "HIGH")
        ).upper()
        reason = (
            override.get("linux_compatibility_reason")
            or override.get("reason")
            or f"Explicit {explicit} compatibility override."
        )
        return {
            "linux_compatibility_score": TIER_SCORES[tier],
            "linux_compatibility_tier": tier,
            "linux_compatibility_confidence": confidence,
            "linux_compatibility_source": "overrides.toml",
            "linux_compatibility_evidence": reason,
        }

    platforms = data.get("platforms") or {}
    summary = (record or {}).get("summary") or {}
    tier = str(summary.get("tier", "")).upper()
    if (record or {}).get("success") and tier in TIER_SCORES:
        total = int(summary.get("total") or 0)
        trending = str(summary.get("trendingTier", "")).upper()
        evidence = f"ProtonDB {tier.lower()} from {total} report(s)"
        if trending and trending != tier:
            evidence += f"; recent reports trend {trending.lower()}"
        return {
            "linux_compatibility_score": TIER_SCORES[tier],
            "linux_compatibility_tier": tier,
            "linux_compatibility_confidence": _confidence(
                str(summary.get("confidence", "")), total
            ),
            "linux_compatibility_source": (record or {}).get("source", "ProtonDB summary"),
            "linux_compatibility_evidence": evidence + ".",
        }

    if platforms.get("linux"):
        return {
            "linux_compatibility_score": TIER_SCORES["NATIVE"],
            "linux_compatibility_tier": "NATIVE",
            "linux_compatibility_confidence": "HIGH",
            "linux_compatibility_source": "Steam Store App-ID metadata",
            "linux_compatibility_evidence": (
                "Steam publishes a native Linux build; no newer compatibility "
                "report is cached."
            ),
        }

    requires_proton = bool(platforms.get("windows")) and not platforms.get("linux")
    return {
        "linux_compatibility_score": TIER_SCORES["UNKNOWN"],
        "linux_compatibility_tier": "UNKNOWN",
        "linux_compatibility_confidence": "LOW",
        "linux_compatibility_source": "Steam Store App-ID metadata" if requires_proton else "none",
        "linux_compatibility_evidence": (
            "Windows build requires Proton; no compatibility result is cached."
            if requires_proton else "No Linux compatibility evidence is cached."
        ),
    }
