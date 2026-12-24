"""hambay-decide: the owner's decision ceremony for ONE inbox item. PROTECTED: owner review required for any change.

This is the only hamBay code that leads to a signature, and it adds no signing authority. It performs the
ceremony the owner already uses (decide-prepare, ssh-keygen through the 1Password agent, decide-record)
for exactly the item, decision and digest given on its command line:

    hambay-decide --item=ID --decision=accept|reject|defer --digest=SHA256 [--feedback=TEXT | --until=UTC]
    hambay-decide --item=ID --digest=SHA256 --record-pending     # record an already-signed decision; never re-signs
    hambay-decide --item=ID --digest=SHA256 --discard-pending    # set an unrecorded signature aside (moved, not deleted)
    hambay-decide --batch ...                                     # the batch acceptance ceremony: see batch_ceremony.py

1. Lock the item (a second ceremony for the same item is refused, not queued).
2. Refuse if an earlier signed decision for this item is still unrecorded (record it instead; never overwritten).
3. Re-read hamLife's inbox. Refuse if the item is no longer awaiting the owner ("settled") or its bundle
   digest differs from the one the owner was shown ("stale"). Nothing is prepared.
4. ``hamlife decide-prepare`` writes the payload (hamLife re-validates everything).
5. Read those bytes once and check every field is exactly the decision shown (schema, purpose, item, digest,
   decision, feedback, expiry, decided_by, seq, prev, signed_at). Any difference: refuse to sign.
6. Write the checked bytes to a private file (0600, in a 0700 hamBay directory, created exclusively, no
   symlinks). ``ssh-keygen -Y sign`` signs THAT file, with a cleared environment and the 1Password agent
   socket. hamLife's own prepared file is never signed, so nothing can be swapped in during approval.
7. Re-hash the private file and re-check it against the decision confirmed at signing (kept beside it as
   ``.meta.json``); on any difference it is quarantined in signed/rejected/ and never recorded. ``hamlife decide-record`` records THAT
   file and its signature. If recording fails, both are kept and can be recorded later (step 2).
8. Read back where the item now sits. Once recorded, the result is "done" even if the read-back fails.

The renderer never signs, never builds a shell string and cannot choose the programs run here: argv is
fixed below, the subprocesses get list argv (no shell) and a minimal environment, and the pilot checkout,
key, agent and ssh-keygen paths are constants. Progress and the result are JSON lines on stdout, one
object per line; the last line has a ``result`` key.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import source

NAMESPACE = "hamlife-acceptance-v1"
PUBKEY = Path.home() / ".config" / "hamlife" / "acceptance-signing.pub"
AGENT_SOCK = Path.home() / ".1password" / "agent.sock"
SYSTEM_PATH = "/run/current-system/sw/bin:/usr/bin:/bin"     # programs are resolved from here only, as accept.sh's system does
DECIDED_BY = "github-user:868634"                            # hamlife.queue.OWNER
OWNER_LANES = ("owner_decision", "ready_for_acceptance")
DECISIONS = ("accept", "reject", "defer")
MAX_ITEM = 64                                                # hamlife.decisions.parse
PAYLOAD_KEYS = frozenset({"schema", "purpose", "item", "digest", "decision", "seq", "prev", "feedback", "until", "decided_by", "signed_at"})
PREPARED = re.compile(r"^decision payload prepared for signing: (.+)$", re.M)
HEX64 = re.compile(r"[0-9a-f]{64}")
UNTIL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
SIGN_TIMEOUT = 300          # the owner may take a while to approve in 1Password
STEP_TIMEOUT = 120
MAX_PAYLOAD = 65536
ENV_PASS = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
            "GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")      # what hamlife and its gh client need; nothing else is inherited

# result codes (also the process exit status)
RESULTS = {"done": 0, "refused": 2, "busy": 3, "settled": 4, "stale": 5, "prepare_failed": 6, "mismatch": 7,
           "sign_failed": 8, "record_failed": 9, "cancelled": 10, "unreadable": 11, "pending_record": 12,
           "discarded": 0}


NO_AGENT = ("the 1Password SSH agent socket %s is missing, is not a socket, or is not owned by you (enable the agent); "
            "nothing was prepared or signed")


def agent_ok(path):
    """The agent socket exists, is a socket and is owned by us: accept-sign.sh's and batch-sign.sh's check before signing."""
    try:
        info = os.stat(path)
    except OSError:
        return False
    return stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()


class Stop(Exception):
    def __init__(self, result, message, **extra):
        super().__init__(message)
        self.result, self.message, self.extra = result, message, extra


def validate(item, decision, digest, feedback, until):
    """Refuse malformed requests before touching anything (hamLife validates again)."""
    if not isinstance(item, str) or not 1 <= len(item) <= MAX_ITEM or not item.isprintable():
        raise Stop("refused", "item id is not valid")
    if decision not in DECISIONS:
        raise Stop("refused", "decision must be accept, reject or defer")
    if not isinstance(digest, str) or not HEX64.fullmatch(digest):
        raise Stop("refused", "the digest the owner was shown is required (64 hex characters)")
    if feedback and (len(feedback) > 400 or not feedback.isprintable()):
        raise Stop("refused", "feedback must be one printable line of at most 400 characters")
    if decision == "reject" and not feedback:
        raise Stop("refused", "returning work needs feedback")
    if decision == "defer" and not (until and UNTIL.fullmatch(until)):
        raise Stop("refused", "deferral needs an expiry like 2027-01-31T09:00:00Z")
    if decision != "defer" and until:
        raise Stop("refused", "only a deferral carries an expiry")
    if decision == "accept" and feedback:
        raise Stop("refused", "acceptance carries no feedback")


def _private_dir(path):
    """Create (0700) or verify a directory owned by us, not a symlink, not group/world accessible."""
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Stop("refused", "private directory required: %s" % path)
    return path


def state_root(env=None):
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "hambay"


def lock_root(env=None):
    env = os.environ if env is None else env
    run = env.get("XDG_RUNTIME_DIR")
    return Path(run) / "hambay" if run else Path.home() / ".cache" / "hambay"


def _key(item):
    return hashlib.sha256(item.encode()).hexdigest()[:16]


META_EXT = ".meta.json"


def _pairs(item, root):
    folder = Path(root or state_root()) / "signed" / _key(item)
    try:
        return sorted(p for p in folder.iterdir() if p.name.endswith(".json") and not p.name.endswith(META_EXT))
    except OSError:
        return []


def _paths(payload):
    payload = Path(payload)
    return payload, Path(str(payload) + ".sig"), payload.with_name(payload.name[:-len(".json")] + META_EXT)


def pending(item, root=None):
    """An earlier signed-but-unrecorded decision for ``item``: {'payload', 'sig', 'meta', 'data'} or None. Read-only.

    ``data`` is the CONFIRMED decision stored when it was signed (decision, digest, feedback, until, sha256), never the
    payload file's current contents; ``record_pending`` re-checks the payload against it before anything is recorded."""
    for payload in _pairs(item, root):
        payload, sig, meta = _paths(payload)
        try:
            if any(p.is_symlink() for p in (payload, sig, meta)) or not sig.is_file():
                continue
            data = json.loads(_read(meta))
        except (OSError, ValueError, Stop):
            continue
        if isinstance(data, dict) and data.get("item") == item and HEX64.fullmatch(str(data.get("sha256", ""))):
            return {"payload": str(payload), "sig": str(sig), "meta": str(meta), "data": data}
    return None


