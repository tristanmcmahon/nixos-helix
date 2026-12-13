"""Find candidate projects on GitHub: topic searches and awesome-style lists.

Both only read public pages. A token in GITHUB_TOKEN raises the search rate
limit; it is read from the environment and never stored.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

Fetch = Callable[[str, dict[str, str]], bytes]

DEFAULT_TOPICS = ("decompilation", "recompilation", "static-recompilation")
LINK = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
# github.com/<these>/... are site pages, not repositories.
NOT_OWNERS = {"topics", "orgs", "sponsors", "features", "about", "marketplace", "settings",
              "login", "collections", "trending", "search", "pricing", "enterprise"}


class DiscoveryError(RuntimeError):
    pass


@dataclass(frozen=True)
class Found:
    repo: str
    source: str
    url: str
    note: str
    stars: int | None = None
    updated_at: str = ""
    created_at: str = ""
    forks: int | None = None


def http_fetch(url: str, headers: dict[str, str]) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "hamcomp", **headers})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            try:
                reason = json.loads(exc.read()).get("message", "")
            except (ValueError, OSError):
                reason = ""
            raise DiscoveryError(f"refused by {url} (HTTP {exc.code}): {reason or 'rate limited?'} "
                                 "Set GITHUB_TOKEN or retry later if this is a rate limit.") from exc
        raise DiscoveryError(f"HTTP {exc.code} from {url}") from exc
    except urllib.error.URLError as exc:
        raise DiscoveryError(f"cannot reach {url}: {exc.reason}") from exc


def _headers(env: dict[str, str]) -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    if env.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {env['GITHUB_TOKEN']}"
    return headers


def search_topic(topic: str, fetch: Fetch = http_fetch, pages: int = 2,
                 env: dict[str, str] | None = None) -> list[Found]:
    """Repositories carrying a topic, newest activity first. Forks and archived repos are skipped."""
    env = dict(os.environ) if env is None else env
    found: list[Found] = []
    for page in range(1, pages + 1):
        query = urllib.parse.urlencode({"q": f"topic:{topic}", "sort": "updated",
                                        "per_page": 50, "page": page})
        url = f"https://api.github.com/search/repositories?{query}"
        try:
            items = json.loads(fetch(url, _headers(env)))["items"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise DiscoveryError(f"unexpected response from {url}") from exc
        for item in items:
            if item.get("fork") or item.get("archived"):
                continue
            description = (item.get("description") or "").strip()
            found.append(Found(
                repo=item["full_name"],
                source=f"github-topic:{topic}",
                url=item["html_url"],
                note=f"{description} [stars {item.get('stargazers_count', 0)}]".strip(),
                stars=item.get("stargazers_count"),
                updated_at=item.get("pushed_at") or item.get("updated_at") or "",
                created_at=item.get("created_at") or "",
                forks=item.get("forks_count"),
            ))
        if len(items) < 50:
            break
    return found


def parse_links(text: str, source: str, page_url: str) -> list[Found]:
    """GitHub repository links in a page, once each, in order of appearance."""
    seen: set[str] = set()
    found: list[Found] = []
    for owner, name in LINK.findall(text):
        name = name.removesuffix(".git").rstrip(".")
        if owner.lower() in NOT_OWNERS or not name:
            continue
        repo = f"{owner}/{name}"
        if repo.lower() in seen:
            continue
        seen.add(repo.lower())
        found.append(Found(repo=repo, source=source, url=page_url, note=f"linked from {page_url}"))
    return found


def list_repo(list_repo_name: str, fetch: Fetch = http_fetch) -> list[Found]:
    """Repositories linked from the README of a curated list repository."""
    url = f"https://raw.githubusercontent.com/{list_repo_name}/HEAD/README.md"
    text = fetch(url, {}).decode("utf-8", "replace")
    found = parse_links(text, f"github-list:{list_repo_name}", f"https://github.com/{list_repo_name}")
    return [f for f in found if f.repo.lower() != list_repo_name.lower()]
