"""Showroom state contract: what the read-only view must show for any inbox snapshot. No I/O, no network, no credentials."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

from . import batchdesk

STALE_AFTER_SECONDS = 3600
MAX_TEXT = 200
MAX_ID = 100
HEAD_LEN = 12
_BAD_CATEGORIES = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")


def _clean(value, limit=MAX_TEXT):
    """Return value as bounded text with control/format/line-separator characters removed."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    text = "".join(c for c in str(value) if unicodedata.category(c) not in _BAD_CATEGORIES)
    return text.strip()[:limit].strip()


def _ham(repo):
    name = _clean(repo, 300).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return name


def _card(item):
    """Build one card from an item, or return None if it is unusable."""
    if not isinstance(item, dict):
        return None
    cid = _clean(item.get("id"), MAX_ID)
    if not cid:
        return None
    title = _clean(item.get("title")) or _clean(item.get("why"))
    ham = _ham(item.get("repo"))
    head = _clean(item.get("head_sha") or item.get("head") or item.get("sha"), 200)[:HEAD_LEN]
    evidence = item.get("evidence")
    count = len(evidence) if isinstance(evidence, (list, tuple)) else 0
    limitations = []
    if not title:
        limitations.append("no title")
    if not ham:
        limitations.append("no repo")
    if not head:
        limitations.append("no pinned head")
    if count == 0:
        limitations.append("no evidence")
    extra = item.get("limitations")
    if isinstance(extra, (list, tuple)):
        for entry in extra[:20]:
            text = _clean(entry)
            if text and text not in limitations:
                limitations.append(text)
    return {"id": cid, "title": title, "ham": ham, "head": head,
            "evidence": count, "limitations": limitations}


def _build(items):
    cards, skipped = [], 0
    if not isinstance(items, (list, tuple)):
        return cards, skipped
    for item in items:
        try:
            card = _card(item)
        except Exception:
            card = None
        if card is None:
            skipped += 1
        else:
            cards.append(card)
    cards.sort(key=lambda c: (c["id"], c["title"], c["ham"], c["head"]))
    return cards, skipped


def cards(items):
    """Ordered card dicts for the usable items; malformed items are skipped, never raised."""
    return _build(items)[0]


def summary(items, age):
    """{'state', 'cards' (empty unless ready), 'skipped'} for an inbox snapshot."""
    state = showroom_state(items, age)
    if state != "ready":
        return {"state": state, "cards": [], "skipped": 0}
    built, skipped = _build(items)
    return {"state": state, "cards": built, "skipped": skipped}


def _shelf_card(item, lane):
    """Card from a real hamLife inbox item, or None if unusable."""
    if not isinstance(item, dict):
        return None
    cid = _clean(item.get("id"), MAX_ID)
    if not cid:
        return None
    brief = item.get("brief")
    if not isinstance(brief, dict):
        brief = {}
    identity = _clean(item.get("digest"), 200)[:HEAD_LEN]
    qual = item.get("qualification")
    qcount = len(qual) if isinstance(qual, (list, tuple)) else 0
    members = item.get("members")
    mcount = len(members) if isinstance(members, (list, tuple)) else 0
    limitations = []
    extra = brief.get("limitations")
    if isinstance(extra, (list, tuple)):
        for entry in extra[:20]:
            text = _clean(entry)
            if text and text not in limitations:
                limitations.append(text)
    if not identity:
        limitations.append("no artifact digest")
    if qcount == 0:
        limitations.append("no qualification evidence")
    card = {"id": cid, "ham": _ham(item.get("repo")), "lane": lane,
            "identity": identity,
            "headline": _clean(brief.get("why")) or _clean(item.get("reason")),
            "receives": _clean(brief.get("receives")),
            "changed": _clean(brief.get("changed")),
            "inspect": _clean(brief.get("inspect")),
            "ask": _clean(brief.get("ask")),
            "recommendation": _clean(brief.get("recommendation")),
            "qualification": qcount, "members": mcount,
            "limitations": limitations}
    if lane == "deferred":
        card["until"] = _clean(item.get("until"))
    if lane == "done":
        merged = item.get("merged")
        card["merged"] = merged if isinstance(merged, bool) else None
        card["at"] = _epoch(item.get("at") if item.get("at") is not None
                            else item.get("decided_at"))
    return card