def shelve(payload, why, root=None):
    """Move a signed pair (and its meta) out of the pending set into signed/<why>/<key>/; never overwrites. Returns
    None, or an error text the caller must surface."""
    payload, sig, meta = _paths(payload)
    try:
        dest = _private_dir(Path(root or state_root()) / "signed" / why / payload.parent.name)
        for p in (payload, sig, meta):
            if p.exists() or p.is_symlink():
                target = dest / p.name
                if target.exists() or target.is_symlink():
                    target = dest / ("%s.%d" % (p.name, time.time_ns()))
                os.rename(p, target)
        return None
    except (OSError, Stop) as exc:
        return "could not move the signed files to %s: %s" % (why, getattr(exc, "message", None) or exc)


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop("mismatch", "not a regular file: %s" % path)
        raw = f.read(MAX_PAYLOAD + 1)
    if len(raw) > MAX_PAYLOAD:
        raise Stop("mismatch", "payload too large")
    return raw


def check_payload(raw, item, decision, digest, feedback, until):
    """The exact payload hamLife prepared must be the decision the owner confirmed, field by field."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Stop("mismatch", "the prepared payload is not valid JSON; nothing was signed") from None
    if not isinstance(data, dict) or set(data) != PAYLOAD_KEYS:
        raise Stop("mismatch", "the prepared payload has unexpected fields; nothing was signed")
    want = {"schema": 1, "purpose": "owner-decision", "item": item, "decision": decision, "digest": digest,
            "feedback": feedback or "", "until": until or "", "decided_by": DECIDED_BY}
    wrong = sorted(k for k, v in want.items() if data.get(k) != v or type(data.get(k)) is not type(v))
    if not (type(data["seq"]) is int and data["seq"] >= 1):
        wrong.append("seq")
    if not (isinstance(data["prev"], str) and HEX64.fullmatch(data["prev"])):
        wrong.append("prev")
    if not (isinstance(data["signed_at"], str) and UNTIL.fullmatch(data["signed_at"])):
        wrong.append("signed_at")
    if wrong:
        raise Stop("mismatch", "the prepared payload differs from what you confirmed (%s); nothing was signed" % ", ".join(wrong))
    return data


class Ceremony:
    """One decision ceremony. Every effect goes through ``run`` (subprocess.run-like) and ``read_inbox``
    (returns a source.Snapshot), so tests drive it with fakes and never sign."""

    def __init__(self, pilot=None, run=subprocess.run, read_inbox=None, emit=None, python=None,
                 pubkey=PUBKEY, agent=AGENT_SOCK, lock_dir=None, state_dir=None, ssh_keygen=None, env=None):
        self.pilot = Path(pilot or source.DEFAULT_PILOT)
        self.run = run
        self.read_inbox = read_inbox or (lambda: source.read(self.pilot))
        self.emit = emit or (lambda doc: print(json.dumps(doc, sort_keys=True), flush=True))
        self.python = python or sys.executable
        self.pubkey, self.agent = Path(pubkey), Path(agent)
        self.lock_dir = Path(lock_dir) if lock_dir else lock_root()
        self.state_dir = Path(state_dir) if state_dir else state_root()
        self.ssh_keygen = ssh_keygen or shutil.which("ssh-keygen", path=SYSTEM_PATH)
        source_env = os.environ if env is None else env
        self.env = {k: source_env[k] for k in ENV_PASS if k in source_env}
        self.env["PATH"] = SYSTEM_PATH
        self.cancelled = False
        self.signing = False

    # -- helpers ---------------------------------------------------------------------------------------
    def step(self, name, text):
        self.emit({"step": name, "text": text, "at": int(time.time())})

    def check_cancel(self):
        if self.cancelled:
            raise Stop("cancelled", "cancelled before signing; nothing was signed or recorded")

    def _lock(self, item):
        folder = _private_dir(self.lock_dir)
        fd = os.open(folder / ("decide-%s.lock" % _key(item)), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise Stop("busy", "a decision for this item is already in progress") from None
        return fd

    def _where(self, item):
        snap = self.read_inbox()
        if not snap.ok:
            raise Stop("unreadable", "hamLife's inbox could not be read: %s" % snap.reason)
        for lane, items in snap.export["inbox"]["lanes"].items():
            for it in items:
                if isinstance(it, dict) and it.get("id") == item:
                    return lane, it
        return None, None

    def _hamlife(self, *args, timeout=STEP_TIMEOUT):
        return self.run([self.python, "-B", "-m", "hamlife", *args], cwd=str(self.pilot), env=self.env, capture_output=True,
                        timeout=timeout, check=False, stdin=subprocess.DEVNULL)

    @staticmethod
    def _err(proc):
        text = ((proc.stderr or b"") + b"\n" + (proc.stdout or b"")).decode("utf-8", "replace").strip()
        return (text.splitlines() or ["no output"])[0][:300]

    def sign_argv(self, payload):
        return [self.ssh_keygen, "-Y", "sign", "-U", "-f", str(self.pubkey), "-n", NAMESPACE, str(payload)]

    def sign_env(self):
        return {"PATH": SYSTEM_PATH, "HOME": str(Path.home()), "SSH_AUTH_SOCK": str(self.agent)}

    def _signed_dir(self, item):
        _private_dir(self.state_dir)
        _private_dir(self.state_dir / "signed")
        return _private_dir(self.state_dir / "signed" / _key(item))

    def _record(self, item, payload, sig, expect_sha, confirmed):
        """Re-check exactly ``payload`` against the hash and fields confirmed at signing, then record it with ``sig``.
        Any difference quarantines the pair (never recorded, never pending again). Never raises after hamLife recorded."""
        try:
            raw = _read(payload)
            if hashlib.sha256(raw).hexdigest() != expect_sha:
                raise Stop("mismatch", "hash")
            check_payload(raw, item, confirmed["decision"], confirmed["digest"], confirmed["feedback"], confirmed["until"])
            if not Path(sig).is_file() or Path(sig).is_symlink():
                raise Stop("mismatch", "signature")
        except (Stop, OSError, KeyError):
            err = shelve(payload, "rejected", self.state_dir)
            raise Stop("mismatch", "signed but NOT recorded: the signed file changed after it was checked, so nothing was recorded. "
                       "The pair was quarantined%s." % (" (%s)" % err if err else ""), payload=str(payload)) from None
        self.step("record", "hamLife is verifying your signature and recording the decision")
        retry = ["hambay-decide", "--item=%s" % item, "--digest=%s" % confirmed["digest"], "--record-pending"]
        try:
            proc = self._hamlife("decide-record", item, "--payload=%s" % payload, "--sig=%s" % sig)
        except subprocess.TimeoutExpired:
            raise Stop("record_failed", "hamLife did not answer within %d s while recording; it may or may not have recorded it. "
                       "Refresh: if the item is still waiting, use Record now." % STEP_TIMEOUT,
                       retry=retry, payload=str(payload), sig=str(sig)) from None
        if proc.returncode != 0:
            raise Stop("record_failed", "signed, but hamLife did not record it: %s" % self._err(proc),
                       retry=retry, payload=str(payload), sig=str(sig))
        note = shelve(payload, "recorded", self.state_dir)
        self.step("confirm", "Reading back where the item now sits")
        try:
            lane, it = self._where(item)
        except Exception:  # noqa: BLE001 - recorded is recorded; only the read-back failed
            lane, it = None, None
        out = {"result": "done", "message": "recorded" if lane else "recorded; current location unconfirmed", "lane": lane,
               "reason": (it or {}).get("reason")}
        if note:
            out["warning"] = note
        return out

    # -- the ceremony ----------------------------------------------------------------------------------
    def perform(self, item, decision, digest, feedback="", until=""):
        validate(item, decision, digest, feedback, until)
        fd = self._lock(item)
        try:
            return self._perform(item, decision, digest, feedback, until)
        finally:
            os.close(fd)

    def _archive_if_stale(self, item, found):
        """A waiting pair whose item is settled, gone or changed can never be recorded: archive it (with a log line)."""
        lane, it = self._where(item)
        if lane in OWNER_LANES and it.get("digest") == found["data"].get("digest"):
            return lane, it, False
        why = "already settled" if lane not in OWNER_LANES else "the item changed since it was signed"
        err = shelve(found["payload"], "stale", self.state_dir)
        if err:
            raise Stop("refused", "an old signature for this item could not be archived (%s); %s" % (why, err))
        self.step("archive", "An old, unrecordable signature for this item was archived (%s)" % why)
        return lane, it, True

    def record_pending(self, item, digest):
        """Record an earlier signed decision for ``item`` (after a failed recording). Never signs. The payload must still
        hash to what was checked at signing and match the decision confirmed then; otherwise it is quarantined."""
        if not isinstance(item, str) or not 1 <= len(item) <= MAX_ITEM or not HEX64.fullmatch(digest or ""):
            raise Stop("refused", "item and digest are required")
        fd = self._lock(item)
        try:
            found = pending(item, self.state_dir)
            if found is None:
                raise Stop("refused", "no signed, unrecorded decision is waiting for this item")
            if found["data"].get("digest") != digest:
                raise Stop("stale", "the waiting signature is for a different version of this item; it was not recorded")
            self.step("check", "Checking the item is still awaiting you, unchanged")
            lane, it, archived = self._archive_if_stale(item, found)
            if archived:
                raise Stop("settled" if lane not in OWNER_LANES else "stale",
                           "the waiting signature can no longer apply (the item is %s); it was archived, nothing was recorded"
                           % ("settled" if lane not in OWNER_LANES else "changed"))
            return self._record(item, found["payload"], found["sig"], found["data"]["sha256"], found["data"])
        finally:
            os.close(fd)

    def discard_pending(self, item):
        """Set aside a waiting signature without recording it (it moves to signed/discarded/; nothing is deleted)."""
        if not isinstance(item, str) or not 1 <= len(item) <= MAX_ITEM:
            raise Stop("refused", "item is required")
        fd = self._lock(item)
        try:
            found = pending(item, self.state_dir)
            if found is None:
                raise Stop("refused", "no signed, unrecorded decision is waiting for this item")
            err = shelve(found["payload"], "discarded", self.state_dir)
            if err:
                raise Stop("refused", err)
            return {"result": "discarded", "message": "the old signature was set aside; nothing was recorded"}
        finally:
            os.close(fd)

    def _perform(self, item, decision, digest, feedback, until):
        from . import batch_ceremony    # imported here: the batch ceremony imports this module
        for batch in batch_ceremony.BatchCeremony(pilot=self.pilot, state_dir=self.state_dir, lock_dir=self.lock_dir).pending():
            if any(isinstance(m, dict) and m.get("item") == item for m in batch["data"].get("members") or ()):
                raise Stop("pending_record", "a batch you signed that includes this item is not recorded yet; resume or destroy it from the "
                           "summary desk first (nothing new was started)", txn=batch["txn"])
        waiting = pending(item, self.state_dir)
        if waiting is not None:
            _, _, archived = self._archive_if_stale(item, waiting)
            if not archived:
                d = waiting["data"]
                raise Stop("pending_record", "an earlier signed decision for this item is not recorded yet; review and record it, or "
                           "discard it, first (nothing new was started)", decision=d.get("decision"), feedback=d.get("feedback"),
                           until=d.get("until"), digest=d.get("digest"))
        if not self.ssh_keygen:
            raise Stop("refused", "ssh-keygen not found in %s" % SYSTEM_PATH)
        if not agent_ok(self.agent):
            raise Stop("refused", NO_AGENT % self.agent)
        self.step("check", "Checking the item is still awaiting you, unchanged")
        lane, it = self._where(item)
        if lane is None:
            raise Stop("settled", "the item is no longer in hamLife's inbox")
        if lane not in OWNER_LANES:
            raise Stop("settled", "already settled: %s" % (it.get("reason") or lane), lane=lane)
        if it.get("digest") != digest:
            raise Stop("stale", "the item changed since you looked at it; review it again", current=it.get("digest"))
        self.check_cancel()

        self.step("prepare", "hamLife is writing the exact decision payload")
        args = ["decide-prepare", item, "--decision=%s" % decision]
        if feedback:
            args.append("--feedback=%s" % feedback)
        if until:
            args.append("--until=%s" % until)
        try:
            proc = self._hamlife(*args)
        except subprocess.TimeoutExpired:
            raise Stop("prepare_failed", "hamLife did not finish preparing within %d s; nothing was signed" % STEP_TIMEOUT) from None
        m = PREPARED.search((proc.stdout or b"").decode("utf-8", "replace"))
        if proc.returncode != 0 or not m:
            raise Stop("prepare_failed", "hamLife refused to prepare it: %s" % self._err(proc))
        try:
            raw = _read(m.group(1).strip())
        except OSError:
            raise Stop("mismatch", "the prepared payload could not be read; nothing was signed") from None
        check_payload(raw, item, decision, digest, feedback, until)
        sha = hashlib.sha256(raw).hexdigest()
        self.check_cancel()

        # sign a private copy of exactly the checked bytes, never hamLife's file
        folder = self._signed_dir(item)
        payload = folder / ("%s-%s.json" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), sha[:12]))
        payload, sig, meta = _paths(payload)
        confirmed = {"item": item, "decision": decision, "digest": digest, "feedback": feedback or "", "until": until or "",
                     "sha256": sha, "signed_at": int(time.time())}
        for path, data in ((payload, raw), (meta, json.dumps(confirmed, sort_keys=True).encode())):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                os.fsync(fd)
            finally:
                os.close(fd)
        self.step("sign", "1Password should ask you to approve this signature: %s %s" % (decision, item))
        self.signing = True
        try:
            proc = self.run(self.sign_argv(payload), env=self.sign_env(), capture_output=True, timeout=SIGN_TIMEOUT,
                            check=False, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            proc = None
        finally:
            self.signing = False
        if proc is None or proc.returncode != 0 or not sig.is_file() or sig.is_symlink():
            for p in (payload, sig, meta):
                try:
                    if p.is_file() and not p.is_symlink():
                        p.unlink()   # unsigned: nothing to keep
                except OSError:
                    pass
            raise Stop("sign_failed", "not signed (declined, timed out or the agent was unavailable); nothing was recorded",
                       detail=self._err(proc) if proc is not None else "timed out")
        return self._record(item, payload, sig, sha, confirmed)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if "--batch" in argv:      # the batch acceptance ceremony is its own protected module, with its own argv (batch_ceremony.py)
        from . import batch_ceremony
        return batch_ceremony.main(argv)
    p = argparse.ArgumentParser(prog="hambay-decide", description=__doc__.split("\n")[0])
    p.add_argument("--item", required=True)
    p.add_argument("--decision", choices=DECISIONS)
    p.add_argument("--digest", required=True)
    p.add_argument("--feedback", default="")
    p.add_argument("--until", default="")
    p.add_argument("--record-pending", action="store_true")
    p.add_argument("--discard-pending", action="store_true")
    args = p.parse_args(argv)
    ceremony = Ceremony()

    def on_term(signum, frame):  # cancel is honoured only before signing starts; signing and recording run to completion
        ceremony.cancelled = True
    previous = signal.signal(signal.SIGTERM, on_term), signal.signal(signal.SIGINT, on_term)
    try:
        if args.record_pending:
            out = ceremony.record_pending(args.item, args.digest)
        elif args.discard_pending:
            out = ceremony.discard_pending(args.item)
        elif args.decision is None:
            raise Stop("refused", "decision is required")
        else:
            out = ceremony.perform(args.item, args.decision, args.digest, args.feedback, args.until)
    except Stop as stop:
        out = {"result": stop.result, "message": stop.message, **stop.extra}
    except Exception as exc:  # report, never hide
        out = {"result": "refused", "message": "unexpected error: %s" % type(exc).__name__}
    finally:
        signal.signal(signal.SIGTERM, previous[0])
        signal.signal(signal.SIGINT, previous[1])
    print(json.dumps(out, sort_keys=True), flush=True)
    return RESULTS.get(out["result"], 2)


if __name__ == "__main__":
    sys.exit(main())
