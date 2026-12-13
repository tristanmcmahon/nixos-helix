"""Deterministic provenance screening for discovered repositories.

Game-port discovery attracts lure repositories: star-inflated, days old, from
throwaway accounts, with READMEs that push an installer. Nothing here uses a
model; every flag is a visible, testable rule over public metadata and README
text, and a suspect verdict removes the project from the catalogue's visible
rows and keeps it away from inference (README text is also the likeliest
carrier of prompt injection).
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

# README phrases that ask the reader to run something rather than build from source.
# Strong: no legitimate source port needs these. Weak: common in honest Windows
# READMEs too, so they only count together with a young or star-skewed repository.
STRONG_LURE = re.compile(
    r"powershell|\bpwsh\b|\biex\b|\birm\b|install button|one[- ]click install|"
    r"disable (?:your )?(?:antivirus|defender|windows defender)|add(?:ed)? (?:an? )?exclusion|"
    r"\bpassword\s*[:=]", re.IGNORECASE)
WEAK_LURE = re.compile(
    r"\.(?:exe|msi|bat|scr|ps1|cmd)\b|run as administrator|[A-Za-z0-9-]+\.github\.io/|"
    r"download(?:s)?[- ]?\d+[kKmM]", re.IGNORECASE)
GENERATED_OWNER = re.compile(r"(?:-(?:ctrl|alt|dev|official|team|hq|tool|tools|labs)\d*$|\d{4,})", re.I)


def _age_days(created_at: str, now: datetime | None = None):
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return ((now or datetime.now(timezone.utc)) - created).total_seconds() / 86400


def screen(repo: str, *, stars, forks, created_at: str, readme: str = "",
           now: datetime | None = None) -> dict:
    """Return {"verdict": "ok"|"caution"|"suspect"|"unchecked", "flags": [...]} for one project."""
    flags = []
    stars = stars if isinstance(stars, int) else None
    forks = forks if isinstance(forks, int) else None
    age = _age_days(created_at, now)
    young = age is not None and stars is not None and age <= 120 and stars >= 50
    skewed = stars is not None and forks is not None and stars >= 100 and forks * 50 <= stars
    if young:
        flags.append("new-and-star-heavy")
    if skewed:
        flags.append("stars-without-forks")
    if GENERATED_OWNER.search(repo.split("/", 1)[0]):
        flags.append("generated-looking-owner")      # informational only
    strong = STRONG_LURE.search(readme or "")
    weak = WEAK_LURE.search(readme or "")
    if strong:
        flags.append("installer-lure:" + strong.group(0).lower()[:30])
    if weak:
        flags.append("weak-lure:" + weak.group(0).lower()[:30])
    if age is None and stars is None and not readme:
        return {"verdict": "unchecked", "flags": flags}
    # suspect: hidden. caution: shown, labelled unvetted. ok: nothing notable.
    suspect = bool(strong) or (young and skewed) or (bool(weak) and skewed)
    caution = young or skewed or bool(weak)
    return {"verdict": "suspect" if suspect else "caution" if caution else "ok", "flags": flags}
