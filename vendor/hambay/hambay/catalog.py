"""Product language for the showroom, from a hamBay export of hamLife's own inbox classification.

Pure: no I/O, no clock (``now`` is an argument), never raises on malformed input. Lane membership comes
only from hamLife (via ``model.shelves``, which reuses the inbox lanes as they are); this module only
adds the display facts hamLife already recorded. Anything not recorded is ``None`` and is shown as
unknown, never guessed. In particular hamLife does not observe installation or deployment, so
``installed`` is always ``None``.
"""
from __future__ import annotations

import calendar
import re
import time

from . import hams, model

MARKER = re.compile(r"merge-on-accept:(hamLife#[0-9]{1,9}):([A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,64})#([0-9]{1,9})@([0-9a-f]{40})")
CI_REF = re.compile(r"ci:([A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,64})#([0-9]{1,9})@([0-9a-f]{7,40})")
REVIEW_REF = re.compile(r"review:([0-9]{1,9}):([0-9a-f]{8,64})")
SLOT_ID = re.compile(r"hamLife#([0-9]{1,9})")
GITHUB = "https://github.com/"
OWNER = "tristanmcmahon"


def _epoch(stamp):
    try:
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError, OverflowError):
        return None


def _text(value, limit=model.MAX_TEXT):
    return model._clean(value, limit) or None  # noqa: SLF001 - one sanitiser for the whole package


def _sentences(text, limit=260):
    """The leading whole sentences of ``text`` that fit in ``limit`` characters (at least the first, clipped)."""
    text = _text(text, 2000)
    if not text:
        return None
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = parts[0]
    for p in parts[1:]:
        if len(out) + 1 + len(p) > limit:
            break
        out += " " + p
    return out if len(out) <= limit else out[:limit - 1].rstrip() + "…"


def _url(repo, kind, number):
    if not (isinstance(repo, str) and repo.startswith(OWNER + "/")):
        return None
    return "%s%s/%s/%s" % (GITHUB, repo, kind, number)


def marker(node):
    """(member id, repo, pr, head) from a capability's merge-on-accept evidence, or None."""
    for e in (node or {}).get("evidence") or ():
        if isinstance(e, dict) and e.get("type") == "slot":
            m = MARKER.fullmatch(str(e.get("ref") or ""))
            if m:
                return m.group(1), m.group(2), int(m.group(3)), m.group(4)
    return None


def _member_number(item, node, mk):
    if mk:
        return int(SLOT_ID.fullmatch(mk[0]).group(1))
    for d in (item.get("members") or (node or {}).get("depends_on") or ()):
        m = SLOT_ID.fullmatch(str(d))
        if m:
            return int(m.group(1))
    m = SLOT_ID.fullmatch(str(item.get("id")))
    return int(m.group(1)) if m else None


def _qualification(item, com, mk):
    review = (com or {}).get("review") or {}
    out = {"review": None, "ci": None}
    quals = item.get("qualification")
    for q in quals if isinstance(quals, list) else ():
        ref = str(q.get("ref") or "") if isinstance(q, dict) else ""
        m = REVIEW_REF.fullmatch(ref)
        if m:
            out["review"] = {"ref": ref, "verdict": _text(review.get("verdict"), 40),
                             "summary": _text(review.get("summary"), 600),
                             "findings": review.get("findings") if type(review.get("findings")) is int else None,
                             "at": review.get("at") if isinstance(review.get("at"), (int, float)) else None}
        m = CI_REF.fullmatch(ref)
        if m:
            # hamLife records this ref only when every check passed at that exact head (hamlife.product)
            out["ci"] = {"ref": ref, "repo": m.group(1), "pr": int(m.group(2)), "head": m.group(3), "passed": True}
    return out


def _identity(item, node, mk, n, com):
    repo = mk[1] if mk else (com or {}).get("repo")
    issue = (com or {}).get("issue")
    issue_url = None
    if isinstance(issue, str) and "#" in issue:
        r, num = issue.rsplit("#", 1)
        issue_url = _url(r, "issues", num) if num.isdigit() else None
    return {"item": _text(item.get("id"), model.MAX_ID), "digest": item.get("digest") if isinstance(item.get("digest"), str) else None,
            "commission": n, "repo": repo, "pr": mk[2] if mk else None, "head": mk[3] if mk else None,
            "pr_url": _url(mk[1], "pull", mk[2]) if mk else None, "issue": issue, "issue_url": issue_url,
            "ledger_state": (node or {}).get("state")}


