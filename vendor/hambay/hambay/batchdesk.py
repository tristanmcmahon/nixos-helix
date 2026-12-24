"""The summary desk's batch selection (charter C15): which ticked arrivals may join ONE batch signature, and a running summary.

Pure and stdlib-only: nothing here signs, writes or runs anything, and a tick is only window state. hamLife publishes each ready
item's batch class and whether it can join a batch (``item.batch`` in ``hamlife inbox --json``), and whether batch acceptance is
active (``inbox.batch_acceptance``). A card joins a batch only when hamLife says ``batchable`` AND hamBay's own pre-filter passes
(a FIT review, CI recorded at its head, one reviewed head, the head hamLife names); neither gate replaces the other, because
``batchable: true`` is not a claim that CI passed or that the PR is mergeable. hamLife's ``batch-prepare`` still re-derives and
enforces everything. With an older hamLife that publishes neither, the desk falls back to its own pre-filter (class E from the repository,
a FIT review and CI) and says so: class D is then known only when hamLife prepares the batch.

Commissioning (owner direction after the first session, 2026-12-24): the default selection, and Select all, take only items that are
batchable by both gates AND verified for their reviewed head AND mergeable (hamLife's ``verification`` and ``mergeable``). Anything
else is a hold: shown with its reason, excluded by default, and tickable deliberately. With an older hamLife that publishes no
verification, every item is held. A tick is only window state. The class C individual consent is NOT a tick: it is the "I confirm
this item individually" checkbox on the batch review screen, and only a confirmed class C member reaches ``batch-prepare`` as
``ITEM=individual`` (owner decision M3). Items are named everywhere as "hamTunes #49 — <title>", the title being the source issue's.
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


def label(card):
    """The exact name and pull request, "hamTunes #49": hamLife's ``display.label``, else the Ham and the PR number."""
    d = card.get("display") if isinstance(card, dict) and isinstance(card.get("display"), dict) else {}
    if d.get("label"):
        return d["label"]
    ident = card.get("identity") if isinstance(card, dict) and isinstance(card.get("identity"), dict) else {}
    repo = ident.get("repo").split("/")[-1] if isinstance(ident.get("repo"), str) else _ham(card)
    return "%s #%d" % (repo, ident["pr"]) if isinstance(ident.get("pr"), int) else str((card or {}).get("id") or "?")


def title(card):
    """hamLife's ``display.title`` (the source issue's title; factory PR titles are generic), else the card's own title."""
    d = card.get("display") if isinstance(card, dict) and isinstance(card.get("display"), dict) else {}
    t = d.get("title") or (card.get("title") if isinstance(card, dict) else None) or ""
    return " ".join(str(t).split())


def name(card):
    """"hamTunes #49 — <title>", the one way an item is named everywhere."""
    t = title(card)
    return "%s — %s" % (label(card), t) if t else label(card)


def batch_class(card):
    facts = card.get("batch") if isinstance(card, dict) and isinstance(card.get("batch"), dict) else None
    return facts.get("class") if facts else None


def needs_consent(card):
    """True unless hamLife says the item is class A or B. Class C needs the owner's individual confirmation (owner decision M3);
    an unknown class (an older hamLife) is treated the same way, the restrictive reading."""
    return batch_class(card) not in ("A", "B")


def holds(card):
    """Why the item is held out of the default selection: verification not proven for its reviewed head now, or GitHub not
    reporting it mergeable. Empty when it is verified and mergeable. A held item may still be ticked deliberately."""
    out = []
    v = card.get("verification") if isinstance(card, dict) and isinstance(card.get("verification"), dict) else None
    if v is None:
        out.append("verification unknown: hamLife did not publish a current result")
    elif not v.get("current"):
        out.append("verification is for another head")
    elif not v.get("verified"):
        out.append("not verified: %s" % (v.get("line") or v.get("outcome") or "unknown"))
    m = card.get("mergeable") if isinstance(card, dict) and isinstance(card.get("mergeable"), dict) else None
    if m is None or m.get("value") is None:
        out.append("mergeability not observed yet")
    elif m.get("value") is False:
        out.append("GitHub reports it not mergeable")
    return out


def eligible(card):
    """The default selection: batchable by both gates, verified for its reviewed head, and mergeable."""
    return not_batchable(card) is None and not holds(card)


def class_text(card):
    cls = batch_class(card)
    if not isinstance(card, dict) or not isinstance(card.get("batch"), dict):
        return "Class not published (needs your individual confirmation)"
    if cls == "C":
        return "Class C (needs your individual confirmation)"
    return "Class %s" % (cls or "unknown")


def verification_text(card):
    v = card.get("verification") if isinstance(card, dict) and isinstance(card.get("verification"), dict) else None
    if v is None:
        return "Verification unknown"
    c = v.get("counts")
    counts = (" (%d ran, %d passed, %d failed, %d skipped)" % tuple(c.get(k, 0) for k in ("ran", "passed", "failed", "skipped"))
              if isinstance(c, dict) else "")
    line = v.get("line") or ("Verified" if v.get("verified") else "Not verified (%s)" % v.get("outcome"))
    return line + counts + ("" if v.get("current") else " [record is for another head]")


