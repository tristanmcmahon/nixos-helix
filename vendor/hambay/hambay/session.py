"""The owner's concise session (Operation Sovereign W4, management by exception): five sections and the minutes they need, at a glance.

Pure and stdlib-only: nothing here signs, writes or runs anything. It reads hamLife's ``hamlife session --json`` document
(``hamlife-session/1``, hamLife docs/management-by-exception.md section 5) when the pilot publishes it, and otherwise derives the
same five sections from ``hamlife inbox --json`` alone (an older hamLife), saying so:

1. **Handled automatically**: delegated acceptances (always marked DELEGATED, never as your signature) and integration merges, last 24 h.
2. **One batch signature**: ready items hamLife classes A or B (bulk: no per-item tick).
3. **Worth examining personally**: class C items. They join the SAME single signature, each with its own "I confirm this item
   individually" tick on the batch review screen (batchdesk.needs_consent; the ceremony is unchanged).
4. **Decisions needing judgement**: the owner-decision lane, and ready items of class D or E (decided on their own).
5. **Exceptional failures**: merge escalations and ready items that cannot join a batch for another reason, each with ONE recommendation.

The minutes are hamLife's derived estimate when published, otherwise the same fixed per-item costs computed here (``MINUTES``).
"""
from __future__ import annotations

SCHEMA = "hamlife-session/1"
SECTIONS = ("automatic", "batch", "examine", "decisions", "failures")
TITLES = {"automatic": "Handled automatically", "batch": "One batch signature", "examine": "Worth examining personally",
          "decisions": "Decisions needing judgement", "failures": "Exceptional failures"}
MINUTES = {"batch_ceremony": 3.0, "batch_member": 0.25, "examine": 2.0, "decision": 5.0, "failure": 3.0}     # = hamlife.session.MINUTES
ESCALATION_HINT = (
    ("still behind", "Update the branch once on GitHub and merge it by hand when CI passes (hamLife#853), or return it for work."),
    ("hosted gate failed", "CI failed after an automatic update: open the failing check, or return it for a fresh attempt."),
    ("conflict", "Return it for work: it no longer merges cleanly with main."),
)
NOT_BATCHABLE_HINT = (
    ("the independent review is not fit", "Return it for work: the reviewer did not find it FIT at this head."),
    ("a single decision is already prepared", "Sign or discard the single decision already prepared for it, then refresh."),
    ("GitHub does not report the PR mergeable", "Return it for work: it conflicts with main."),
    ("the PR is not open at its signed head", "Wait for CI on its head, or return it for work."),
)
FALLBACK_NOTE = {
    "missing": "This pilot has no hamlife session command yet (older hamLife): sections derived from the inbox; nothing handled automatically is listed.",
    "failed": "hamlife session did not answer (%s): sections derived from the inbox; nothing handled automatically is listed.",
}


def _hint(table, text, default):
    for key, hint in table:
        if key in str(text or ""):
            return hint
    return default


def _label(card):
    d = card.get("display") if isinstance(card.get("display"), dict) else {}
    if d.get("label"):
        return d["label"]
    ident = card.get("identity") if isinstance(card.get("identity"), dict) else {}
    repo = ident.get("repo")
    if isinstance(repo, str) and isinstance(ident.get("pr"), int):
        return "%s #%d" % (repo.split("/")[-1], ident["pr"])
    return str(card.get("id") or "?")


def _minutes(counts):
    batch = (MINUTES["batch_ceremony"] + MINUTES["batch_member"] * counts["batch"]) if counts["batch"] or counts["examine"] else 0.0
    m = {"batch": batch, "examine": MINUTES["examine"] * counts["examine"], "decisions": MINUTES["decision"] * counts["decisions"],
         "failures": MINUTES["failure"] * counts["failures"]}
    m["total"] = round(sum(m.values()), 1)
    m["basis"] = "derived estimate (hamBay): %s min per batch ceremony, %s per bulk member, %s per examined item, %s per decision, %s per failure" % (
        MINUTES["batch_ceremony"], MINUTES["batch_member"], MINUTES["examine"], MINUTES["decision"], MINUTES["failure"])
    return m


