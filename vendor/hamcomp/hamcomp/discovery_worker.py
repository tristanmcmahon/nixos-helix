"""First autonomous worker slice: bounded, resumable discovery only.

No ROM access, source execution, Git credentials, repository mutation, or
publication. The service manager must independently enforce containment,
idle/resource policy and network access before scheduling this entry point.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import urllib.parse

from .paths import DISCOVERY_MOUNT, DISCOVERY_SOURCE
from .storage import StorageError, _directory
from .sources import github
from .local_advice import advise
from . import provenance, research, research_agent, reviews

TOPICS = github.DEFAULT_TOPICS
REPO = re.compile(r"(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]{1,100}/(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]{1,100}")
MAX_RESPONSE = 1024 * 1024
MAX_CANDIDATES = 500
MAX_STATE = 2 * 1024 * 1024
MAX_ADVICE = 2
MAX_RESEARCH = 3
MAX_REVIEWS = 1   # Wikipedia is rate limited; one lookup per tick is plenty
STATE_FILE = "catalogue.json"


class WorkerError(RuntimeError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


WIKI_QUERY_FORMS = (
    {"action": "query", "list": "search", "srsearch": None, "srlimit": "3", "format": "json",
     "formatversion": "2"},
    {"action": "query", "prop": "revisions", "rvprop": "content|ids", "rvslots": "main", "titles": None,
     "format": "json", "formatversion": "2", "redirects": "1"},
)
WIKI_TEXT = re.compile(r"[^\x00-\x1f|<>{}\[\]]{1,200}")


def _allowed_url(parsed) -> bool:
    if parsed.scheme != "https" or parsed.fragment:
        return False
    if parsed.netloc == "api.github.com":
        return (parsed.path == "/search/repositories" or
                (re.fullmatch(r"/repos/" + REPO.pattern + r"/(?:readme|contents)", parsed.path)
                 and not parsed.query) or
                (re.fullmatch(r"/repos/" + REPO.pattern + r"/releases", parsed.path)
                 and parsed.query == "per_page=3") or
                (re.fullmatch(r"/repos/" + REPO.pattern, parsed.path) and not parsed.query))
    if parsed.netloc == "en.wikipedia.org" and parsed.path == "/w/api.php":
        try:
            params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            return False
        if any(len(v) != 1 for v in params.values()):
            return False
        flat = {k: v[0] for k, v in params.items()}
        for form in WIKI_QUERY_FORMS:
            if set(flat) == set(form) and all(
                    (WIKI_TEXT.fullmatch(flat[k]) if want is None else flat[k] == want)
                    for k, want in form.items()):
                return True
    return False


def fetch_public(url: str, headers: dict[str, str]) -> bytes:
    parsed = urllib.parse.urlsplit(url)
    if not _allowed_url(parsed):
        raise WorkerError("unexpected discovery URL")
    # Never inherit tokens, proxies or redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "hamcomp-discovery"
    })
    with opener.open(request, timeout=10) as response:
        body = response.read(MAX_RESPONSE + 1)
    if len(body) > MAX_RESPONSE:
        raise WorkerError("public response exceeds limit")
    return body


def load_state(directory: Path) -> dict:
    path = directory / STATE_FILE
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {"schema": 1, "candidates": {}}
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_STATE:
            raise WorkerError("unsafe worker state")
        data = json.loads(stream.read(MAX_STATE + 1))
    if (not isinstance(data, dict) or data.get("schema") != 1
            or not isinstance(data.get("candidates"), dict)
            or len(data["candidates"]) > MAX_CANDIDATES):
        raise WorkerError("invalid worker state")
    if "capacity" in data and not isinstance(data["capacity"], dict):
        raise WorkerError("invalid worker state")
    bad = []
    for key, entry in list(data["candidates"].items()):
        if (not isinstance(key, str) or not REPO.fullmatch(key) or not isinstance(entry, dict)
                or not isinstance(entry.get("repo"), str)
                or entry["repo"].lower() != key
                or not isinstance(entry.get("note"), str)):
            bad.append(key)
    if bad:
        # Quarantine: drop and count malformed records so one bad entry cannot halt discovery.
        for key in bad:
            del data["candidates"][key]
        cap = _capacity(data)
        cap["invalid"] += len(bad)
        cap["invalid_keys"] = (cap["invalid_keys"]
                               + [str(key)[:100] for key in bad])[-MAX_SKIPPED_REPOS:]
    return data


def save_state(directory: Path, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=True, sort_keys=True, indent=1).encode()
    if len(payload) > MAX_STATE:
        raise WorkerError("worker state exceeds limit")
    fd, name = tempfile.mkstemp(prefix=".catalogue-", dir=directory)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, directory / STATE_FILE)
        # Physical SMB crash durability still requires qualification.
    finally:
        tmp.unlink(missing_ok=True)


RESEARCH_TTL_DAYS = 30


def _stale(identity, now: str) -> bool:
    """True once an identity is older than the TTL (unparseable dates count as stale)."""
    if not isinstance(identity, dict):
        return False
    try:
        age = (datetime.fromisoformat(now) - datetime.fromisoformat(identity["researched_at"])).days
    except (KeyError, TypeError, ValueError):
        return True
    return age >= RESEARCH_TTL_DAYS


def ensure_metadata(item: dict, fetch) -> None:
    """Fill creation date, forks and stars for entries the search did not return, so
    provenance screening never runs blind. One public API call, only when missing."""
    if item.get("created_at") and item.get("forks") is not None:
        return
    meta = json.loads(fetch("https://api.github.com/repos/" + item["repo"], {}))
    if isinstance(meta, dict):
        item["created_at"] = meta.get("created_at") or item.get("created_at", "")
        if isinstance(meta.get("forks_count"), int):
            item["forks"] = meta["forks_count"]
        if isinstance(meta.get("stargazers_count"), int):
            item["stars"] = meta["stargazers_count"]


MAX_SKIPPED_REPOS = 50
EVICTABLE_KINDS = research.KINDS - research.PLAYABLE - {"unknown"}


def _make_room(entries: dict):
    """Remove ONE clearly useless entry and return its key, or None.

    Only entries with a researched, non-playable, non-unknown kind (tool, library,
    research, unrelated) are ever eligible; missing or unknown research is never
    evicted, whatever its provenance. Among eligible entries, provenance verdict
    'suspect' goes first, then the oldest `seen`, ties by repo name."""
    def eligible(v):
        found = v.get("research")
        return isinstance(found, dict) and found.get("kind") in EVICTABLE_KINDS

    def suspect(v):
        prov = v.get("provenance")
        return isinstance(prov, dict) and prov.get("verdict") == "suspect"

    pool = [(k, v) for k, v in entries.items() if isinstance(v, dict) and eligible(v)]
    if not pool:
        return None
    key, _ = min(pool, key=lambda kv: (not suspect(kv[1]), str(kv[1].get("seen", "")),
                                       str(kv[1].get("repo", kv[0])).lower(), kv[0]))
    del entries[key]
    return key


def _capacity(state: dict) -> dict:
    cap = state.setdefault("capacity", {})
    for name in ("skipped", "evicted", "invalid"):
        if not isinstance(cap.get(name), int) or isinstance(cap.get(name), bool):
            cap[name] = 0
    for name in ("skipped_repos", "invalid_keys", "evicted_repos"):
        if not isinstance(cap.get(name), list):
            cap[name] = []
    return cap


def tick(directory: Path, *, fetch=fetch_public, adviser=None, researcher=None, deep_researcher=None,
         reviewer=None, now=None) -> dict:
    """One bounded tick. Injected fetch/adviser are for offline fixture tests."""
    state = load_state(directory)
    entries = state["candidates"]
    if "capacity" in state:
        _capacity(state)    # normalise older or damaged list fields on every tick
    timestamp = now or datetime.now(timezone.utc).isoformat()
    # Fetch one page per topic; don't publish a partial crawl on failure.
    found = []
    for topic in TOPICS:
        found.extend(github.search_topic(topic, fetch=fetch, pages=1, env={}))
    for item in found:
        if not REPO.fullmatch(item.repo):
            continue
        key = item.repo.lower()
        note = item.note[:1000]
        if key not in entries and len(entries) >= MAX_CANDIDATES:
            cap = _capacity(state)
            evicted_key = _make_room(entries)
            if evicted_key is None:
                cap["skipped"] += 1
                cap["skipped_repos"] = (cap["skipped_repos"] + [item.repo])[-MAX_SKIPPED_REPOS:]
                continue
            cap["evicted"] += 1
            cap["evicted_repos"] = (cap["evicted_repos"]
                                    + [str(evicted_key)[:100]])[-MAX_SKIPPED_REPOS:]
        existing = entries.get(key, {})
        if existing.get("note") != note:
            existing.pop("advice", None)
            existing.pop("attempts", None)
        # A push is not a reason to forget what a project is: these repositories are pushed
        # almost daily, which would re-research the same few forever and starve the rest.
        # Research expires on age instead.
        if _stale(existing.get("research"), timestamp):
            existing.pop("research", None)
            existing.pop("research_attempts", None)
            existing.pop("review", None)
            existing.pop("investigation", None)
            existing.pop("investigation_attempts", None)
        entries[key] = {**existing, "repo": item.repo, "note": note,
                        "url": "https://github.com/" + item.repo, "seen": timestamp,
                        "stars": item.stars, "updated_at": item.updated_at,
                        "created_at": item.created_at, "forks": item.forks}
    if adviser is not None:
        # Failed local inference is deferred, not escalated to a cloud model.
        pending = sorted((v for v in entries.values()
                          if "advice" not in v and v.get("attempts", 0) < 2),
                         key=lambda v: (v.get("attempts", 0), v["repo"].lower()))
        for item in pending[:MAX_ADVICE]:
            result = adviser(item["repo"], item["note"])
            item["attempts"] = item.get("attempts", 0) + 1
            if result is not None:
                item["advice"] = {"model": result.model, "disposition": result.disposition,
                                  "reason": result.reason}
    # One deeper agent task per tick, before the inexpensive triage. Prioritize
    # unresolved identities, then enrich previously identified playable games.
    if deep_researcher is not None:
        # Never hand a repository to the agent that provenance screening has not cleared: a suspect lure is
        # screened out first (main also marks it research_attempts=2 so nothing reads its README), and an
        # unscreened entry has not been looked at yet.
        candidates = [v for v in entries.values() if "investigation" not in v
                      and isinstance(v.get("provenance"), dict)
                      and v["provenance"].get("verdict") in ("ok", "caution")
                      and v.get("investigation_attempts", 0) < 2
                      and ((v.get("research") or {}).get("kind") in research.PLAYABLE | {"unknown"}
                           or v.get("research_attempts", 0) >= 2)]
        candidates.sort(key=lambda v: ((v.get("research") or {}).get("kind") in research.PLAYABLE,
                                      v.get("investigation_attempts", 0), -(v.get("stars") or 0),
                                      v["repo"].lower()))
        if candidates:
            item = candidates[0]
            result = deep_researcher(item["repo"])
            item["investigation_attempts"] = item.get("investigation_attempts", 0) + 1
            if result:
                item["investigation"] = {**result, "researched_at": timestamp}
                identity = result["identity"]
                if identity["kind"] != "unknown":
                    item["research"] = {**identity, "model": result["model"],
                                        "readme_sha256": result["readme_sha256"],
                                        "evidence_sha256": result["evidence_sha256"],
                                        "source": item["url"], "researched_at": timestamp}
            save_state(directory, state)
    if researcher is not None:
        def needs_research(v):
            if v.get("research_attempts", 0) >= 2 or v.get("provenance", {}).get("verdict") == "suspect":
                return False
            found = v.get("research")
            # Ambiguity gets one deeper pass with more evidence, never a guess.
            return found is None or (found.get("kind") == "unknown" and not found.get("deep"))
        pending = sorted((v for v in entries.values() if needs_research(v)),
                         key=lambda v: (v.get("research_attempts", 0),
                                        -(v.get("stars") or 0), v["repo"].lower()))
        for item in pending[:MAX_RESEARCH]:
            deep = item.get("research_attempts", 0) >= 1 or item.get("research") is not None
            try:
                if deep:
                    source, digest = research.depth_evidence(item["repo"], fetch)
                else:
                    source, digest = research.readme(item["repo"], fetch)
                    ensure_metadata(item, fetch)
                    item["provenance"] = provenance.screen(
                        item["repo"], stars=item.get("stars"), forks=item.get("forks"),
                        created_at=item.get("created_at", ""), readme=source)
                    if item["provenance"]["verdict"] == "suspect":
                        # Never hand a lure README to a model, and never show it as a game.
                        item["research_attempts"] = 2
                        save_state(directory, state)
                        continue
                    # Repository name and description are public metadata evidence too;
                    # a README that never spells the game out often relies on them.
                    source = (f"Repository: {item['repo']}\nDescription: {item.get('note', '')}"
                              f"\n\nREADME:\n" + source)
                result = researcher(item["repo"], source)
                item["research_attempts"] = item.get("research_attempts", 0) + 1
                if result:
                    item["research"] = {**result, "evidence_sha256": digest, "deep": deep,
                                        "source": item["url"], "researched_at": timestamp}
                elif deep and item.get("research"):
                    item["research"]["deep"] = True
            except (OSError, ValueError, KeyError, TypeError):
                item["research_attempts"] = item.get("research_attempts", 0) + 1
            # Checkpoint each investigation even if the service times out later.
            save_state(directory, state)
    # Entries researched before provenance screening existed get a README-only
    # check (no model), a couple per tick.
    unscreened = sorted((v for v in entries.values() if "provenance" not in v and v.get("research")),
                        key=lambda v: (-(v.get("stars") or 0), v["repo"].lower()))
    for item in unscreened[:2]:
        try:
            text, _ = research.readme(item["repo"], fetch)
            ensure_metadata(item, fetch)
            item["provenance"] = provenance.screen(
                item["repo"], stars=item.get("stars"), forks=item.get("forks"),
                created_at=item.get("created_at", ""), readme=text)
        except (OSError, ValueError, KeyError, TypeError):
            item["provenance"] = {"verdict": "unchecked", "flags": []}
        save_state(directory, state)
    if reviewer is not None:
        # Review scores only for identified, playable games, and only once.
        wanted = sorted((v for v in entries.values()
                         if isinstance(v.get("research"), dict)
                         and v["research"].get("kind") in research.PLAYABLE
                         and v["research"].get("title") and "review" not in v
                         and v.get("provenance", {}).get("verdict") != "suspect"
                         and v.get("review_attempts", 0) < 2),
                        key=lambda v: (-(v.get("stars") or 0), v["repo"].lower()))
        for item in wanted[:MAX_REVIEWS]:
            try:
                item["review"] = reviewer(item["research"]["title"], timestamp,
                                          item["research"].get("platform", ""))
            except urllib.error.HTTPError as exc:
                if exc.code == 429:      # asked to slow down: try again later, no attempt used
                    break
                item["review_attempts"] = item.get("review_attempts", 0) + 1
            except (OSError, ValueError, KeyError, TypeError):
                item["review_attempts"] = item.get("review_attempts", 0) + 1
            save_state(directory, state)
    state["last_success"] = timestamp
    save_state(directory, state)
    return state


def discovery_directory():
    """Pin the dedicated mount root: exact mount point, CIFS source and rw."""
    return _directory(DISCOVERY_MOUNT, DISCOVERY_MOUNT, {"cifs", "smb3"},
                      DISCOVERY_SOURCE, True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--check", action="store_true",
                      help="verify mount identity and writability only; write nothing")
    parser.add_argument("--hamllm", type=Path,
                        help="trusted local hamLLM executable; only after idle/egress qualification")
    parser.add_argument("--deep-agent", action="store_true",
                        help="enable the local research agent (needs --hamllm); OFF by default and separate from "
                             "--hamllm, which the host already passes for the cheaper triage. Only after the "
                             "activation gate in docs/local-autonomy-workbench.md")
    args = parser.parse_args(argv)
    try:
        # Existing, independently provisioned directory only. No fallback.
        with discovery_directory() as state:
            if args.check:
                print("hamcomp discovery mount ok")
                return 0
            researcher = None
            if args.hamllm:
                researcher = lambda repo, source: research.investigate(args.hamllm, repo, source, timeout=60)
            deep = None
            if args.hamllm and args.deep_agent:     # a separate, explicit opt-in: --hamllm alone never starts it
                deep = lambda repo: research_agent.investigate(repo, fetch_public, seconds=95)
            tick(state, researcher=researcher, deep_researcher=deep,
                 reviewer=lambda title, now, platform: reviews.lookup(title, fetch_public, now, platform))
        return 0
    except (StorageError, WorkerError, github.DiscoveryError, OSError,
            ValueError, TypeError, KeyError) as exc:
        # Systemd journal is on-demand; no desktop notification.
        print(f"hamcomp discovery deferred: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