def _epoch(value):
    """The value if it is a finite int/float epoch (not a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def group_collection(collection_cards):
    """Group collection cards by Ham: [{'ham', 'cards'}]; newest group first; never raises."""
    try:
        if not isinstance(collection_cards, (list, tuple)):
            return []
        groups = {}
        for card in collection_cards:
            if not isinstance(card, dict):
                continue
            ham = card.get("ham")
            ham = ham.strip() if isinstance(ham, str) else ""
            groups.setdefault(ham or "Unknown", []).append(card)

        def when(card):
            return _epoch(card.get("at"))

        def card_key(card):
            t = when(card)
            return (t is None, -(t or 0), str(card.get("id", "")))

        out = []
        for ham, members in groups.items():
            members.sort(key=card_key)
            out.append({"ham": ham, "cards": members})

        def group_key(group):
            times = [t for t in (when(c) for c in group["cards"]) if t is not None]
            return (not times, -max(times) if times else 0, group["ham"])

        out.sort(key=group_key)
        return out
    except Exception:
        return []


def _shelf(lanes, lane, keep=None):
    cards_, skipped = [], 0
    items = lanes.get(lane)
    if not isinstance(items, (list, tuple)):
        return cards_, skipped
    for item in items:
        try:
            if keep is not None and isinstance(item, dict) and not keep(item):
                continue
            card = _shelf_card(item, lane)
        except Exception:
            card = None
        if card is None:
            skipped += 1
        else:
            cards_.append(card)
    cards_.sort(key=lambda c: (c["id"], c["ham"], c["identity"], c["headline"]))
    return cards_, skipped


def shelves(model, age):
    """Showroom shelves from a hamLife inbox.build() model; never raises, no I/O."""
    out = {"state": "unavailable", "arrivals": [], "deferred": [],
           "collection": [], "skipped": 0}
    if not isinstance(model, dict) or model.get("state") != "ok" or age is None:
        return out
    if age > STALE_AFTER_SECONDS:
        out["state"] = "stale"
        return out
    lanes = model.get("lanes")
    if not isinstance(lanes, dict):
        lanes = {}
    arrivals, s1 = _shelf(lanes, "ready_for_acceptance")
    deferred, s2 = _shelf(lanes, "deferred")
    collection, s3 = _shelf(
        lanes, "done",
        lambda i: i.get("verified") is True and i.get("kind") == "capability")
    out.update(state="ready" if arrivals else "empty", arrivals=arrivals,
               deferred=deferred, collection=collection, skipped=s1 + s2 + s3)
    return out


_CHOICES = {"accept": "accept", "return": "reject", "defer": "defer"}
_UNTIL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
MAX_FEEDBACK = 400  # hamlife.decisions.parse: printable, one line, at most 400 characters
OWNER_LANES = ("owner_decision", "ready_for_acceptance")  # hamlife.inbox.OWNER_LANES
MAX_DEFER_SECONDS = 366 * 86400


def _fail(error):
    return {"ok": False, "error": error}


def decision_request(card, choice, feedback="", until="", now=None):
    """Prepare (never sign or run) a `hamlife decide-prepare` request for an owner-lane shelf card.

    Returns {"ok": True, "argv", "identity", "summary"} or {"ok": False, "error"}; never raises.
    `now` is an epoch-seconds argument; without it defer is refused (the clock is never read).
    """
    try:
        if not isinstance(choice, str) or choice not in _CHOICES:
            return _fail("unknown choice: use accept, return or defer")
        if not isinstance(card, dict):
            return _fail("card is not usable")
        cid = _clean(card.get("id"), MAX_ID)
        if not cid:
            return _fail("card has no id")
        if card.get("lane") not in OWNER_LANES:
            return _fail("card is not in an owner lane")
        argv = ["hamlife", "decide-prepare", cid, "--decision", _CHOICES[choice]]
        if choice == "accept":
            text = "Accept %s" % cid
        elif choice == "return":
            if not isinstance(feedback, str):
                return _fail("return needs feedback")
            if len(feedback) > MAX_FEEDBACK * 4:
                return _fail("feedback is too long (max %d characters)" % MAX_FEEDBACK)
            note = " ".join(feedback.split())  # line breaks and runs of spaces become one space (hamLife signs one printable line)
            note = "".join(c for c in note if unicodedata.category(c) not in _BAD_CATEGORIES)
            note = _clean(note, MAX_FEEDBACK + 1)
            if not note:
                return _fail("return needs feedback")
            if len(note) > MAX_FEEDBACK:
                return _fail("feedback is too long (max %d characters)" % MAX_FEEDBACK)
            argv += ["--feedback", note]
            text = "Return %s with feedback" % cid
        else:
            if now is None or isinstance(now, bool) or not isinstance(now, (int, float)):
                return _fail("defer needs the current time")
            if not isinstance(until, str) or not _UNTIL_RE.match(until):
                return _fail("until must look like YYYY-MM-DDTHH:MM:SSZ")
            try:
                when = datetime.strptime(until, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
            except (ValueError, OverflowError, OSError):
                return _fail("until is not a real UTC time")
            if when <= now:
                return _fail("until must be in the future")
            if when - now > MAX_DEFER_SECONDS:
                return _fail("until must be within 366 days")
            argv += ["--until", until]
            text = "Defer %s until %s" % (cid, until)
        identity = card.get("identity")
        if not isinstance(identity, (str, dict)) or not identity:
            identity = cid
        return {"ok": True, "argv": argv, "identity": identity, "summary": text}
    except Exception:
        return _fail("request could not be prepared")


def showroom_state(items, snapshot_age_seconds):
    """'unavailable' (no snapshot), 'stale' (snapshot too old), 'empty' (nothing owner-ready), else 'ready'. Truthful states only; nothing is invented."""
    if items is None or snapshot_age_seconds is None:
        return "unavailable"
    if snapshot_age_seconds > STALE_AFTER_SECONDS:
        return "stale"
    return "ready" if items else "empty"


def _ids(values):
    """Ordered unique string ids; non-strings and repeats are dropped, never raised."""
    if not isinstance(values, (list, tuple)):
        return []
    seen, out = set(), []
    for v in values:
        if isinstance(v, str) and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def ids_where(cards, ham=None, risk=None):
    """Ordered unique card ids matching a Ham name (exact, case-sensitive) and/or a risk class ('A','B','C','unknown').
    'unknown' means no published class. Non-dict cards and non-string ids are skipped; no filters returns []; never raises."""
    try:
        if ham is None and risk is None:
            return []
        if not isinstance(cards, (list, tuple)):
            return []
        out, seen = [], set()
        for c in cards:
            if not isinstance(c, dict):
                continue
            cid = c.get("id")
            if not isinstance(cid, str) or cid in seen:
                continue
            if ham is not None and c.get("ham") != ham:
                continue
            if risk is not None:
                batch = c.get("batch")
                cls = batch.get("class") if isinstance(batch, dict) else None
                cls = cls if cls in ("A", "B", "C") else "unknown"
                if cls != risk:
                    continue
            seen.add(cid)
            out.append(cid)
        return out
    except Exception:
        return []


def matches(card, text):
    """Case-insensitive substring match of text over the card's ham, title, id and why/headline. Empty or whitespace text matches
    every dict card; a non-dict card never matches. Never raises."""
    try:
        if not isinstance(card, dict):
            return False
        needle = text.strip().casefold() if isinstance(text, str) else ""
        if not needle:
            return True
        return any(isinstance(card.get(f), str) and needle in card[f].casefold()
                   for f in ("ham", "title", "id", "why", "headline"))
    except Exception:
        return False


HOLD_MODES = ("all", "eligible", "held")


def matches_hold(card, mode):
    """Hold-status filter. mode is 'all', 'eligible' or 'held'; an unknown mode is 'all'. A non-dict card never matches. For a dict
    card 'eligible' is batchdesk.eligible and 'held' is its negation (holds non-empty or not batchable). Never raises."""
    try:
        if not isinstance(card, dict):
            return False
        if mode == "eligible":
            return bool(batchdesk.eligible(card))
        if mode == "held":
            return not batchdesk.eligible(card)
        return True
    except Exception:
        return False


def risk_of(card):
    """The card's risk class: batch['class'] when it is 'A', 'B' or 'C', else 'unknown'. Non-dict cards are 'unknown'. Never raises."""
    try:
        batch = card.get("batch") if isinstance(card, dict) else None
        cls = batch.get("class") if isinstance(batch, dict) else None
        return cls if cls in ("A", "B", "C") else "unknown"
    except Exception:
        return "unknown"


