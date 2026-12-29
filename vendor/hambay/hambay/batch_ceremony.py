"""hambay-decide --batch: the owner's batch acceptance ceremony. PROTECTED: owner review required for any change.

It performs hamLife's batch acceptance (hamLife docs/batch-acceptance.md, "The ceremony") for exactly the members ticked on the
summary desk. It adds no signing authority: it runs the three owner steps that hamLife documents (``hamlife batch-prepare``,
one ``ssh-keygen -Y sign`` through the 1Password agent in namespace ``hamlife-acceptance-batch-v1``, ``hamlife batch-record``),
with every protection of ``scripts/batch-sign.sh`` and of hamBay's single-decision ceremony (``ceremony.py``):

    hambay-decide --batch --member=HOW:DIGEST:ITEM [--member=...]     # HOW is individual or bulk; 1 to 25 members
    hambay-decide --batch --record-pending --txn=TXN                  # record an already-signed batch; never re-signs
    hambay-decide --batch --discard-pending --txn=TXN                 # destroy an unrecorded batch signature

1. Lock: the batch lock, then every member's per-item decision lock (the same lock the single ceremony takes), in sorted order.
   Any lock already held refuses the whole batch ("busy"); nothing is queued.
2. Refuse while a signed decision is still unrecorded: a batch signature hamBay holds, or a single decision for any member.
   Expired or unsigned leftovers are cleaned first: an unsigned private copy is removed, and an expired batch signature is
   DESTROYED (unlinked), as the design requires, so no reusable signature is left on disk.
3. Re-read hamLife's inbox. Every member must still be in ``ready_for_acceptance`` with the digest the owner was shown, or the
   result is "stale" or "settled" and nothing is prepared.
4. ``hamlife batch-prepare --json`` with exactly those members, each as ``ITEM=individual`` or ``ITEM=bulk``. hamLife computes the class
   and refuses a class C member that is not ``individual``, and any class D or E member. While batch acceptance is not activated
   by the owner's pin, hamLife refuses, and its message is passed on unchanged as the result "inactive".
5. Read hamLife's prepared manifest ONCE (no-follow, regular file, bounded). Check it with the rules of hamLife's own standalone
   verifier, ``scripts/verify-batch.py`` from the fixed pilot checkout (only the reviewed file pinned by ``VERIFIER_SHA256`` is run;
   any other fails closed), and check that its members are exactly the ticked items, in the ticked order, with the digests and
   selections shown, and that it is the manifest (path, sha256, txn, window, members and classes) hamLife's JSON reply named.
   Refuse when fewer than 20 minutes of the signing window remain.
6. Write those exact bytes to a private file (0600, created exclusively, no-follow, in a 0700 hamBay directory). Emit the
   confirmation: the risk statement as the verifier renders it, then hamBay's OWN member rows (``member_rows``), which must equal
   the verifier's, and the payload sha256. Wait for the owner to type the first 8 hex characters back exactly (one JSON line on
   stdin). Anything else, a cancel or the deadline (15 minutes before expiry) signs nothing. The agent socket must be a socket
   owned by the owner, checked before preparing and again here.
7. Re-hash the private copy, then make ONE ``ssh-keygen -Y sign`` request over THAT file, in the batch namespace, with a cleared
   environment and the 1Password agent socket. hamLife's prepared file is never signed.
8. Re-hash the private copy again and check the signature against the acceptance key in the batch namespace (as batch-sign.sh
   does). ``hamlife batch-record`` then records exactly that file and signature.
9. Read back where every member now sits. The result is "done" only when hamLife reports every member accepted.

Requires hamLife#677 merged and installed in the pilot checkout, and hamLife's batch JSON modes (``batch-prepare --json`` and
``batch-record --json``, schemas hamlife-batch-prepare/1 and hamlife-batch-record/1; docs/batch-json.md on hamlife/batch-json).
hamBay reads only those versioned replies, never the human text; tests/test_batch_contract.py pins the contract.

A tick on the desk is never a signature. Only step 7 signs, only after step 6's typed confirmation, and only step 8's
``batch-record`` records. argv is fixed below, subprocesses get list argv (no shell) and a minimal environment, and the pilot
checkout, key, agent, verifier and ssh-keygen paths are constants. Progress and the result are JSON lines on stdout; the last
line has a ``result`` key.
"""
from __future__ import annotations

import argparse
import calendar
import fcntl
import hashlib
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
import types
from pathlib import Path

from . import ceremony, source

