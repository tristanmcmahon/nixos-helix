"""The summary desk's batch selection (charter C15): which ticked arrivals may join ONE batch signature, and a running summary.

Pure and stdlib-only: nothing here signs, writes or runs anything, and a tick is only window state. hamLife publishes each ready
item's batch class and whether it can join a batch (``item.batch`` in ``hamlife inbox --json``), and whether batch acceptance is
active (``inbox.batch_acceptance``). A card joins a batch only when hamLife says ``batchable`` AND hamBay's own pre-filter passes
(a FIT review, CI recorded at its head, one reviewed head, the head hamLife names); neither gate replaces the other, because
``batchable: true`` is not a claim that CI passed or that the PR is mergeable. hamLife's ``batch-prepare`` still re-derives and
enforces everything. With an older hamLife that publishes neither, the desk falls back to its own pre-filter (class E from the repository,
a FIT review and CI) and says so: class D is then known only when hamLife prepares the batch.

A member's ``selection`` is how the owner ticked it. It is ``individual`` only when the owner clicked that card's own checkbox AND
opened its evidence (detail) view in this session; anything else, Select all included, is ``bulk`` (owner decision on hamBay#58).
hamLife refuses a class C member unless it is ``individual`` (owner decision M3).
"""
from __future__ import annotations

import re

MAX_BATCH = 25                                   # hamlife.batch.MAX_BATCH
BATCH_LANE = "ready_for_acceptance"
NEVER_BATCHED = ("hamlife", "nixos-helix")       # class E: hamlife.batch.classify
ITEM = re.compile(r"[A-Za-z0-9#/_.:-]{1,64}")    # hamlife.batch._ITEM
HEX64 = re.compile(r"[0-9a-f]{64}")
HEX40 = re.compile(r"[0-9a-f]{40}")
NOTHING = "Nothing ticked. A tick never signs."
INACTIVE = "batch acceptance is not active: the published pin does not name the batch namespace (scripts/batch-activate.py)"
NO_FACTS = ("hamLife did not publish batch classes (an older hamLife): class D is known only when hamLife prepares the batch.")


def not_batchable(card):
    """None when ``card`` may join a batch, else the plain reason it must be decided on its own."""
    if not isinstance(card, dict):
        return "it is not a usable card"
    if card.get("lane") != BATCH_LANE:
        return "it asks for a decision of its own, not an acceptance"
    cid = card.get("id")
    if not isinstance(cid, str) or not ITEM.fullmatch(cid) or cid.startswith("-"):
        return "its id cannot be named in a batch"
    ident = card.get("identity") if isinstance(card.get("identity"), dict) else {}
    if not (isinstance(ident.get("digest"), str) and HEX64.fullmatch(ident["digest"])):
        return "it has no bundle digest to bind"
    repo = ident.get("repo")
    if not (isinstance(repo, str) and isinstance(ident.get("pr"), int) and isinstance(ident.get("head"), str) and HEX40.fullmatch(ident["head"])):
        return "it names no reviewed head to merge"
    if repo.split("/")[-1].lower() in NEVER_BATCHED:
        return "class E (%s) is always decided on its own" % repo.split("/")[-1]
    # BOTH gates, always: hamLife's classification, and hamBay's own pre-filter. Neither replaces the other. hamLife's
    # ``batchable: true`` is not a claim that CI passed or that the PR is mergeable (hamLife docs/batch-json.md).
    facts = card.get("batch") if isinstance(card.get("batch"), dict) else None
    if facts is not None:
        if facts.get("batchable") is not True:
            return facts.get("why") or "hamLife says it cannot join a batch (class %s)" % (facts.get("class") or "unknown")
        member = facts.get("member")
        if isinstance(member, dict) and (member.get("repo"), member.get("pr"), member.get("head")) != (repo, ident["pr"], ident["head"]):
            return "hamLife and hamBay see different reviewed heads for it; refresh"
    q = card.get("qualification") if isinstance(card.get("qualification"), dict) else {}
    review = q.get("review") if isinstance(q.get("review"), dict) else {}
    if review.get("verdict") != "fit":
        return "hamBay cannot confirm a FIT independent review"
    ci = q.get("ci")
    if not ci:
        return "hamBay cannot confirm passing CI at its head"
    ci_head = ci.get("head") if isinstance(ci, dict) else None       # the ci: ref records a prefix of the head (12 hex)
    if isinstance(ci_head, str) and not (len(ci_head) >= 7 and ident["head"].startswith(ci_head)):
        return "hamBay's recorded CI is for another head"
    return None


def needs_individual(card):
    """True when hamLife says the item is class C: it must be opened and ticked on its own, never by Select all."""
    facts = card.get("batch") if isinstance(card, dict) and isinstance(card.get("batch"), dict) else None
    return bool(facts and facts.get("needs_individual"))


