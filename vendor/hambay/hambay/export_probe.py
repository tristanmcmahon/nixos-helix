"""Read-only inbox export, run by hamBay in a child process against the hamLife pilot checkout.

    python3 -I -B export_probe.py PILOT_CHECKOUT

It imports hamLife's own code and calls exactly what ``hamlife inbox`` calls (``dashboard.collect`` on
``cli._ledger_root``), so the lanes are hamLife's classification, not a copy of it. It then adds the
display facts hamLife already holds for the owner-lane and finished capabilities (title, why, review
verdict, merge-on-accept marker, ledger times) and prints one JSON document on stdout.

It writes nothing: ``-B`` stops bytecode files, ``dashboard.collect`` is a documented pure reader and
every other file is read with hamLife's bounded no-follow ``read_json``. It takes no network action.
It is standalone (no hamBay imports) because it runs with the pilot checkout on ``sys.path``.

This is the stop-gap for a missing ``hamlife inbox --json``; see docs/hamlife-changes.md.
"""
import json
import re
import sys
import time

SCHEMA = "hambay-export/1"
SLOT_ID = re.compile(r"hamLife#([0-9]{1,9})")
MARKER = re.compile(r"merge-on-accept:(hamLife#[0-9]{1,9}):([A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,64})#([0-9]{1,9})@([0-9a-f]{40})")
TITLE = re.compile(r" in this repository: (.+)")
WHY = re.compile(r"^Why:\s*(.+)$", re.M)
OWNERISH = ("owner_decision", "ready_for_acceptance", "deferred")


def _commission(root, read_json, n, estate, book):
    rel = read_json(root / "queue-v1" / str(n) / "release.json")[0] or {}
    obj = rel.get("objective") if isinstance(rel.get("objective"), str) else ""
    first = obj.split("\n", 1)[0]
    m = TITLE.search(first)
    title = m.group(1) if m else None
    issue = re.search(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#([0-9]+) in this repository", first)
    key = "%s#%s" % (issue.group(1), issue.group(2)) if issue else None
    if title is None and key and isinstance(estate.get(key), dict):
        title = estate[key].get("title")
    if title is None and isinstance(book.get(n), dict) and isinstance(book[n].get("title"), str):
        title = book[n]["title"]  # a harvested owner pull request keeps its own title in the tracked book
    w = WHY.search(obj)
    review = read_json(root / "product" / "reviews" / ("%d.json" % n))[0]
    if isinstance(review, dict):
        review = {k: review.get(k) for k in ("verdict", "summary", "commit", "at", "pr", "key")} | {
            "findings": len(review["findings"]) if isinstance(review.get("findings"), list) else None}
    return {"n": n, "title": title, "why": w.group(1) if w else None, "repo": rel.get("repo"),
            "issue": key, "review": review if isinstance(review, dict) else None}


LEDGER_KEYS = ("level", "used", "bytes", "limit", "remaining", "growth_bytes_per_day", "days_to_full")
FAULT_KEYS = ("at", "kind", "reason", "count")


def _ledger(programme, root):
    """hamLife's own ledger capacity record (``programme.capacity``), or None when the pilot predates it or it fails. A refused ledger write is a
    factory fault: hamLife stops advancing work, so hamBay must say so instead of showing a quiet bay."""
    capacity = getattr(programme, "capacity", None)
    if capacity is None:
        return None
    try:
        cap = capacity(root)
    except Exception:  # noqa: BLE001 - the export never fails for this
        return None
    if not isinstance(cap, dict):
        return None
    out = {k: cap.get(k) for k in LEDGER_KEYS}
    f = cap.get("fault")
    out["fault"] = {k: f.get(k) for k in FAULT_KEYS} if isinstance(f, dict) else None
    return out


def export(pilot):
    sys.path.insert(0, pilot)
    from hamlife import dashboard, programme
    from hamlife.cli import _ledger_root

    root = _ledger_root({"env": None})
    model = dashboard.collect(root, signers=None)
    box = (model.get("programme") or {}).get("inbox") or {}
    out = {"schema": SCHEMA, "observed_at": time.time(), "root": str(root), "inbox": box,
           "nodes": {}, "times": {}, "commissions": {}}
    out["ledger"] = _ledger(programme, root)
    if box.get("state") != "ok":
        return out
    view, _ = programme.load(root)
    nodes = {n["id"]: n for n in (view or {}).get("nodes", [])}
    estate = (dashboard.read_json(root / "product" / "estate.json")[0] or {}).get("raised") or {}
    book = {}
    for rec in (dashboard.read_json(root / "product" / "tracked.json")[0] or {}).values():
        if isinstance(rec, dict):
            for a in ([rec.get("number")] + list(rec.get("attempts") or [])):
                if type(a) is int:
                    book.setdefault(a, rec)
    wanted = set()
    for lane, items in box["lanes"].items():
        for it in items:
            if lane in OWNERISH or it.get("kind") == "capability" or it.get("feedback"):
                wanted.add(it["id"])
    for nid in sorted(wanted):
        node = nodes.get(nid)
        if node is None:
            continue
        out["nodes"][nid] = {"state": node["state"], "kind": node["kind"], "repo": node["repo"],
                             "depends_on": list(node["depends_on"]),
                             "evidence": [{"type": e.get("type"), "ref": e.get("ref")} for e in node.get("evidence", ())]}
        for dep in node["depends_on"]:
            member = nodes.get(dep)
            if member is not None:
                out["nodes"].setdefault(dep, {"state": member["state"], "kind": member["kind"], "repo": member["repo"],
                                              "depends_on": list(member["depends_on"]), "evidence": []})
    for ev in (view or {}).get("events", []):
        if ev.get("id") in out["nodes"] and isinstance(ev.get("at"), str):
            t = out["times"].setdefault(ev["id"], {})
            key = ev.get("state") or ev.get("type")
            if ev.get("type") == "owner":
                key = "presented"
            if isinstance(key, str):
                t.setdefault(key, ev["at"])  # first time each state was reached
                t["last"] = ev["at"]
    numbers = set()
    for nid, node in out["nodes"].items():
        for e in node["evidence"]:
            m = MARKER.fullmatch(str(e.get("ref") or ""))
            if m:
                numbers.add(int(SLOT_ID.fullmatch(m.group(1)).group(1)))
        m = SLOT_ID.fullmatch(nid)
        if m:
            numbers.add(int(m.group(1)))
    for n in sorted(numbers):
        out["commissions"][str(n)] = _commission(root, dashboard.read_json, n, estate, book)
    return out


def main(argv):
    if len(argv) != 2:
        print("usage: export_probe.py PILOT_CHECKOUT", file=sys.stderr)
        return 2
    try:
        doc = export(argv[1])
    except Exception as exc:  # the parent shows this as "unreadable", never as an empty inbox
        print("export failed: %s: %s" % (type(exc).__name__, str(exc)[:200]), file=sys.stderr)
        return 3
    sys.stdout.write(json.dumps(doc, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