def humanise(item_id):
    """A readable name from an item id, used only when no title is recorded anywhere."""
    tail = str(item_id or "").rsplit("/", 1)[-1]
    tail = re.sub(r"^cap-", "", tail)
    tail = re.sub(r"-[0-9a-f]{8,}$", "", tail)
    words = tail.replace("-", " ").replace("_", " ").strip()
    return (words[:1].upper() + words[1:]) if words else str(item_id)


def _ham_of(item, mk, com):
    repo = mk[1] if mk else (com or {}).get("repo") or item.get("repo")
    return model._ham(repo) or None  # noqa: SLF001


def product(item, export):
    """One product card for an owner-lane (or deferred) inbox item."""
    node = (export.get("nodes") or {}).get(item.get("id"))
    mk = marker(node)
    n = _member_number(item, node, mk)
    com = (export.get("commissions") or {}).get(str(n)) if n is not None else None
    brief = item.get("brief") if isinstance(item.get("brief"), dict) else {}
    ham = _ham_of(item, mk, com)
    title = _text((com or {}).get("title"), 160) or _text(brief.get("receives"), 160) or humanise(item.get("id"))
    why = _sentences((com or {}).get("why"), 300) or _text(brief.get("why"))
    lims = brief.get("limitations")
    limitations = [t for t in (_text(x, 300) for x in (lims if isinstance(lims, list) else [])[:10]) if t]
    times = (export.get("times") or {}).get(item.get("id")) or {}
    return {"id": item.get("id"), "lane": item.get("lane"), "reason": _text(item.get("reason"), 300),
            "ham": ham, "identity_art": hams.identity(ham),
            "title": title, "why": why,
            "receives": _text(brief.get("receives"), 300), "authorises": _text(brief.get("changed"), 300),
            "inspect": _text(brief.get("inspect"), 300), "recommendation": _text(brief.get("recommendation"), 300),
            "ask": _text(brief.get("ask"), 300), "limitations": limitations,
            "qualification": _qualification(item, com, mk), "identity": _identity(item, node, mk, n, com),
            "until": _text(item.get("until"), 40), "signed": item.get("signed"),
            "presented_at": _epoch(times.get("presented") or times.get("candidate_ready")),
            # no isolated preview is qualified for any Ham yet (charter #249 slice 3); say so rather than invent one
            "preview": None}


def _collection_row(item, export):
    node = (export.get("nodes") or {}).get(item.get("id")) or {}
    mk = marker(node)
    n = _member_number(item, node, mk)
    com = (export.get("commissions") or {}).get(str(n)) if n is not None else None
    times = (export.get("times") or {}).get(item.get("id")) or {}
    reason = str(item.get("reason") or "")
    delegated = item.get("delegated") is True
    if delegated:
        accepted = "delegated"
    elif item.get("verified") is True:
        accepted = "signed"
    elif reason.startswith("accepted"):
        accepted = "claimed"
    else:
        accepted = None  # integrated without an acceptance decision (hamLife's own work)
    ledger_state = node.get("state")
    # A merge-on-accept capability advances to ``accepted`` in the ledger only after hamLife merged exactly that head
    # (hamlife.queue._reconcile_accepted); a verified signature with the ledger not yet advanced means the merge is pending.
    if mk and ledger_state == "accepted":
        merged = True
    elif mk and accepted == "signed":
        merged = False
    else:
        merged = None
    brief = item.get("brief") if isinstance(item.get("brief"), dict) else {}
    title = _text((com or {}).get("title"), 160) or _text(brief.get("receives"), 160) or humanise(item.get("id"))
    at = _epoch(times.get("accepted") or times.get("integrated") or times.get("last"))
    return {"id": item.get("id"), "ham": _ham_of(item, mk, com) or "hamLife", "title": title,
            "accepted": accepted, "merged": merged, "installed": None, "at": at,
            "pr_url": _url(mk[1], "pull", mk[2]) if mk else None, "head": mk[3] if mk else None,
            "reason": _text(reason, 200)}


def _returned(item, export):
    card = product(item, export)
    card["feedback"] = _text(item.get("feedback"), 400)
    return card