def class_text(card):
    """The card's batch class as shown on the desk."""
    facts = card.get("batch") if isinstance(card, dict) and isinstance(card.get("batch"), dict) else None
    if facts is None:
        return "Batch class not published"
    cls = facts.get("class") or "unknown"
    return "Batch class %s%s" % (cls, " (open and tick on its own)" if facts.get("needs_individual") else "")


def inactive_text(acceptance):
    """hamLife's words when batch acceptance is not active, else None (also None when hamLife did not say)."""
    if isinstance(acceptance, dict) and acceptance.get("active") is not True:
        return "Batch acceptance is not active (allow-list %s): %s. Ticks still work for one-at-a-time review." % (
            acceptance.get("state") or "unknown", INACTIVE)
    return None


def _ham(card):
    ham = card.get("ham") if isinstance(card, dict) else None
    ham = " ".join(ham.split()) if isinstance(ham, str) else ""
    return ham.encode("ascii", "replace").decode("ascii") or "Unknown"


def _title(card):
    t = card.get("title") if isinstance(card, dict) else None
    t = " ".join(t.split()) if isinstance(t, str) and t.strip() else str((card or {}).get("id") if isinstance(card, dict) else "?")
    t = t.encode("ascii", "replace").decode("ascii")
    return t if len(t) <= 40 else t[:39] + "~"


def selection(cards, ticks, acceptance=None):
    """{'members': [(item, digest, how)], 'blocked': [(item, reason)], 'error': str | None} for the ticked cards, in card order.

    ``ticks`` maps item id to ``individual`` or ``bulk``. Unknown ids are ignored; a card listed twice counts once. A class C item
    ticked in bulk is blocked here, before hamLife would refuse it. ``acceptance`` is ``inbox.batch_acceptance``, cleaned."""
    members, blocked, seen = [], [], set()
    ticks = ticks if isinstance(ticks, dict) else {}
    for card in cards if isinstance(cards, (list, tuple)) else ():
        cid = card.get("id") if isinstance(card, dict) else None
        if not isinstance(cid, str) or cid not in ticks or cid in seen:
            continue
        seen.add(cid)
        why = not_batchable(card)
        if why is not None:
            blocked.append((cid, why))
        elif ticks[cid] == "bulk" and needs_individual(card):
            blocked.append((cid, "class C: open its detail and tick it on its own"))
        elif ticks[cid] in ("individual", "bulk"):
            members.append((cid, card["identity"]["digest"], ticks[cid]))
        else:
            blocked.append((cid, "how it was ticked is unknown"))
    error = None
    if blocked:
        error = "%s cannot join a batch (%s). Untick %s to sign a batch, or review %s on its own." % (
            blocked[0][0], blocked[0][1], "it" if len(blocked) == 1 else "these %d" % len(blocked), "it" if len(blocked) == 1 else "each")
    elif len(members) > MAX_BATCH:
        error = "%d ticked: a batch holds at most %d." % (len(members), MAX_BATCH)
    if error is None and members and inactive_text(acceptance):
        error = inactive_text(acceptance)
    return {"members": members, "blocked": blocked, "error": error}


def summary_line(cards, ticks, acceptance=None):
    """One plain-ASCII line saying exactly what the ticked arrivals would put in front of the owner. Never raises."""
    try:
        sel = selection(cards, ticks, acceptance)
        if not sel["members"] and not sel["blocked"]:
            return NOTHING
        by_id = {c.get("id"): c for c in cards if isinstance(c, dict)}
        ticked = [by_id.get(i) for i in (ticks or {}) if i in by_id]
        note = "" if acceptance is not None and all(isinstance(c.get("batch"), dict) for c in ticked) else " " + NO_FACTS
        if sel["error"]:
            return "%d ticked. %s%s A tick never signs." % (len(sel["members"]) + len(sel["blocked"]), sel["error"], note)
        per_ham = {}
        for cid, _, _ in sel["members"]:
            per_ham[_ham(by_id.get(cid))] = per_ham.get(_ham(by_id.get(cid)), 0) + 1
        n = len(sel["members"])
        bulk = [_title(by_id.get(cid)) for cid, _, how in sel["members"] if how == "bulk"]
        if bulk:
            named = ", ".join(bulk[:4]) + (" and %d more" % (len(bulk) - 4) if len(bulk) > 4 else "")
            how = ("%d individual, %d bulk (not opened and ticked on its own this session): %s. hamLife refuses a class C change "
                   "ticked in bulk." % (n - len(bulk), len(bulk), named))
        else:
            how = "All %d individual (opened and ticked on its own)." % n
        return ("Batch of %d: %s. %s One signature would accept exactly these at their shown heads; hamLife refuses class D or E.%s "
                "A tick never signs." % (n, ", ".join("%s %d" % (h, per_ham[h]) for h in sorted(per_ham)), how, note))
    except Exception:  # noqa: BLE001 - a summary line must never break the desk
        return NOTHING