def filter_risk(cards, risk):
    """A new list of the cards of one risk class ('A','B','C','unknown'), in input order. risk None returns every card. Only dict
    cards can match a class. A non-list input returns []. Never mutates its input, never raises."""
    try:
        if not isinstance(cards, list):
            return []
        if risk is None:
            return list(cards)
        return [c for c in cards if isinstance(c, dict) and risk_of(c) == risk]
    except Exception:
        return []


SORT_MODES = ("newest", "ham", "risk", "eligible")


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def _sort_key(card, mode):
    cid = card.get("id")
    cid = cid if isinstance(cid, str) else ""
    if mode == "newest":
        at = _num(card.get("presented_at"))
        return (at is None, -(at or 0), cid)
    if mode == "ham":
        ham = card.get("ham")
        return (not isinstance(ham, str), ham if isinstance(ham, str) else "", cid)
    if mode == "risk":
        batch = card.get("batch")
        cls = batch.get("class") if isinstance(batch, dict) else None
        return ("A", "B", "C").index(cls) if cls in ("A", "B", "C") else 3, cid
    try:
        ok = bool(batchdesk.eligible(card))
    except Exception:
        ok = False
    return (not ok, cid)


def sort_cards(cards, mode):
    """A new list of the cards in a display order: 'newest' (presented_at descending, then id), 'ham' (ham name, then id), 'risk'
    (batch class A, B, C, unknown, then id) or 'eligible' (eligible first, then id). Stable; non-dict cards go last. An unknown
    mode returns the cards in their given order; a non-list input returns []. Never mutates its input, never raises."""
    try:
        if not isinstance(cards, list):
            return []
        if mode not in SORT_MODES:
            return list(cards)
        dicts = [c for c in cards if isinstance(c, dict)]
        rest = [c for c in cards if not isinstance(c, dict)]
        return sorted(dicts, key=lambda c: _sort_key(c, mode)) + rest
    except Exception:
        return list(cards) if isinstance(cards, list) else []