NAMESPACE = "hamlife-acceptance-batch-v1"
PRINCIPAL = "hamlife-acceptance-owner"
SCHEMA = "hamlife-acceptance-batch/1"
DECIDED_BY = ceremony.DECIDED_BY
BATCH_LANE = "ready_for_acceptance"           # hamlife.batch.prepare reads only this lane
SELECTIONS = ("individual", "bulk")
MAX_BATCH = 25                                # hamlife.batch.MAX_BATCH (owner decision M3)
MAX_MANIFEST = 256 * 1024                     # hamlife.batch.MAX_MANIFEST
MAX_SIG = 16384
MAX_META = 65536
SHOW_LEFT = 20 * 60          # batch-sign.sh MIN_LEFT: never show a manifest with less of the window left
SIGN_BY_LEFT = 15 * 60       # batch-sign.sh REC_LEFT: the owner must have typed the digest by now, or nothing is signed
MARGIN = 10 * 60             # hamlife.batch.MARGIN: batch-record refuses Phase 1 with less left
CLOCK_SKEW = 60
PREPARE_TIMEOUT = 300        # up to 25 members, each with GitHub reads and a conflict check
RECORD_TIMEOUT = 20 * 60     # batch-record waits up to 5 minutes for the factory, then applies up to 25 members
VERIFY_TIMEOUT = 30
ITEM = re.compile(r"[A-Za-z0-9#/_.:-]{1,64}")   # hamlife.batch._ITEM
HEX64 = ceremony.HEX64
TXN = re.compile(r"[0-9a-f]{32}")
PREPARED_NAME = re.compile(r"[0-9a-f]{32}\.manifest\.prepared")
# hamLife's versioned machine replies (docs/batch-json.md on hamLife's hamlife/batch-json, owner decision 2026-12-24). hamBay reads
# exactly these schemas; any other reply fails closed. The human text modes are never parsed.
PREPARE_SCHEMA = "hamlife-batch-prepare/1"
RECORD_SCHEMA = "hamlife-batch-record/1"
MAX_REPLY = 256 * 1024
OUTCOME = re.compile(r"accepted|pending: .{1,200}|refused: .{1,200}")
VERIFIER = Path("scripts") / "verify-batch.py"  # inside the fixed pilot checkout
# The only verifier hamBay runs: hamLife#677's scripts/verify-batch.py at head 317993e, byte for byte. The vendored snapshot and its
# sha256 are tests/fixtures/verify-batch.py{,.sha256}. A pilot carrying any other verifier is refused (fail closed), so a changed
# verifier needs a reviewed hamBay change before it can stand behind a signature.
VERIFIER_SHA256 = {"78de3a13d32875978abae95977817b3181685a4e245c45d0a2a3d6b17792d36e": "hamLife#677 at 317993e"}

RESULTS = {"done": 0, "refused": 2, "busy": 3, "settled": 4, "stale": 5, "prepare_failed": 6, "mismatch": 7, "sign_failed": 8,
           "record_failed": 9, "cancelled": 10, "unreadable": 11, "pending_record": 12, "inactive": 13, "wrong_digest": 14,
           "expired": 15, "partial": 16, "discarded": 0}

Stop = ceremony.Stop


def _epoch(stamp):
    try:
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")) if isinstance(stamp, str) else None
    except (ValueError, OverflowError):
        return None


def parse_member(spec):
    """(item, digest, how) from ``HOW:DIGEST:ITEM``; the item goes last because hamLife ids may contain ':'."""
    how, _, rest = str(spec).partition(":")
    digest, _, item = rest.partition(":")
    return item, digest, how


def validate(members):
    """Refuse malformed requests before touching anything (hamLife validates again)."""
    if not isinstance(members, list) or not 1 <= len(members) <= MAX_BATCH:
        raise Stop("refused", "a batch holds 1 to %d members" % MAX_BATCH)
    if not all(isinstance(m, tuple) and len(m) == 3 for m in members):
        raise Stop("refused", "each member is (item, digest, selection)")
    seen = set()
    for item, digest, how in members:
        if not isinstance(item, str) or not ITEM.fullmatch(item) or item.startswith("-"):
            raise Stop("refused", "member item id is not valid: %r" % str(item)[:80])
        if not isinstance(digest, str) or not HEX64.fullmatch(digest):
            raise Stop("refused", "the digest the owner was shown is required for %s (64 hex characters)" % item)
        if how not in SELECTIONS:
            raise Stop("refused", "each member is selected individually or in bulk (%s)" % item)
        if item in seen:
            raise Stop("refused", "%s is listed twice" % item)
        seen.add(item)