def from_inbox(export, cards):
    """The five sections from ``hamlife inbox --json`` and hamBay's cards alone (an older hamLife)."""
    out = {k: [] for k in SECTIONS}
    for card in cards if isinstance(cards, (list, tuple)) else ():
        if not isinstance(card, dict):
            continue
        row = {"id": card.get("id"), "label": _label(card)}
        if card.get("lane") == "owner_decision":
            out["decisions"].append(dict(row, kind=card.get("reason") or "decision", reason=card.get("why") or card.get("reason")))
            continue
        facts = card.get("batch") if isinstance(card.get("batch"), dict) else {}
        cls = facts.get("class")
        row.update({"class": cls, "owner_class": facts.get("owner_class"), "mode": facts.get("mode")})
        if facts.get("batchable") is True and cls in ("A", "B"):
            out["batch"].append(dict(row, selection="bulk"))
        elif facts.get("batchable") is True and cls == "C":
            out["examine"].append(dict(row, selection="individual"))
        elif cls in ("D", "E"):
            out["decisions"].append(dict(row, kind="individual acceptance", reason=facts.get("why")))
        else:
            why = facts.get("why") or "hamLife did not publish a batch class"
            out["failures"].append(dict(row, kind="not batchable", reason=why,
                                        recommendation=_hint(NOT_BATCHABLE_HINT, why, "Inspect it and decide it on its own.")))
    for e in (export or {}).get("merge_escalations") or ():
        if isinstance(e, dict) and isinstance(e.get("repo"), str) and isinstance(e.get("pr"), int):
            out["failures"].append({"id": "%s#%d" % (e["repo"], e["pr"]), "label": "%s #%d" % (e["repo"].split("/")[-1], e["pr"]),
                                    "kind": "merge escalation", "reason": e.get("reason"),
                                    "recommendation": _hint(ESCALATION_HINT, e.get("reason"), "Inspect the pull request; merge by hand only at the reviewed change, or return it for work.")})
    return out


def build(export, cards, doc=None, why=None):
    """{"source", "note", "sections", "counts", "minutes", "policy", "headline"}. ``doc`` is hamLife's session document or None; ``why`` is
    the reader's reason when there is none ("missing", or what failed), so the note says what actually happened (review N2)."""
    if isinstance(doc, dict) and doc.get("schema") == SCHEMA and isinstance(doc.get("sections"), dict):
        sections = {k: [r for r in doc["sections"].get(k) or () if isinstance(r, dict)] for k in SECTIONS}
        counts = {k: len(v) for k, v in sections.items()}
        minutes = doc.get("minutes") if isinstance(doc.get("minutes"), dict) and isinstance(doc["minutes"].get("total"), (int, float)) else _minutes(counts)
        source, note, policy = SCHEMA, None, doc.get("policy") if isinstance(doc.get("policy"), dict) else {}
    else:
        sections = from_inbox(export, cards)
        counts = {k: len(v) for k, v in sections.items()}
        note = FALLBACK_NOTE["missing"] if why in (None, "missing") else FALLBACK_NOTE["failed"] % " ".join(str(why).split())[:120]
        minutes, source, policy = _minutes(counts), "inbox", {}
    return {"source": source, "note": note, "sections": sections, "counts": counts, "minutes": minutes, "policy": policy,
            "headline": headline(counts, minutes)}


def headline(counts, minutes):
    """"About 12 minutes: one signature for 6 items (2 to examine), 1 decision, 2 failures." or "Nothing needs you now.\""""
    if not any(counts.get(k) for k in ("batch", "examine", "decisions", "failures")):
        auto = counts.get("automatic") or 0
        return "Nothing needs you now." + (" %d handled automatically in the last 24 hours." % auto if auto else "")
    parts = []
    if counts.get("batch") or counts.get("examine"):
        n = counts.get("batch", 0) + counts.get("examine", 0)
        parts.append("one signature for %d item%s%s" % (n, "" if n == 1 else "s",
                                                        " (%d to examine)" % counts["examine"] if counts.get("examine") else ""))
    for key, word in (("decisions", "decision"), ("failures", "failure")):
        if counts.get(key):
            parts.append("%d %s%s" % (counts[key], word, "" if counts[key] == 1 else "s"))
    total = minutes.get("total") or 0
    return "About %s minute%s (estimate): %s." % (_num(total), "" if total == 1 else "s", ", ".join(parts))