def recommended_ids(cards):
    """Ordered unique ids of cards that are eligible (batchdesk.eligible), whose qualification review verdict is exactly 'fit'
    and whose qualification ci is truthy. Non-dict cards, missing qualification/review and non-string ids are skipped; never raises."""
    try:
        if not isinstance(cards, (list, tuple)):
            return []
        out, seen = [], set()
        for c in cards:
            try:
                if not isinstance(c, dict):
                    continue
                cid = c.get("id")
                if not isinstance(cid, str) or cid in seen:
                    continue
                q = c.get("qualification")
                review = q.get("review") if isinstance(q, dict) else None
                if not isinstance(review, dict) or review.get("verdict") != "fit" or not q.get("ci"):
                    continue
                if not batchdesk.eligible(c):
                    continue
            except Exception:
                continue
            seen.add(cid)
            out.append(cid)
        return out
    except Exception:
        return []


def select(card_ids, current, key, page=5):
    """Id selected after `key` on the ordered visible shelf; clamps at the ends, never wraps."""
    ids = _ids(card_ids)
    if not ids:
        return None
    if not isinstance(current, str) or current not in ids:
        return ids[0]
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        page = 5
    i, last = ids.index(current), len(ids) - 1
    if key in ("down", "j"):
        i += 1
    elif key in ("up", "k"):
        i -= 1
    elif key in ("home", "g"):
        i = 0
    elif key in ("end", "G"):
        i = last
    elif key == "pagedown":
        i += page
    elif key == "pageup":
        i -= page
    return ids[max(0, min(last, i))]


