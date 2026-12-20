"""From the owner's choice on a card to the fixed ceremony command, and from its result to plain words.

Pure: nothing here signs, writes or runs anything. ``request`` reuses ``model.decision_request`` (the exact
``decide-prepare`` request) and adds the bundle digest the owner was shown, so the ceremony can refuse a
card that changed meanwhile. ``helper_argv`` is the only command the window ever launches.
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import model

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
BOOT = "import sys; sys.path.insert(0, sys.argv.pop(1)); from hambay.ceremony import main; sys.exit(main())"
CHOICE_WORD = {"accept": "Accept", "return": "Return for work", "defer": "Defer"}
DEFER_PRESETS = (("In a week", 7), ("In a month", 30), ("In three months", 91))


def until_stamp(when):
    """UTC 'YYYY-MM-DDTHH:MM:SSZ' for an aware datetime."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def preset_until(days, now=None):
    """Expiry ``days`` from now at 09:00 local time, as the UTC stamp hamLife expects."""
    base = datetime.fromtimestamp(time.time() if now is None else now).astimezone()
    day = (base + timedelta(days=days)).replace(hour=9, minute=0, second=0, microsecond=0)
    return until_stamp(day)


def request(card, choice, feedback="", until="", now=None):
    """{'ok', 'error'} or {'ok', 'item', 'decision', 'digest', 'feedback', 'until', 'summary', 'consequence'}."""
    if not isinstance(card, dict):
        return {"ok": False, "error": "card is not usable"}
    digest = (card.get("identity") or {}).get("digest")
    if not (isinstance(digest, str) and len(digest) == 64):
        return {"ok": False, "error": "this card has no bundle digest, so a decision cannot be bound to it"}
    if not isinstance(card.get("id"), str) or not 1 <= len(card["id"]) <= 64:
        return {"ok": False, "error": "item id is not valid (hamLife ids are at most 64 characters)"}
    base = model.decision_request({"id": card.get("id"), "lane": card.get("lane")}, choice, feedback=feedback, until=until,
                                  now=time.time() if now is None else now)
    if not base["ok"]:
        return base
    argv = base["argv"]
    decision = argv[argv.index("--decision") + 1]
    note = argv[argv.index("--feedback") + 1] if "--feedback" in argv else ""
    expiry = argv[argv.index("--until") + 1] if "--until" in argv else ""
    return {"ok": True, "item": argv[2], "decision": decision, "digest": digest, "feedback": note, "until": expiry,
            "summary": base["summary"], "consequence": consequence(card, choice, expiry)}