def _num(x):
    return ("%d" % x) if float(x).is_integer() else ("%.1f" % x)


def lines(view, limit=6):
    """Plain lines for the session panel: the headline, then each section's title and up to ``limit`` rows."""
    out = [view["headline"]]
    if view.get("note"):
        out.append(view["note"])
    pol = view.get("policy") or {}
    if view["source"] == SCHEMA:
        out.append("Policy: %s" % (pol.get("why") or ("management by exception active" if pol.get("active") else "batch-class-v1")))
    for key in SECTIONS:
        rows = view["sections"][key]
        out.append("%s: %d" % (TITLES[key], len(rows)))
        for r in rows[:limit]:
            detail = r.get("recommendation") or r.get("text") or r.get("reason") or (
                "class %s%s" % (r.get("class") or "?", (", owner class %s %s" % (r["owner_class"], r.get("owner_class_name") or "")) if r.get("owner_class") else ""))
            out.append("  %s: %s" % (r.get("label") or r.get("id") or "%s #%s" % (str(r.get("repo", "")).split("/")[-1], r.get("pr")), " ".join(str(detail).split())))
        if len(rows) > limit:
            out.append("  and %d more" % (len(rows) - limit))
    return out


NEEDS_YOU = ("failures", "decisions")


def _lane_ids(export):
    lanes = ((export or {}).get("inbox") or {}).get("lanes") if isinstance(export, dict) else None
    ids = set()
    for items in (lanes or {}).values() if isinstance(lanes, dict) else ():
        for it in items if isinstance(items, list) else ():
            if isinstance(it, dict) and isinstance(it.get("id"), str):
                ids.add(it["id"])
    return ids


def attention(view, export=None, limit=4):
    """What the session still asks of the owner when the bay has no new arrivals, or None.

    An empty arrivals lane is not an empty session: a merge escalation lives only in the session document, and the "all decided"
    plate must not hide it. Only failures and decisions count, and only rows the inbox does not already hold in any lane: batch and
    examine rows (and ready or owner-decision rows) are arrivals, so with no arrivals they can only be a session document that lags
    the inbox, e.g. just after the owner signed them (review B1). Returns {"head", "body", "rows"}; pure."""
    if not isinstance(view, dict) or not isinstance(view.get("sections"), dict):
        return None
    known = _lane_ids(export)
    rows, counts = [], {}
    for key in NEEDS_YOU:
        for r in view["sections"].get(key) or ():
            if not isinstance(r, dict) or r.get("id") in known:
                continue
            name = r.get("label") or r.get("id") or "%s #%s" % (str(r.get("repo", "")).split("/")[-1], r.get("pr"))
            detail = r.get("recommendation") or r.get("reason") or r.get("kind") or TITLES[key]
            rows.append("%s: %s" % (name, " ".join(str(detail).split())))
            counts[key] = counts.get(key, 0) + 1
    if not rows:
        return None
    n = len(rows)
    shown = rows[:limit] + (["and %d more" % (n - limit)] if n > limit else [])
    parts = ["%d %s%s" % (counts[k], w, "" if counts[k] == 1 else "s") for k, w in (("failures", "exceptional failure"), ("decisions", "decision")) if counts.get(k)]
    return {"head": "No new arrivals, but %d item%s need%s you" % (n, "" if n == 1 else "s", "s" if n == 1 else ""),
            "body": "%s outside the arrivals, each with one recommendation:" % " and ".join(parts).capitalize(), "rows": shown}


def session_ids(view):
    """The item ids the session puts in front of ONE signature (batch, then examine), for "Tick the session batch"."""
    return [r["id"] for k in ("batch", "examine") for r in view["sections"][k] if isinstance(r.get("id"), str)]