def queue(ticked_ids, arrival_cards):
    """Ticked ids present in owner-lane arrival cards, in shelf (card) order. Pure; builds no argv."""
    try:
        ticked = set(_ids(ticked_ids))
        if not ticked or not isinstance(arrival_cards, (list, tuple)):
            return []
        out = []
        for c in arrival_cards:
            if not isinstance(c, dict):
                continue
            cid = c.get("id")
            if (isinstance(cid, str) and cid in ticked and cid not in out
                    and c.get("lane") in OWNER_LANES):
                out.append(cid)
        return out
    except Exception:
        return []


def next_in_queue(queue_ids, done_ids, current):
    """First not-done id after current, else first not-done before it, else None."""
    try:
        q = _ids(queue_ids)
        done = set(_ids(done_ids))
        todo = [i for i in q if i not in done]
        if not todo:
            return None
        if isinstance(current, str) and current in q:
            p = q.index(current)
            for cid in q[p + 1:]:
                if cid not in done:
                    return cid
            for cid in q[:p]:
                if cid not in done:
                    return cid
            return None
        return todo[0]
    except Exception:
        return None


def advance(queue_ids, done_ids, current, outcome):
    """Step the queue. Only 'recorded'/'deferred' complete current; anything else retries it."""
    try:
        done = _ids(done_ids)
        if outcome in ("recorded", "deferred") and isinstance(current, str):
            if current not in done:
                done.append(current)
            return {"next": next_in_queue(queue_ids, done, current), "done": done}
        if isinstance(current, str) and current in _ids(queue_ids) and current not in done:
            return {"next": current, "done": done}
        return {"next": next_in_queue(queue_ids, done, current), "done": done}
    except Exception:
        return {"next": None, "done": []}


def queue_progress(queue_ids, done_ids, current):
    """Where the successive queue stands. Only ids in the queue count as decided; never raises."""
    try:
        q = _ids(queue_ids)
        total = len(q)
        done = set(_ids(done_ids))
        decided = sum(1 for i in q if i in done)
        remaining = total - decided
        position = q.index(current) + 1 if isinstance(current, str) and current in q else None
        if total == 0:
            line = ""
        elif remaining == 0:
            line = "All %d decided" % total
        elif position is None:
            line = "%d items - %d decided, %d remaining" % (total, decided, remaining)
        else:
            line = "Item %d of %d - %d decided, %d remaining" % (position, total, decided, remaining)
        return {"position": position, "total": total, "decided": decided, "remaining": remaining, "line": line}
    except Exception:
        return {"position": None, "total": 0, "decided": 0, "remaining": 0, "line": ""}


def queue_wrapup(results, total):
    """Plain ASCII tally of a finished queue from (choice, settled_ok) pairs; states only what was recorded. Never raises."""
    try:
        if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
            return ""
        counts = {"accept": 0, "return": 0, "defer": 0, "unsigned": 0}
        if isinstance(results, (list, tuple)):
            for entry in results:
                if not isinstance(entry, (tuple, list)) or len(entry) != 2:
                    continue
                choice, ok = entry
                if not isinstance(choice, str) or choice not in ("accept", "return", "defer"):
                    continue
                if ok is True:
                    counts[choice] += 1
                else:
                    counts["unsigned"] += 1
        names = (("accept", "accepted"), ("return", "returned"), ("defer", "deferred"), ("unsigned", "not recorded"))
        parts = ["%d %s" % (counts[k], label) for k, label in names if counts[k]]
        if not parts:
            parts = ["0 recorded"]
        return "Queue finished: %s of %d" % (", ".join(parts), total)
    except Exception:
        return ""


def reselect(old_ids, new_ids, current):
    """Selection after a refresh: keep current if present, else the next survivor, else the nearest earlier survivor, else the first, else None."""
    old, new = _ids(old_ids), _ids(new_ids)
    if not new:
        return None
    if not isinstance(current, str):
        return new[0]
    if current in new:
        return current
    if current in old:
        i = old.index(current)
        alive = set(new)
        for cid in old[i + 1:]:
            if cid in alive:
                return cid
        for cid in reversed(old[:i]):
            if cid in alive:
                return cid
    return new[0]
