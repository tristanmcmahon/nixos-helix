"""Attributable review scores from Wikipedia's cited Metacritic aggregate.

Deterministic: no model produces or adjusts a number. An article is accepted
only if it has a video-game infobox and its title matches the identified game;
the score is the ``MC`` field of the article's ``Video game reviews`` template.
The page URL and revision are kept as the source. Absence is recorded as
absence, never estimated.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse

from .research import _squash

API = "https://en.wikipedia.org/w/api.php"
BAD = re.compile(r"[\x00-\x1f|<>{}\[\]]")
SCORE = re.compile(r"^\|\s*MC(?:_([A-Za-z0-9]+))?\s*=\s*(\d{1,3})\s*(?:/\s*100)?\s*(?:<|\||$|\{\{)", re.MULTILINE)
SUFFIX = re.compile(r"\s*\((?:\d{4} )?(?:video game|game|series)\)\s*$", re.I)


def _url(**params):
    return API + "?" + urllib.parse.urlencode(params)


def _template(text):
    """The text of the first balanced {{Video game reviews ...}} template."""
    start = text.lower().find("{{video game reviews")
    if start < 0:
        return ""
    depth, i = 0, start
    while i < len(text) - 1:
        pair = text[i:i + 2]
        if pair == "{{":
            depth += 1
            i += 2
        elif pair == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return text[start:i]
        else:
            i += 1
    return ""


def parse_page(title, text):
    """({platform key: score}, evidence) from article wikitext, or (None, reason).

    The key is "" for the plain ``MC`` field and e.g. "XBOX" for ``MC_XBOX``.
    """
    if "{{infobox video game" not in text.lower():
        return None, "not a video game article"
    block = _template(text)
    if not block:
        return None, "no reviews template"
    scores, lines = {}, []
    for hit in SCORE.finditer(block):
        score = int(hit.group(2))
        if 0 <= score <= 100:
            scores[hit.group(1) or ""] = score
            lines.append(hit.group(0).strip()[:60])
    if not scores:
        return None, "no Metacritic aggregate"
    return scores, "; ".join(lines)[:240]


def choose(scores, platform):
    """One score, only when it is unambiguous for the game's original platform."""
    if "" in scores:
        return "", scores[""]
    wanted = _squash(platform or "").replace(" ", "")
    matches = [k for k in scores if wanted and (k.lower() in wanted or wanted in k.lower())]
    if len(matches) == 1:
        return matches[0], scores[matches[0]]
    if len(scores) == 1 and not wanted:
        key = next(iter(scores))
        return key, scores[key]
    return None


def lookup(game_title, fetch, now="", platform=""):
    """Find the game's article and its cited Metacritic aggregate.

    Returns a dict with the score and source, or {"score": None, "reason": ...}.
    Network errors propagate (the caller retries a bounded number of times).
    """
    if not isinstance(game_title, str) or not 2 <= len(game_title.strip()) <= 160 or BAD.search(game_title):
        raise ValueError("invalid title")
    wanted = _squash(game_title)
    found = json.loads(fetch(_url(action="query", list="search", srsearch=game_title.strip() + " video game",
                                  srlimit=3, format="json", formatversion=2), {}))
    candidates = [r["title"] for r in found.get("query", {}).get("search", [])
                  if isinstance(r.get("title"), str) and not BAD.search(r["title"])]
    for candidate in candidates:
        # The article must be about this game: titles equal once punctuation,
        # case and a "(video game)" suffix are ignored.
        if _squash(SUFFIX.sub("", candidate)) != wanted:
            continue
        page = json.loads(fetch(_url(action="query", prop="revisions", rvprop="content|ids", rvslots="main",
                                     titles=candidate, format="json", formatversion=2, redirects=1), {}))
        pages = page.get("query", {}).get("pages", [])
        if not pages or "revisions" not in pages[0]:
            continue
        revision = pages[0]["revisions"][0]
        text = revision.get("slots", {}).get("main", {}).get("content", "")
        scores, evidence = parse_page(candidate, text)
        if scores is None:
            continue
        picked = choose(scores, platform)
        if picked is None:
            # Several platform aggregates and none clearly the original: report them
            # all, choose none.
            return {"score": None, "reason": "platform ambiguous", "scores": scores, "page": candidate,
                    "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(candidate.replace(" ", "_")),
                    "checked_at": now}
        key, score = picked
        return {"score": score, "platform_key": key, "aggregator": "Metacritic (as cited on Wikipedia)", "page": candidate,
                "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(candidate.replace(" ", "_")),
                "revid": revision.get("revid"), "evidence": evidence,
                "wikitext_sha256": hashlib.sha256(text.encode()).hexdigest(), "checked_at": now}
    return {"score": None, "reason": "no matching article with a Metacritic aggregate", "checked_at": now}