def _local(until):
    try:
        return datetime.strptime(until, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%A %d %B %Y, %H:%M")
    except (TypeError, ValueError):
        return None


def consequence(card, choice, until=""):
    ham = card.get("ham") or "the Ham"
    ident = card.get("identity") or {}
    head = (ident.get("head") or "")[:9]
    if choice == "accept":
        if ident.get("head") and ident.get("pr"):
            return ("Your signature releases exactly head %s of %s#%s. hamLife merges it into %s main at its next tick, "
                    "only if CI is still green and the files are unchanged. Nothing is installed or deployed by this; "
                    "that remains a separate, attended step." % (head, ident.get("repo") or ham, ident["pr"], ham))
        return ("Your signature records your acceptance of this item with hamLife. It names no reviewed head to merge, so "
                "hamLife decides what follows from its own records. Nothing is installed or deployed by this.")
    if choice == "return":
        return ("The work goes back to hamLife as rework with your note. Nothing merges. "
                "It returns to the bay only when hamLife presents a new, re-reviewed version.")
    when = _local(until)
    return ("Nothing merges. The item leaves your bay until %s; then hamLife reassesses it "
            "(it does not come back to you automatically)." % (when or "the date you choose"))


def helper_argv(req, python=None):
    """The fixed ceremony command for a prepared request. No shell; every value is its own ``--name=value`` element,
    so text beginning with a dash can never be read as an option."""
    argv = [python or sys.executable, "-I", "-B", "-c", BOOT, str(PACKAGE_ROOT),
            "--item=%s" % req["item"], "--decision=%s" % req["decision"], "--digest=%s" % req["digest"]]
    if req.get("feedback"):
        argv.append("--feedback=%s" % req["feedback"])
    if req.get("until"):
        argv.append("--until=%s" % req["until"])
    return argv


def record_argv(item, digest, python=None):
    """Record an already-signed decision (after a failed recording). The helper never re-signs in this mode."""
    return [python or sys.executable, "-I", "-B", "-c", BOOT, str(PACKAGE_ROOT), "--item=%s" % item, "--digest=%s" % digest,
            "--record-pending"]


def discard_argv(item, digest, python=None):
    """Set an unrecorded signature aside (moved to signed/discarded/; nothing is recorded or deleted)."""
    return [python or sys.executable, "-I", "-B", "-c", BOOT, str(PACKAGE_ROOT), "--item=%s" % item, "--digest=%s" % digest,
            "--discard-pending"]


CHOICE_OF = {"accept": "accept", "reject": "return", "defer": "defer"}
WHERE_NOW = {"done": "hamLife now lists it as decided by you.", "hamlife": "hamLife now has it back as rework.",
             "deferred": "hamLife now lists it as deferred.", "ready_for_acceptance": "hamLife still lists it as awaiting you; refresh to check.",
             "owner_decision": "hamLife still lists it as awaiting you; refresh to check."}


def next_step(card, decision, result):
    """Plain next step for the outcome screen."""
    if result != "done":
        return None
    ident = (card or {}).get("identity") or {}
    if decision == "accept":
        if ident.get("head"):
            return "It merges at hamLife's next tick if CI is still green, then appears in My collection."
        return "It appears in My collection."
    if decision == "reject":
        return "It is back with hamLife. You will see a new version here once it is reworked and re-reviewed."
    return "It has left your bay until the date you chose; then hamLife reassesses it."


OUTCOMES = {
    "done": ("good", "Recorded", "hamLife verified your signature and recorded the decision."),
    "settled": ("info", "Already settled", "This item is no longer waiting for you. Refresh to see where it went."),
    "stale": ("warn", "Changed since you looked", "The work changed after this card was shown. Nothing was signed. Review it again."),
    "busy": ("warn", "Already in progress", "A decision for this item is already running. Nothing new was started."),
    "cancelled": ("info", "Cancelled", "Nothing was signed or recorded."),
    "sign_failed": ("warn", "Not signed", "The signature was not made (declined, timed out or 1Password unavailable). Nothing was recorded."),
    "record_failed": ("bad", "Signed but not recorded", "Your signature exists but hamLife did not record it. Nothing has merged. "
                                                        "The signed files are kept; use Record now to try again without signing again."),
    "pending_record": ("warn", "An earlier signature is waiting", "A decision you signed earlier for this item was never recorded. "
                                                                  "Record it now (no new signature), or ask hamLife to reconcile."),
    "prepare_failed": ("warn", "hamLife refused", "hamLife would not prepare this decision. Nothing was signed."),
    "mismatch": ("bad", "Payload did not match", "The prepared payload differed from what you confirmed, so it was not signed."),
    "discarded": ("info", "Old signature set aside", "The earlier signed decision was moved aside and not recorded. You can decide afresh."),
    "unreadable": ("warn", "Inbox unreadable", "hamLife's inbox could not be read, so nothing was started."),
    "refused": ("warn", "Refused", "The request was not valid. Nothing was signed."),
}


def outcome(result):
    """(tone, headline, explanation, detail) for a ceremony result dict (or None if the helper died)."""
    if not isinstance(result, dict) or result.get("result") not in OUTCOMES:
        return ("bad", "Ceremony ended unexpectedly", "The helper stopped without a result. Refresh: hamLife's inbox is the truth.",
                None)
    tone, head, text = OUTCOMES[result["result"]]
    detail = result.get("message")
    if result["result"] == "done":
        detail = WHERE_NOW.get(result.get("lane"), "Where it sits now could not be confirmed; refresh to check.")
        if result.get("warning"):
            detail += " Note: %s." % result["warning"]
    if result["result"] == "pending_record" and result.get("decision"):
        detail = "Waiting: %s%s%s." % (CHOICE_WORD[CHOICE_OF.get(result["decision"], "accept")].lower(),
                                       ' with "%s"' % result["feedback"] if result.get("feedback") else "",
                                       " until %s" % (_local(result["until"]) or result["until"]) if result.get("until") else "")
    return tone, head, text, detail