def _read(path, limit):
    """One bounded, no-follow read of a regular file."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop("mismatch", "not a regular file: %s" % path)
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise Stop("mismatch", "file too large: %s" % path)
    return raw


def _write_new(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def _unlink(*paths):
    for p in paths:
        try:
            if p.is_symlink() or p.is_file():
                p.unlink()
        except OSError:
            pass


def load_verifier(pilot):
    """hamLife's standalone verifier, ``scripts/verify-batch.py``, from the fixed pilot checkout (as ``source`` reads the
    inbox from it). It is stdlib-only and is compiled from one read of its source, so no bytecode is written."""
    path = Path(pilot) / VERIFIER
    try:
        src = _read(path, 1024 * 1024)
    except (OSError, Stop):
        raise Stop("refused", "hamLife's batch verifier %s is missing; the pilot predates batch acceptance" % path) from None
    sha = hashlib.sha256(src).hexdigest()
    if sha not in VERIFIER_SHA256:
        raise Stop("refused", "hamLife verifier version not recognised (%s has sha256 %s); hamBay runs only the reviewed verifier of %s. "
                   "Nothing was prepared or signed" % (path, sha[:16], ", ".join(sorted(VERIFIER_SHA256.values()))))
    module = types.ModuleType("hamlife_verify_batch")
    module.__file__ = str(path)
    try:
        exec(compile(src, str(path), "exec"), module.__dict__)  # noqa: S102 - the pilot checkout is trusted code (docs/trust-boundary.md)
    except Exception as exc:  # noqa: BLE001
        raise Stop("refused", "hamLife's batch verifier could not be loaded: %s" % type(exc).__name__) from None
    if getattr(module, "NAMESPACE", None) != NAMESPACE or not all(callable(getattr(module, n, None)) for n in ("problems_of", "render")):
        raise Stop("refused", "hamLife's batch verifier is not the expected version (namespace %s)" % NAMESPACE)
    return module


def _clean(v):
    """A printed field: printable characters only, so no field can forge another line."""
    return "".join(ch for ch in str(v) if ch.isprintable())


def member_rows(doc):
    """hamBay's OWN rendering of what the owner authorises, from the single read of the manifest: the transaction line and two
    lines per member. It does not come from the code that wrote the manifest (review of hamBay#58, finding 1)."""
    lines = ["txn %s, issued %s, expires %s. You accept exactly these %d members:"
             % (_clean(doc["txn"]), _clean(doc["issued_at"]), _clean(doc["expires_at"]), doc["count"])]
    for x in doc["members"]:
        lines.append("  %2d. %s  %s#%d @ %s  class %s (%s)" % (x["order"] + 1, _clean(x["item"]), _clean(x["repo"]), x["pr"], _clean(x["head"]),
                                                              _clean(x["class"]), _clean(x["selection"])))
        lines.append("      %s" % _clean(x["benefit"]))
    return lines


def confirmation_lines(doc, verifier):
    """The text the owner reads before signing: the combined risk statement as hamLife's verifier renders it (every line marked
    ``  | ``), then hamBay's own member rows. The verifier's member rows must equal hamBay's, or nothing is shown."""
    theirs = [str(ln) for ln in verifier.render(doc)]
    ours = member_rows(doc)
    cut = len(theirs) - len(ours)
    if (cut < 2 or theirs[cut:] != ours or theirs[0] != "Combined risk statement (facts only):"
            or not all(ln.startswith("  | ") for ln in theirs[1:cut])):
        raise Stop("mismatch", "hamLife's verifier and hamBay read the members differently; nothing was signed")
    return theirs[:cut] + ours


class Unrecognised(Exception):
    """hamLife's reply is not the one versioned JSON line hamBay reads."""


def json_reply(proc, schema):
    """The ONE JSON line a hamLife ``--json`` mode prints on stdout, as a dict whose ``schema`` is exactly ``schema``."""
    out = proc.stdout or b""
    if len(out) > MAX_REPLY:
        raise Unrecognised("hamLife's reply is too large")
    lines = [ln for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()]
    if len(lines) != 1:
        err = _clean(((proc.stderr or b"").decode("utf-8", "replace").strip().splitlines() or [""])[-1])[:200]
        raise Unrecognised("hamLife gave no %s reply (is hamLife's batch JSON change installed in the pilot?)%s"
                           % (schema, ": %s" % err if err else ""))
    try:
        doc = json.loads(lines[0])
    except ValueError:
        raise Unrecognised("hamLife's reply is not JSON") from None
    if not isinstance(doc, dict):
        raise Unrecognised("hamLife's reply is not a JSON object")
    if doc.get("schema") != schema:
        raise Unrecognised("hamLife replied with schema %r, not %s; hamBay reads no other version" % (_clean(doc.get("schema"))[:60], schema))
    return doc


def reasons(reply):
    """hamLife's refusal reasons, one printable line."""
    got = reply.get("reasons") if isinstance(reply, dict) else None
    return "; ".join(_clean(r) for r in got if isinstance(r, str))[:600] if isinstance(got, list) else ""


def check_prepare_reply(reply, members):
    """A successful batch-prepare reply must name a prepared manifest of exactly the ticked members. Returns its path."""
    path = reply.get("manifest")
    got = reply.get("members")
    ok = (isinstance(path, str) and os.path.isabs(path) and PREPARED_NAME.fullmatch(Path(path).name)
          and isinstance(reply.get("txn"), str) and TXN.fullmatch(reply["txn"])
          and isinstance(reply.get("sha256"), str) and HEX64.fullmatch(reply["sha256"])
          and reply.get("count") == len(members) and isinstance(got, list))
    if not ok:
        raise Stop("mismatch", "hamLife's prepare reply is incomplete or malformed; nothing was signed")
    want = [(i, item, digest, how) for i, (item, digest, how) in enumerate(members)]
    have = [(m.get("index"), m.get("item"), m.get("digest"), m.get("selection")) if isinstance(m, dict) else None for m in got]
    if have != want:
        raise Stop("mismatch", "hamLife's prepare reply lists other members than you ticked; nothing was signed")
    return Path(path)


def record_outcomes(reply, members):
    """{index: outcome} from a batch-record reply when it gives one valid outcome per manifest member, in order; else None."""
    got = reply.get("outcomes") if isinstance(reply, dict) else None
    if not isinstance(got, list) or len(got) != len(members):
        return None
    out = {}
    for i, (o, m) in enumerate(zip(got, members)):
        if not (isinstance(o, dict) and o.get("index") == i and o.get("item") == m["item"] and isinstance(o.get("outcome"), str)
                and OUTCOME.fullmatch(o["outcome"]) and o["outcome"].isprintable()):
            return None
        out[i] = o["outcome"]
    return out


def check_manifest(raw, doc, members, verifier):
    """The manifest hamLife prepared must pass every rule of verify-batch.py, and be exactly the owner's ticked selection."""
    try:
        problems = verifier.problems_of(raw, doc)
    except Exception as exc:  # noqa: BLE001
        problems = ["the verifier failed (%s)" % type(exc).__name__]
    if problems:
        raise Stop("mismatch", "the prepared manifest breaks the verifier's rules (%s); nothing was signed" % "; ".join(map(str, problems))[:600])
    wrong = []
    if doc.get("schema") != SCHEMA or doc.get("decision") != "accept" or doc.get("decided_by") != DECIDED_BY:
        wrong.append("schema, decision or decided_by")
    got = [(x["item"], x["digest"], x["selection"]) for x in doc["members"]]
    if got != list(members):
        want_items, got_items = [m[0] for m in members], [g[0] for g in got]
        if sorted(want_items) != sorted(got_items):
            extra = sorted(set(got_items) - set(want_items))
            missing = sorted(set(want_items) - set(got_items))
            wrong.append("members (%s%s%s)" % ("not ticked: %s" % ", ".join(extra) if extra else "", "; " if extra and missing else "",
                                               "missing: %s" % ", ".join(missing) if missing else ""))
        elif want_items != got_items:
            wrong.append("member order")
        else:
            for (item, digest, how), (_, d2, h2) in zip(members, got):
                if d2 != digest:
                    wrong.append("digest of %s" % item)
                if h2 != how:
                    wrong.append("selection of %s" % item)
    if any(x["class"] not in ("A", "B", "C") for x in doc["members"]):
        wrong.append("a member class that is never batched")
    if wrong:
        raise Stop("mismatch", "the prepared manifest is not what you ticked (%s); nothing was signed" % ", ".join(wrong)[:600])


class BatchCeremony:
    """One batch ceremony. Every effect goes through ``run`` (subprocess.run-like), ``read_inbox`` (returns a source.Snapshot)
    and ``ask`` (the owner's typed digest), so tests drive it with fakes or a throwaway agent and never use a real key."""

    def __init__(self, pilot=None, run=subprocess.run, read_inbox=None, emit=None, ask=None, python=None, pubkey=ceremony.PUBKEY,
                 agent=ceremony.AGENT_SOCK, lock_dir=None, state_dir=None, ssh_keygen=None, env=None, clock=time.time):
        self.pilot = Path(pilot or source.DEFAULT_PILOT)
        self.run = run
        self.read_inbox = read_inbox or (lambda: source.read(self.pilot))
        self.emit = emit or (lambda doc: print(json.dumps(doc, sort_keys=True), flush=True))
        self.ask = ask or self._ask_stdin
        self.python = python or sys.executable
        self.pubkey, self.agent = Path(pubkey), Path(agent)
        self.lock_dir = Path(lock_dir) if lock_dir else ceremony.lock_root()
        self.state_dir = Path(state_dir) if state_dir else ceremony.state_root()
        self.ssh_keygen = ssh_keygen or shutil.which("ssh-keygen", path=ceremony.SYSTEM_PATH)
        source_env = os.environ if env is None else env
        self.env = {k: source_env[k] for k in ceremony.ENV_PASS if k in source_env}
        self.env["PATH"] = ceremony.SYSTEM_PATH
        self.clock = clock
        self.cancelled = False

    # -- helpers ---------------------------------------------------------------------------------------
    def step(self, name, text, **extra):
        self.emit({"step": name, "text": text, "at": int(self.clock()), **extra})

    def check_cancel(self):
        if self.cancelled:
            raise Stop("cancelled", "cancelled before signing; nothing was signed or recorded")

    def _hamlife(self, *args, timeout):
        return self.run([self.python, "-B", "-m", "hamlife", *args], cwd=str(self.pilot), env=self.env, capture_output=True,
                        timeout=timeout, check=False, stdin=subprocess.DEVNULL)

    @staticmethod
    def _text(proc, limit=600):
        text = ((proc.stderr or b"") + b"\n" + (proc.stdout or b"")).decode("utf-8", "replace").strip()
        first = (text.splitlines() or ["no output"])[0]
        return "".join(ch for ch in first if ch.isprintable())[:limit]

    def _locks(self, items, batch=True):
        """The batch lock (unless ``batch`` is False), then every member's single-decision lock in sorted order; all or none."""
        folder = ceremony._private_dir(self.lock_dir)  # noqa: SLF001
        names = (["batch.lock"] if batch else []) + ["decide-%s.lock" % ceremony._key(i) for i in sorted(set(items))]  # noqa: SLF001
        held = []
        try:
            for name in names:
                fd = os.open(folder / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    os.close(fd)
                    raise Stop("busy", "another %s is already in progress; nothing new was started"
                               % ("batch ceremony" if name == "batch.lock" else "decision for a member")) from None
                held.append(fd)
        except BaseException:
            self._release(held)
            raise
        return held

    @staticmethod
    def _release(held):
        for fd in held:
            os.close(fd)

    def _dir(self, *sub):
        ceremony._private_dir(self.state_dir)  # noqa: SLF001
        path = ceremony._private_dir(self.state_dir / "batch")  # noqa: SLF001
        for s in sub:
            path = ceremony._private_dir(path / s)  # noqa: SLF001
        return path

    def _files(self, txn):
        folder = self._dir()
        return folder / ("%s.manifest" % txn), folder / ("%s.manifest.sig" % txn), folder / ("%s.meta.json" % txn)

    def _shelve(self, txn, why, destroy_signature=False):
        """Move a batch's files out of the live set into batch/<why>/; the signature is unlinked when ``destroy_signature``."""
        manifest, sig, meta = self._files(txn)
        if destroy_signature:
            _unlink(sig)
        try:
            dest = self._dir(why)
            for p in (manifest, sig, meta):
                if p.exists() or p.is_symlink():
                    target = dest / p.name
                    if target.exists() or target.is_symlink():
                        target = dest / ("%s.%d" % (p.name, time.time_ns()))
                    os.rename(p, target)
            return None
        except (OSError, Stop) as exc:
            return "could not move the batch files to %s: %s" % (why, getattr(exc, "message", None) or exc)

    def _meta(self, txn):
        _, _, meta = self._files(txn)
        try:
            data = json.loads(_read(meta, MAX_META))
        except (OSError, ValueError, Stop):
            return None
        return data if isinstance(data, dict) and data.get("txn") == txn and HEX64.fullmatch(str(data.get("sha256", ""))) else None

    def _sweep(self):
        """Clean the live set: an unsigned private copy is removed (no signature exists); a signature whose batch can no
        longer be recorded (Phase 1 needs MARGIN before expiry) is destroyed, never kept."""
        folder = self._dir()
        now = self.clock()
        for manifest in sorted(folder.glob("*.manifest")):
            txn = manifest.name[:-len(".manifest")]
            if not TXN.fullmatch(txn):
                continue
            _, sig, meta = self._files(txn)
            data = self._meta(txn)
            if not sig.is_file() or sig.is_symlink() or data is None:
                _unlink(manifest, sig, meta)
                continue
            expires = _epoch(data.get("expires_at"))
            if data.get("committed"):
                if expires is None or now >= expires:
                    self._shelve(txn, "recorded")
            elif expires is None or now > expires - MARGIN:
                err = self._shelve(txn, "expired", destroy_signature=True)
                self.step("archive", "An unrecorded batch signature expired and was destroyed; its members are back on your desk"
                          + (" (%s)" % err if err else ""))

    def pending(self):
        """Signed, not completely recorded batches hamBay holds: [{'txn', 'manifest', 'sig', 'data'}]. Read-only."""
        folder = self.state_dir / "batch"
        try:
            sigs = sorted(folder.glob("*.manifest.sig")) if folder.is_dir() else []
        except OSError:
            return []
        out = []
        for sig in sigs:
            txn = sig.name[:-len(".manifest.sig")]
            manifest = folder / ("%s.manifest" % txn)
            data = self._meta(txn) if TXN.fullmatch(txn) else None
            if data is not None and manifest.is_file() and not manifest.is_symlink() and sig.is_file() and not sig.is_symlink():
                out.append({"txn": txn, "manifest": str(manifest), "sig": str(sig), "data": data})
        return out

    def _ask_stdin(self, doc, deadline):
        """One JSON line from stdin: {"typed": "<8 hex>"}; None on cancel, end of input, garbage or the deadline."""
        while not self.cancelled:
            left = deadline - self.clock()
            if left <= 0:
                return None
            ready, _, _ = select.select([sys.stdin], [], [], min(1.0, left))
            if ready:
                line = sys.stdin.readline(512)
                try:
                    msg = json.loads(line) if line else None
                except ValueError:
                    return None
                return msg.get("typed") if isinstance(msg, dict) and isinstance(msg.get("typed"), str) else None
        return None

    def sign_argv(self, path):
        return [self.ssh_keygen, "-Y", "sign", "-U", "-f", str(self.pubkey), "-n", NAMESPACE, str(path)]

    def sign_env(self):
        return {"PATH": ceremony.SYSTEM_PATH, "HOME": str(Path.home()), "SSH_AUTH_SOCK": str(self.agent)}

    def _verify(self, raw, sig_path):
        """The signature verifies over ``raw`` for the acceptance key in the batch namespace (batch-sign.sh's last check)."""
        try:
            pub = _read(self.pubkey, 4096).decode("ascii").split()
        except (OSError, Stop, UnicodeDecodeError):
            return False
        if len(pub) < 2 or pub[0] != "ssh-ed25519":
            return False
        folder = self._dir("verify")
        allowed = folder / ("allowed-%d" % time.time_ns())
        try:
            _write_new(allowed, ('%s namespaces="%s" %s %s\n' % (PRINCIPAL, NAMESPACE, pub[0], pub[1])).encode())
            proc = self.run([self.ssh_keygen, "-Y", "verify", "-f", str(allowed), "-I", PRINCIPAL, "-n", NAMESPACE, "-s", str(sig_path)],
                            input=raw, env={"PATH": ceremony.SYSTEM_PATH}, capture_output=True, timeout=VERIFY_TIMEOUT, check=False)
            return proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            _unlink(allowed)

    def _lanes(self):
        snap = self.read_inbox()
        if not snap.ok:
            raise Stop("unreadable", "hamLife's inbox could not be read: %s" % snap.reason)
        where = {}
        for lane, items in snap.export["inbox"]["lanes"].items():
            for it in items:
                if isinstance(it, dict) and isinstance(it.get("id"), str):
                    where[it["id"]] = (lane, it)
        return where

    # -- the ceremony ----------------------------------------------------------------------------------
    def perform(self, members):
        members = [tuple(m) for m in members] if isinstance(members, (list, tuple)) else members
        validate(members)
        held = self._locks([m[0] for m in members])
        try:
            return self._perform(members)
        finally:
            self._release(held)

    def _perform(self, members):
        self._sweep()
        waiting = self.pending()
        if waiting:
            d = waiting[0]["data"]
            raise Stop("pending_record", "a batch you signed earlier (%d members) is not recorded yet; record it, or discard it, first "
                       "(nothing new was started)" % len(d.get("members") or ()), txn=waiting[0]["txn"], expires_at=d.get("expires_at"))
        for item, _, _ in members:
            if ceremony.pending(item, self.state_dir) is not None:
                raise Stop("pending_record", "a single decision you signed for %s is not recorded yet; record or discard it first "
                           "(nothing new was started)" % item, item=item)
        if not self.ssh_keygen:
            raise Stop("refused", "ssh-keygen not found in %s" % ceremony.SYSTEM_PATH)
        if not ceremony.agent_ok(self.agent):
            raise Stop("refused", ceremony.NO_AGENT % self.agent)
        verifier = load_verifier(self.pilot)

        self.step("check", "Checking every member is still awaiting you, unchanged")
        where = self._lanes()
        gone, moved, changed = [], [], []
        for item, digest, _ in members:
            lane, it = where.get(item, (None, None))
            if lane is None:
                gone.append(item)
            elif lane != BATCH_LANE:
                moved.append("%s (%s)" % (item, lane))
            elif it.get("digest") != digest:
                changed.append(item)
        if gone or moved:
            raise Stop("settled", "no longer ready for a batch acceptance: %s; untick it and try again" % ", ".join(gone + moved),
                       items=gone + [m.split(" ")[0] for m in moved])
        if changed:
            raise Stop("stale", "changed since you looked: %s; review it again" % ", ".join(changed), items=changed)
        self.check_cancel()

        self.step("prepare", "hamLife is writing the exact batch manifest (%d members)" % len(members))
        try:
            proc = self._hamlife("batch-prepare", "--json", *("%s=%s" % (item, how) for item, _, how in members), timeout=PREPARE_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise Stop("prepare_failed", "hamLife did not finish preparing within %d s; nothing was signed" % PREPARE_TIMEOUT) from None
        try:
            reply = json_reply(proc, PREPARE_SCHEMA)
        except Unrecognised as exc:
            raise Stop("prepare_failed", "%s; nothing was signed" % exc) from None
        if reply.get("ok") is not True:
            why = reasons(reply) or "no reason given"
            if reply.get("code") == "inactive":
                raise Stop("inactive", why)
            raise Stop("prepare_failed", "hamLife refused to prepare the batch: %s" % why)
        if proc.returncode != 0:
            raise Stop("prepare_failed", "hamLife reported a prepared batch but exited with status %d; nothing was signed" % proc.returncode)
        prepared = check_prepare_reply(reply, members)
        try:
            raw = _read(prepared, MAX_MANIFEST)                       # the ONE read of hamLife's file
        except OSError:
            raise Stop("mismatch", "the prepared manifest could not be read; nothing was signed") from None
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise Stop("mismatch", "the prepared manifest is not JSON; nothing was signed") from None
        check_manifest(raw, doc, members, verifier)
        if (hashlib.sha256(raw).hexdigest() != reply["sha256"] or doc["txn"] != reply["txn"]
                or (doc["issued_at"], doc["expires_at"]) != (reply.get("issued_at"), reply.get("expires_at"))
                or [x["class"] for x in doc["members"]] != [m.get("class") for m in reply["members"]]):
            raise Stop("mismatch", "the manifest read is not the one hamLife reported preparing; nothing was signed")
        txn = doc["txn"]
        issued, expires, now = _epoch(doc["issued_at"]), _epoch(doc["expires_at"]), self.clock()
        if issued is None or expires is None or now < issued - CLOCK_SKEW:
            raise Stop("mismatch", "the manifest is dated in the future; check the clock. Nothing was signed")
        if expires - now < SHOW_LEFT:
            raise Stop("expired", "only %d minutes of the signing window remain (need %d); nothing was signed"
                       % (max(0, expires - now) // 60, SHOW_LEFT // 60))
        sha = hashlib.sha256(raw).hexdigest()
        self.check_cancel()

        # a private copy of exactly the checked bytes; hamLife's file is never signed
        manifest, sig, meta = self._files(txn)
        if any(p.exists() or p.is_symlink() for p in (manifest, sig, meta)):
            raise Stop("mismatch", "a batch with this transaction id already exists in hamBay; nothing was signed")
        confirmed = {"txn": txn, "sha256": sha, "issued_at": doc["issued_at"], "expires_at": doc["expires_at"],
                     "members": [{"item": i, "digest": d, "selection": h, "class": x["class"]} for (i, d, h), x in zip(members, doc["members"])],
                     "prepared_at": int(now), "committed": False}
        _write_new(manifest, raw)
        _write_new(meta, json.dumps(confirmed, sort_keys=True).encode())
        try:
            lines = confirmation_lines(doc, verifier)
            self.step("confirm", "Read every member, then type the first 8 characters of the sha256 to sign them with ONE signature",
                      render=lines, sha256=sha, count=doc["count"], txn=txn, expires_at=doc["expires_at"],
                      minutes_left=int(expires - now) // 60)
            typed = self.ask({"sha256": sha, "render": lines}, expires - SIGN_BY_LEFT)
            if self.cancelled or typed is None:
                if self.clock() >= expires - SIGN_BY_LEFT and not self.cancelled:
                    raise Stop("expired", "the signing window ran short before you confirmed; nothing was signed")
                raise Stop("cancelled", "cancelled before signing; nothing was signed or recorded")
            if self.clock() >= expires - SIGN_BY_LEFT:
                raise Stop("expired", "the signing window ran short before you confirmed; nothing was signed")
            if not isinstance(typed, str) or typed.strip() != sha[:8]:          # exact, as batch-sign.sh compares
                raise Stop("wrong_digest", "the characters typed do not match the manifest's sha256; nothing was signed")
            if hashlib.sha256(_read(manifest, MAX_MANIFEST)).hexdigest() != sha:
                raise Stop("mismatch", "the private copy changed before signing; nothing was signed")
            if not ceremony.agent_ok(self.agent):                 # again: the owner may have taken minutes to read
                raise Stop("refused", ceremony.NO_AGENT % self.agent)
        except (Stop, OSError) as exc:
            _unlink(manifest, sig, meta)
            if isinstance(exc, Stop):
                raise
            raise Stop("mismatch", "the private copy could not be re-read; nothing was signed") from None

        self.step("sign", "1Password should ask you to approve ONE signature for %d members" % doc["count"])
        try:
            proc = self.run(self.sign_argv(manifest), env=self.sign_env(), capture_output=True, timeout=ceremony.SIGN_TIMEOUT,
                            check=False, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            proc = None
        if proc is None or proc.returncode != 0 or not sig.is_file() or sig.is_symlink():
            _unlink(manifest, sig, meta)
            raise Stop("sign_failed", "not signed (declined, timed out or the agent was unavailable); nothing was recorded",
                       detail=self._text(proc, 300) if proc is not None else "timed out")
        try:
            again = _read(manifest, MAX_MANIFEST)
            good = hashlib.sha256(again).hexdigest() == sha and self._verify(again, sig)
        except (OSError, Stop):
            good = False
        if not good:
            err = self._shelve(txn, "rejected", destroy_signature=True)
            raise Stop("mismatch", "signed but NOT recorded: the signed copy changed, or the signature does not verify in %s for the "
                       "acceptance key. The signature was destroyed%s." % (NAMESPACE, " (%s)" % err if err else ""))
        return self._record(txn)

    def _record(self, txn):
        """Re-check the private copy against the confirmed hash and record it with its signature. Never raises after hamLife
        reported the authority committed."""
        manifest, sig, _ = self._files(txn)
        data = self._meta(txn)
        try:
            raw = _read(manifest, MAX_MANIFEST)
            if data is None or hashlib.sha256(raw).hexdigest() != data["sha256"] or not sig.is_file() or sig.is_symlink():
                raise Stop("mismatch", "changed")
        except (OSError, Stop):
            err = self._shelve(txn, "rejected", destroy_signature=True)
            raise Stop("mismatch", "the signed batch changed after it was checked, so nothing was recorded and the signature was "
                       "destroyed%s." % (" (%s)" % err if err else "")) from None
        expires = _epoch(data["expires_at"])
        retry = ["hambay-decide", "--batch", "--record-pending", "--txn=%s" % txn]
        self.step("record", "hamLife is verifying your signature and recording each member (it waits up to 5 minutes for the factory)")
        try:
            proc = self._hamlife("batch-record", "--json", "--manifest=%s" % manifest, "--sig=%s" % sig, timeout=RECORD_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise Stop("record_failed", "hamLife did not answer within %d minutes while recording; it may or may not have recorded "
                       "the batch. Refresh, then use Resume recording while the window lasts." % (RECORD_TIMEOUT // 60),
                       retry=retry, txn=txn) from None
        try:
            reply, unread = json_reply(proc, RECORD_SCHEMA), None
        except Unrecognised as exc:
            reply, unread = None, str(exc)
        outcomes = record_outcomes(reply, data["members"]) if reply is not None else None
        complete = (reply is not None and reply.get("ok") is True and reply.get("committed") is True and reply.get("txn") == txn
                    and outcomes is not None and proc.returncode in (0, 3))
        if not complete:
            reason = unread or reasons(reply) or "hamLife's reply did not account for every member"
            if reply is not None and reply.get("committed") is True and reply.get("txn") == txn:
                self._mark_committed(txn, data)          # the authority is recorded; what is unfinished resumes while the window lasts
                raise Stop("record_failed", "hamLife recorded the batch's authority but did not finish: %s. Use Resume recording while the "
                           "window lasts; no new signature is needed" % reason, retry=retry, txn=txn, expires_at=data["expires_at"])
            if expires is None or self.clock() > expires - MARGIN or reason.startswith("expired"):
                err = self._shelve(txn, "expired", destroy_signature=True)
                raise Stop("expired", "signed, but hamLife did not record it before the window closed (%s). The signature was destroyed; "
                           "every member is back on your desk%s." % (reason, " (%s)" % err if err else ""), txn=txn)
            raise Stop("record_failed", "signed, but hamLife did not record it: %s" % reason, retry=retry, txn=txn,
                       expires_at=data["expires_at"])
        # hamLife committed the authority (Phase 1); members still pending are resumable while the window lasts
        resumable = any(o.startswith("pending") for o in outcomes.values())
        if resumable:
            self._mark_committed(txn, data)
            note = None
        else:
            note = self._shelve(txn, "recorded")
        self.step("readback", "Reading back where each member now sits")
        try:
            where = self._lanes()
        except Exception:  # noqa: BLE001 - recorded is recorded; only the read-back failed
            where = None
        rows = []
        for i, m in enumerate(data["members"]):
            lane = (where.get(m["item"]) or (None,))[0] if where is not None else None
            rows.append({"item": m["item"], "class": m.get("class"), "outcome": outcomes.get(i, "unknown"), "lane": lane})
        accepted = sum(1 for r in rows if r["outcome"] == "accepted")
        result = {"result": "done" if accepted == len(rows) else "partial", "members": rows, "txn": txn, "accepted": accepted,
                  "message": "%d of %d members accepted%s" % (accepted, len(rows), "" if where is not None else "; current locations unconfirmed")}
        if resumable:
            result["retry"] = retry
        if note:
            result["warning"] = note
        return result

    def _mark_committed(self, txn, data):
        if data.get("committed"):
            return
        data["committed"] = True
        _, _, meta = self._files(txn)
        tmp = meta.with_name(meta.name + ".tmp-%d" % time.time_ns())
        _write_new(tmp, json.dumps(data, sort_keys=True).encode())
        os.replace(tmp, meta)

    def _locked_txn(self, txn):
        if not isinstance(txn, str) or not TXN.fullmatch(txn):
            raise Stop("refused", "a transaction id (32 hex characters) is required")
        held = self._locks([])
        data = self._meta(txn)
        if data is None:
            self._release(held)
            raise Stop("refused", "no signed, unrecorded batch is waiting with that transaction id")
        try:
            held += self._locks([m["item"] for m in data.get("members") or () if isinstance(m, dict) and isinstance(m.get("item"), str)],
                                batch=False)
        except BaseException:
            self._release(held)
            raise
        return held, data

    def record_pending(self, txn):
        """Record a batch signed earlier (after a failed or partial recording). Never signs."""
        held, _ = self._locked_txn(txn)
        try:
            self._sweep()
            if not any(p["txn"] == txn for p in self.pending()):
                raise Stop("expired", "that batch can no longer be recorded (its window closed); its signature was destroyed and "
                           "the members are back on your desk")
            return self._record(txn)
        finally:
            self._release(held)

    def discard_pending(self, txn):
        """Destroy an unrecorded batch signature (a kept signature could be recorded later); the manifest is kept for the record."""
        held, data = self._locked_txn(txn)
        try:
            err = self._shelve(txn, "discarded", destroy_signature=True)
            if err:
                raise Stop("refused", err)
            if data.get("committed"):     # hamLife already holds the authority (Phase 1); only hamBay's copy is gone
                return {"result": "discarded", "message": "hamBay's copy of the batch signature was destroyed. hamLife already recorded "
                        "the batch; members it applied stay accepted, and hamBay will not resume the others"}
            return {"result": "discarded", "message": "the batch signature was destroyed; nothing was recorded from it"}
        finally:
            self._release(held)


def main(argv=None):
    p = argparse.ArgumentParser(prog="hambay-decide --batch", description=__doc__.split("\n")[0])
    p.add_argument("--batch", action="store_true", required=True)
    p.add_argument("--member", action="append", default=[], help="HOW:DIGEST:ITEM, HOW individual or bulk")
    p.add_argument("--record-pending", action="store_true")
    p.add_argument("--discard-pending", action="store_true")
    p.add_argument("--txn", default="")
    args = p.parse_args(argv)
    run = BatchCeremony()

    def on_term(signum, frame):  # honoured only before signing starts; signing and recording run to completion
        run.cancelled = True
    previous = signal.signal(signal.SIGTERM, on_term), signal.signal(signal.SIGINT, on_term)
    try:
        if args.record_pending:
            out = run.record_pending(args.txn)
        elif args.discard_pending:
            out = run.discard_pending(args.txn)
        else:
            out = run.perform([parse_member(s) for s in args.member])
    except Stop as stop:
        out = {"result": stop.result, "message": stop.message, **stop.extra}
    except Exception as exc:  # report, never hide
        out = {"result": "refused", "message": "unexpected error: %s" % type(exc).__name__}
    finally:
        signal.signal(signal.SIGTERM, previous[0])
        signal.signal(signal.SIGINT, previous[1])
    print(json.dumps(out, sort_keys=True), flush=True)
    return RESULTS.get(out["result"], 2)
