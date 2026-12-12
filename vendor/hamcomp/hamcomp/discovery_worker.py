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
import urllib.request
import urllib.parse

from .paths import DISCOVERY_MOUNT, DISCOVERY_SOURCE
from .storage import StorageError, _directory
from .sources import github
from .local_advice import advise
from . import research, research_agent

TOPICS = github.DEFAULT_TOPICS
REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
MAX_RESPONSE = 1024 * 1024
MAX_CANDIDATES = 500
MAX_STATE = 2 * 1024 * 1024
MAX_ADVICE = 2
MAX_RESEARCH = 2
STATE_FILE = "catalogue.json"


class WorkerError(RuntimeError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_public(url: str, headers: dict[str, str]) -> bytes:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "api.github.com"
            or parsed.fragment or not (
                parsed.path == "/search/repositories" or
                (re.fullmatch(r"/repos/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/(?:readme|contents)", parsed.path)
                 and not parsed.query) or
                (re.fullmatch(r"/repos/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/releases", parsed.path)
                 and parsed.query == "per_page=3"))):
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
    for key, entry in data["candidates"].items():
        if (not REPO.fullmatch(key) or not isinstance(entry, dict)
                or not isinstance(entry.get("repo"), str)
                or entry["repo"].lower() != key
                or not isinstance(entry.get("note"), str)):
            raise WorkerError("invalid candidate record")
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


def tick(directory: Path, *, fetch=fetch_public, adviser=None, researcher=None, deep_researcher=None, now=None) -> dict:
    """One bounded tick. Injected fetch/adviser are for offline fixture tests."""
    state = load_state(directory)
    entries = state["candidates"]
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
            continue
        existing = entries.get(key, {})
        if existing.get("note") != note:
            existing.pop("advice", None)
            existing.pop("attempts", None)
        if item.updated_at and existing.get("updated_at") != item.updated_at:
            existing.pop("research", None)
            existing.pop("research_attempts", None)
            existing.pop("investigation", None)
            existing.pop("investigation_attempts", None)
        entries[key] = {**existing, "repo": item.repo, "note": note,
                        "url": "https://github.com/" + item.repo, "seen": timestamp,
                        "stars": item.stars, "updated_at": item.updated_at}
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
        candidates = [v for v in entries.values() if "investigation" not in v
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
        pending = sorted((v for v in entries.values()
                          if "research" not in v and v.get("research_attempts", 0) < 2),
                         key=lambda v: (v.get("research_attempts", 0),
                                        -(v.get("stars") or 0), v["repo"].lower()))
        for item in pending[:MAX_RESEARCH]:
            try:
                source, digest = research.readme(item["repo"], fetch)
                # Repository name and description are public metadata evidence too;
                # a README that never spells the game out often relies on them.
                context = f"Repository: {item['repo']}\nDescription: {item.get('note', '')}\n\nREADME:\n"
                result = researcher(item["repo"], context + source)
                item["research_attempts"] = item.get("research_attempts", 0) + 1
                if result:
                    item["research"] = {**result, "readme_sha256": digest,
                                        "source": item["url"], "researched_at": timestamp}
            except (OSError, ValueError, KeyError, TypeError):
                item["research_attempts"] = item.get("research_attempts", 0) + 1
            # Checkpoint each investigation even if the service times out later.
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
    args = parser.parse_args(argv)
    try:
        # Existing, independently provisioned directory only. No fallback.
        with discovery_directory() as state:
            if args.check:
                print("hamcomp discovery mount ok")
                return 0
            researcher = None
            if args.hamllm:
                researcher = lambda repo, source: research.investigate(args.hamllm, repo, source, timeout=25)
            deep = None
            if args.hamllm:
                deep = lambda repo: research_agent.investigate(repo, fetch_public, seconds=95)
            tick(state, researcher=researcher, deep_researcher=deep)
        return 0
    except (StorageError, WorkerError, github.DiscoveryError, OSError,
            ValueError, TypeError, KeyError) as exc:
        # Systemd journal is on-demand; no desktop notification.
        print(f"hamcomp discovery deferred: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