def mergeable_text(card):
    m = card.get("mergeable") if isinstance(card, dict) and isinstance(card.get("mergeable"), dict) else None
    value = m.get("value") if m else None
    return {True: "Mergeable", False: "Not mergeable", None: "Mergeability not observed"}[value]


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


def _ids(ticked):
    if isinstance(ticked, dict):
        return set(ticked)
    return {t for t in ticked if isinstance(t, str)} if isinstance(ticked, (list, tuple, set, frozenset)) else set()


def selection(cards, ticked, acceptance=None):
    """What the ticked cards would put on the review screen, in desk order:
    {'members': [(item, digest)], 'blocked': [(item, reason)], 'held': [(item, reason)], 'consent': [item], 'error': str | None}.

    A card that cannot join a batch blocks the batch and is named (never dropped silently). A held card ticked deliberately joins,
    with its reason listed. ``consent`` lists the members that need the owner's individual confirmation on the review screen."""
    ids, members, blocked, held, consent, seen = _ids(ticked), [], [], [], [], set()
    for card in cards if isinstance(cards, (list, tuple)) else ():
        cid = card.get("id") if isinstance(card, dict) else None
        if not isinstance(cid, str) or cid not in ids or cid in seen:
            continue
        seen.add(cid)
        why = not_batchable(card)
        if why is not None:
            blocked.append((cid, why))
            continue
        members.append((cid, card["identity"]["digest"]))
        if holds(card):
            held.append((cid, "; ".join(holds(card))))
        if needs_consent(card):
            consent.append(cid)
    by_id = {c.get("id"): c for c in cards if isinstance(c, dict)} if isinstance(cards, (list, tuple)) else {}
    error = None
    if blocked:
        error = "%s cannot join a batch: %s. Untick %s to review a batch." % (
            name(by_id.get(blocked[0][0])), blocked[0][1], "it" if len(blocked) == 1 else "these %d" % len(blocked))
    elif len(members) > MAX_BATCH:
        error = "%d ticked: a batch holds at most %d." % (len(members), MAX_BATCH)
    elif not members:
        error = "Tick at least one eligible item."
    if error is None and inactive_text(acceptance):
        error = inactive_text(acceptance)
    return {"members": members, "blocked": blocked, "held": held, "consent": consent, "error": error}


def prepare_members(cards, members, confirmed):
    """[(item, digest, how)] for ``batch-prepare``: ``individual`` exactly for the members the owner confirmed individually on the
    review screen, ``bulk`` for class A or B. Raises ValueError naming any member that needs a confirmation it does not have."""
    by_id = {c.get("id"): c for c in cards if isinstance(c, dict)}
    out, missing = [], []
    for cid, digest in members:
        if needs_consent(by_id.get(cid)):
            if cid not in confirmed:
                missing.append(cid)
                continue
            out.append((cid, digest, "individual"))
        else:
            out.append((cid, digest, "bulk"))
    if missing:
        raise ValueError("confirm each class C item individually first: %s" % ", ".join(name(by_id.get(m)) for m in missing))
    return out


def summary_line(cards, ticked, acceptance=None):
    """One line saying exactly what the ticked arrivals would put in front of the owner. Never raises."""
    try:
        sel = selection(cards, ticked, acceptance)
        if not sel["members"] and not sel["blocked"]:
            return NOTHING
        by_id = {c.get("id"): c for c in cards if isinstance(c, dict)}
        ticked_cards = [by_id[i] for i in _ids(ticked) if i in by_id]
        note = "" if acceptance is not None and all(isinstance(c.get("batch"), dict) for c in ticked_cards) else " " + NO_FACTS
        if sel["error"] and sel["blocked"]:
            return "%d ticked. %s%s A tick never signs." % (len(sel["members"]) + len(sel["blocked"]), sel["error"], note)
        per_ham = {}
        for cid, _ in sel["members"]:
            per_ham[_ham(by_id.get(cid))] = per_ham.get(_ham(by_id.get(cid)), 0) + 1
        parts = ["Batch of %d: %s." % (len(sel["members"]), ", ".join("%s %d" % (h, per_ham[h]) for h in sorted(per_ham)))]
        if sel["consent"]:
            parts.append("%d to confirm individually on the review screen (class C)." % len(sel["consent"]))
        if sel["held"]:
            parts.append("%d held, ticked deliberately: %s." % (len(sel["held"]), "; ".join(
                "%s (%s)" % (label(by_id.get(i)), why) for i, why in sel["held"][:3]) + (" and more" if len(sel["held"]) > 3 else "")))
        if sel["error"]:
            parts.append(sel["error"])
        return " ".join(parts) + note + " A tick never signs."
    except Exception:  # noqa: BLE001 - a summary line must never break the desk
        return NOTHING
