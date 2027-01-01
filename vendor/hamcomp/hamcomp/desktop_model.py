"""Desktop read model and durable owner-intent inbox.

No network, builds, approval, or publication here. The inbox is deliberately
separate from the discovery identity and trusted policy. Requests authorize
interest, not executable code; a future admitted installer consumes them.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from . import evidence, game, manifest, publish, research
from .storage import checked_state, storage_check

REPO = re.compile(r"(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]{1,100}/(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]{1,100}")
MAX_FILE = 2 * 1024 * 1024
MAX_REQUEST = 100
ARCADE = re.compile(r"\b(?:mame|hamcade|arcade roms?|arcade sets?)\b", re.I)


@dataclass(frozen=True)
class Entry:
    repo: str
    name: str
    platform: str = ""
    game_id: str = ""
    stars: int | None = None
    updated: str = ""
    seen: str = ""
    score: int | None = None
    review_source: str = ""
    assets: str = "Not checked"
    maturity: str = "Unknown"
    status: str = "Unreviewed"
    note: str = ""
    alternates: tuple = ()
    controller: dict | None = None
    controller_text: str = "no controller profile"


_MODEL_LABELS = {"dualsense": "DualSense", "dualsense-edge": "Edge"}


def controller_info(profile):
    """Plain-data controller readiness and a short label; pure, no I/O."""
    if profile is None:
        return None, "no controller profile"
    models = list(profile.models)
    text = ", ".join([_MODEL_LABELS.get(x, x) for x in models]
                     + ["rumble on" if profile.rumble else "rumble off",
                        f"v{profile.version}"])
    return {"version": profile.version, "models": models, "rumble": profile.rumble}, text


_STAGE_RANK = {"playable": 0, "beta": 1, "in-progress": 2, "early": 3}


def _stage_rank(maturity):
    word = (maturity or "").split(" ", 1)[0].casefold()
    return _STAGE_RANK.get(word, 4)


def curate(rows):
    """One best implementation per (title, platform); order otherwise unchanged."""
    rows = list(rows)
    groups = {}
    for i, r in enumerate(rows):
        title = research._squash(r.name)
        if not title or r.status == "Requested":
            continue
        groups.setdefault((title, research._squash(r.platform)), []).append(i)

    def rank(r):
        return (not r.game_id, _stage_rank(r.maturity), r.score is None,
                -(r.score or 0), -(r.stars or 0), r.repo)

    replaced, dropped = {}, set()
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        best = min(idxs, key=lambda i: rank(rows[i]))
        others = sorted(rows[i].repo for i in idxs if i != best)
        keep = rows[best]
        sep = "\n" if keep.note else ""
        replaced[best] = replace(keep, alternates=tuple(others),
                                 note=keep.note + sep + "Alternatives: " + ", ".join(others))
        dropped.update(i for i in idxs if i != best)
    return [replaced.get(i, r) for i, r in enumerate(rows) if i not in dropped]


@dataclass(frozen=True)
class Snapshot:
    library: tuple[Entry, ...]
    discovery: tuple[Entry, ...]
    warnings: tuple[str, ...]


def _json(path: Path, default):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return default
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise ValueError("invalid metadata file")
        raw = stream.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            raise ValueError("metadata exceeds limit")
        return json.loads(raw)


def _dir(path: Path, create=False):
    if create:
        path.mkdir(exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("unsafe directory: " + path.name)
    return path


def _inbox(state: Path, create=False) -> Path:
    return _dir(state / "requests", create)  # owner-only intent directory


def _queued(state: Path) -> set[str]:
    result = set()
    if not (state / "requests").exists():
        return result
    inbox = _inbox(state)
    for p in inbox.glob("*.json"):
        item = _json(p, {})
        if item.get("schema") == 1 and isinstance(item.get("repositories"), list):
            result.update(r.lower() for r in item["repositories"]
                          if isinstance(r, str) and REPO.fullmatch(r))
    return result


def enqueue(paths, repos: list[str]) -> int:
    """One atomic, idempotent batch. Never executes a selected repository."""
    if not repos or len(repos) > MAX_REQUEST or not all(REPO.fullmatch(r) for r in repos):
        raise ValueError("select between 1 and 100 valid repositories")
    normalized = sorted(set(r.lower() for r in repos))
    with checked_state(paths) as checked:
        remaining = sorted(set(normalized) - _queued(checked.state))
        if not remaining:
            return 0
        inbox = _inbox(checked.state, True)
        key = hashlib.sha256("\n".join(remaining).encode()).hexdigest()
        data = {"schema": 1, "repositories": remaining,
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "intent": "research-and-install-if-qualified"}
        # Same selection produces the same filename; the whole batch is atomic.
        fd, name = tempfile.mkstemp(prefix=".request-", dir=inbox)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(data, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, inbox / (key + ".json"))
        finally:
            Path(name).unlink(missing_ok=True)
        return len(remaining)


def _number(value, maximum=None):
    return value if type(value) is int and value >= 0 and (maximum is None or value <= maximum) else None


def _review(data, repo):
    record = data.get(repo, {})
    if not isinstance(record, dict):
        return None, ""
    source = record.get("source", "")
    if not isinstance(source, str) or not source.startswith("https://www.metacritic.com/game/"):
        return None, ""
    return _number(record.get("score"), 100), source


def _wiki_review(data):
    """Score the worker attributed to a Wikipedia article's cited Metacritic aggregate."""
    if not isinstance(data, dict):
        return None, ""
    url, score = data.get("url"), data.get("score")
    if (type(score) is int and 0 <= score <= 100 and isinstance(url, str)
            and url.startswith("https://en.wikipedia.org/wiki/")):
        return score, url
    return None, ""