def catalogue(export, age, now=None):
    """{'state', 'arrivals', 'deferred', 'returned', 'collection', 'counts', 'skipped'} from an export.

    ``state`` follows ``model.shelves``: 'unavailable' (no readable inbox), 'stale', 'empty' or 'ready'.
    """
    out = {"state": "unavailable", "arrivals": [], "deferred": [], "returned": [], "collection": [],
           "counts": None, "skipped": 0}
    if not isinstance(export, dict):
        return out
    box = export.get("inbox")
    shelves = model.shelves(box, age)
    out["state"] = shelves["state"]
    out["skipped"] = shelves["skipped"]
    if shelves["state"] not in ("ready", "empty"):
        return out
    lanes = box.get("lanes") or {}
    out["counts"] = dict(box.get("counts") or {})
    by_id = {}
    for lane in ("owner_decision", "ready_for_acceptance", "deferred", "done", "hamlife"):
        for it in lanes.get(lane) or ():
            if isinstance(it, dict) and isinstance(it.get("id"), str):
                by_id[it["id"]] = it

    def build(cards, fn):
        rows = []
        for c in cards:
            try:
                rows.append(fn(by_id[c["id"]], export))
            except Exception:  # a malformed item is counted, never raised and never routed elsewhere
                out["skipped"] += 1
        return rows

    # owner_decision items are owner work too; shelves() only maps ready_for_acceptance, so add them here
    owner = [{"id": i["id"]} for i in lanes.get("owner_decision") or () if isinstance(i, dict) and isinstance(i.get("id"), str)]
    out["arrivals"] = build(owner + shelves["arrivals"], product)
    out["deferred"] = build(shelves["deferred"], product)
    returned = [{"id": i["id"]} for i in lanes.get("hamlife") or ()
                if isinstance(i, dict) and isinstance(i.get("id"), str) and i.get("feedback")]
    out["returned"] = build(returned, _returned)
    done = [{"id": i["id"]} for i in lanes.get("done") or ()
            if isinstance(i, dict) and isinstance(i.get("id"), str) and i.get("kind") == "capability"]
    out["collection"] = sorted(build(done, _collection_row), key=lambda r: (-(r["at"] or 0), r["id"]))
    out["arrivals"].sort(key=lambda c: (-(c["presented_at"] or 0), c["id"]))
    if out["state"] == "empty" and out["arrivals"]:
        out["state"] = "ready"
    return out


def by_ham(rows):
    """[(ham, rows newest first)] with Hams ordered by their newest row."""
    groups = {}
    for r in rows:
        groups.setdefault(r["ham"], []).append(r)
    return sorted(groups.items(), key=lambda kv: (-(kv[1][0]["at"] or 0), kv[0]))


def agreement(arrival_ids, feed):
    """Cross-check hamBay's owner-lane items against the Observatory live feed (live.json schema 1).

    Both derive from hamlife.inbox; a difference means one of them is reading stale or different state.
    Returns {'state': 'agree'|'disagree'|'unavailable', 'only_hambay': [...], 'only_observatory': [...]}.
    """
    try:
        if not isinstance(feed, dict) or feed.get("schema") != 1:
            raise ValueError
        items = feed["decisions"]["items"]
        theirs = {i["item"] for i in items if isinstance(i, dict) and isinstance(i.get("item"), str)}
        if feed["decisions"].get("count") != len(items):
            # the feed caps its lists; a truncated list cannot prove agreement
            raise ValueError
    except Exception:
        return {"state": "unavailable", "only_hambay": [], "only_observatory": []}
    ours = set(arrival_ids)
    a, b = sorted(ours - theirs), sorted(theirs - ours)
    return {"state": "agree" if not a and not b else "disagree", "only_hambay": a, "only_observatory": b}


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def ledger_alert(export):
    """(severity, text) for the mast when hamLife's programme ledger is faulted or filling, else None. Pure; never raises.
    A refused write is a factory fault (nothing advances); 80% and 95% are the early warnings hamLife itself uses."""
    try:
        led = export.get("ledger") if isinstance(export, dict) else None
        if not isinstance(led, dict):
            return None
        level, fault = led.get("level"), led.get("fault")
        used = _num(led.get("used"))
        days = _num(led.get("days_to_full"))
        eta = "" if days is None else (", about %d days to full" % round(days) if days >= 2 else ", under two days to full")
        kind = fault.get("kind") if isinstance(fault, dict) else None
        if level == "unknown" or kind == "unreadable":
            return ("bad", "Factory fault: programme ledger unreadable")
        if isinstance(fault, dict) or level == "full":
            what = {"capacity": "ledger full", "transient": "ledger writes keep being refused"}.get(kind, "ledger full" if level == "full" else "ledger write refused")
            return ("bad", "Factory fault: programme %s; nothing can advance" % what)
        if level in ("critical", "warn") and used is not None:
            return ("bad" if level == "critical" else "warn", "Programme ledger %d%% full%s" % (int(used * 100), eta))
        return None
    except Exception:  # noqa: BLE001
        return None