def _date(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError, OSError, OverflowError):
        return None


def _assets_label(assets):
    """Asset requirement exactly as the project's own text states it, else unknown."""
    if not isinstance(assets, dict):
        return "Not checked"
    if assets.get("rom_required") == "yes":
        detail = assets.get("detail") if isinstance(assets.get("detail"), str) else ""
        return ("Needs your ROM: " + detail.strip()[:80]) if detail.strip() else "Needs your ROM"
    if assets.get("rom_required") == "no":
        return "No ROM needed"
    return "Not checked"


def _maturity_label(maturity, pushed):
    """Claimed stage (grounded in the README) plus upstream activity from dates."""
    stage = maturity.get("stage") if isinstance(maturity, dict) else None
    if stage not in ("playable", "beta", "in-progress", "early"):
        return "Unknown"
    when = _date(pushed) if isinstance(pushed, str) else None
    if when is None:
        return stage.capitalize()
    days = (datetime.now(timezone.utc).timestamp() - when) / 86400
    activity = "active" if days <= 365 else "quiet" if days <= 730 else "inactive"
    return f"{stage.capitalize()} · {activity}"


def sorted_entries(entries, order="Popularity", ready_only=False, query=""):
    rows = [r for r in entries if (not ready_only or r.assets == "Ready to compile")
            and query.casefold() in (r.name + " " + r.repo + " " + r.platform).casefold()]
    def key(r):
        if order == "Metacritic":
            value = r.score
        elif order == "Recency":
            value = _date(r.updated)
        else:
            value = r.stars
        return (value is None, -(value or 0), r.name.casefold(), r.repo)
    return sorted(rows, key=key)


def _installable(paths, m) -> bool:
    """sm64ex, or a Nix-route manifest game with an entrypoint and its recipes/ID.nix."""
    if m is None:
        return False
    if m.id in game.RECIPES:
        return True
    try:
        return bool(m.route == "nix" and m.entrypoint
                    and game.manifest_game(paths, m.id) is not None)
    except (OSError, ValueError):
        return False


def snapshot(paths) -> Snapshot:
    warnings, library, rows = [], [], []
    manifests, errors = manifest.load_dir(paths.manifests)
    warnings.extend(errors)
    by_repo = {m.repo.lower(): m for m in manifests if m.platform.lower() not in ("arcade", "mame")}
    with checked_state(paths) as checked:
        state = checked.state
        try:
            catalogue = _json(state / "autonomy/discovery/catalogue.json", {}).get("candidates", {})
            if not isinstance(catalogue, dict):
                raise ValueError("invalid catalogue")
        except (OSError, ValueError, AttributeError) as exc:
            catalogue = {}
            warnings.append("Discovery unavailable: " + str(exc))
        if not catalogue:
            warnings.append("Discovery catalogue is empty or not yet accessible.")
        try:
            reviews = _json(state / "metadata/reviews.json", {})
            if not isinstance(reviews, dict):
                raise ValueError("invalid review cache")
        except (OSError, ValueError):
            reviews = {}
            warnings.append("Review cache unavailable.")
        queued = _queued(state)
        try:
            if paths.production:
                storage_check(paths)
            storage_ready = True
        except (OSError, RuntimeError, ValueError):
            storage_ready = False
        pending_research = 0
        suspect = 0
        for key in sorted(set(catalogue) | set(by_repo)):
            raw = catalogue.get(key, {})
            if not isinstance(raw, dict) or not REPO.fullmatch(key):
                continue
            m = by_repo.get(key)
            note = str(raw.get("note", ""))[:1000]
            if ARCADE.search(key + " " + note):
                continue
            identity = raw.get("research")
            if not m and isinstance(raw.get("provenance"), dict) and raw["provenance"].get("verdict") == "suspect":
                suspect += 1
                continue
            if not m:
                if not isinstance(identity, dict) or identity.get("kind") == "unknown":
                    pending_research += 1
                    continue
                if identity.get("kind") not in research.PLAYABLE:
                    continue
                if not all(isinstance(identity.get(k), str) and identity[k].strip()
                           for k in ("title", "platform", "summary", "quote")) \
                        or not (identity.get("evidence_sha256") or identity.get("readme_sha256")):
                    pending_research += 1
                    continue
                if ARCADE.search(identity["platform"] + " " + identity["title"]):
                    continue
                note = identity["summary"] + "\nEvidence: " + identity["quote"]
                for label, field in (("Maturity", "maturity"), ("Assets", "assets")):
                    extra = identity.get(field)
                    if isinstance(extra, dict) and isinstance(extra.get("quote"), str):
                        note += f"\n{label} evidence: " + extra["quote"]
                investigation = raw.get("investigation", {})
                if isinstance(investigation, dict) and isinstance(investigation.get("findings"), list):
                    for finding in investigation["findings"][:12]:
                        if isinstance(finding, dict):
                            note += "\n" + str(finding.get("topic", "")) + ": " + str(finding.get("claim", ""))[:350]
            title = m.name if m else identity["title"]
            score, review_source = _review(reviews, key)
            if score is None:
                score, review_source = _wiki_review(raw.get("review"))
            stars = _number(raw.get("stars"))
            if stars is None:
                hit = re.search(r"\[stars (\d+)\]$", note)
                stars = int(hit.group(1)) if hit else None
            status, assets = "Research complete" if not m else "Unreviewed", "Not checked"
            prov = raw.get("provenance") if isinstance(raw.get("provenance"), dict) else {}
            if not m and prov.get("verdict") == "caution":
                status = "Research complete · unvetted"
                note += "\nProvenance caution: " + ", ".join(str(f) for f in prov.get("flags", []))[:200]
            maturity = "Unknown"
            if not m:
                assets = _assets_label(identity.get("assets"))
                maturity = _maturity_label(identity.get("maturity"), raw.get("updated_at"))
            if _installable(paths, m):
                status = "Supported recipe"
                if storage_ready:
                    try:
                        # Only the existing deterministic matcher; never infer
                        # asset availability from filenames or an LLM.
                        with checked_state(paths, roms=True) as rom_paths:
                            # Nix games carry their ROM facts in the manifest.
                            game.find_rom(m.id, rom_paths.roms,
                                          manifest=None if m.id in game.RECIPES else m)
                        assets = "Ready to compile"
                    except (game.GameError, OSError, RuntimeError, ValueError):
                        assets = "Assets not verified"
                else:
                    assets = "Storage unavailable"
                try:
                    gdir = state / "library" / m.id
                    pointer = publish.read_pointer(gdir)
                    if pointer:
                        version = gdir / "versions" / pointer["version"]
                        if publish.version_digest(version) != pointer["version"]:
                            raise ValueError("installed digest differs")
                        status = "Installed"
                    elif storage_ready:
                        candidate = game.latest_candidate(paths, m.id)
                        if (candidate and evidence.tree_digest(candidate / "tree") == candidate.name
                                and _json(candidate / "smoke.json", {}).get("status") == "PASS"):
                            status = "Ready to test"
                except (OSError, ValueError, RuntimeError) as exc:
                    status = "Unavailable"
                    warnings.append(title + ": " + str(exc))
            if key in queued and status not in ("Installed", "Ready to test"):
                status = "Requested"
            controller, controller_text = controller_info(m.controller if m else None)
            row = Entry(repo=key, name=title, platform=m.platform if m else identity["platform"],
                        game_id=m.id if m else "", stars=stars,
                        updated=str(raw.get("updated_at") or ""),
                        seen=str(raw.get("seen") or ""), score=score,
                        review_source=review_source, assets=assets, maturity=maturity,
                        status=status, note=note, controller=controller,
                        controller_text=controller_text)
            if status in ("Installed", "Ready to test"):
                library.append(row)
            else:
                rows.append(row)
        if suspect:
            warnings.append(f"{suspect} projects hidden: suspicious provenance (new, star-heavy or installer-lure repositories).")
        if pending_research:
            warnings.append(f"{pending_research} projects awaiting game identification (hidden until researched).")
    return Snapshot(tuple(library), tuple(curate(rows)), tuple(warnings))
