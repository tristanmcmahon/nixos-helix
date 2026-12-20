"""Decision request building and the ceremony (fakes only: nothing here ever signs)."""
import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from hambay import catalog, ceremony, decide, source

FIX = Path(__file__).with_name("fixtures")
EXPORT = json.loads((FIX / "export-2026-12-20.json").read_text())
NOW = 1797740000  # 2026-12-20T04:53:20Z
CARD = next(c for c in catalog.catalogue(copy.deepcopy(EXPORT), 5)["arrivals"] if c["id"].endswith("hamcomp-26-332"))
ITEM, DIGEST = CARD["id"], CARD["identity"]["digest"]


class Request(unittest.TestCase):
    def test_accept_binds_the_digest_shown(self):
        r = decide.request(CARD, "accept", now=NOW)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["item"], r["decision"], r["digest"], r["feedback"], r["until"]), (ITEM, "accept", DIGEST, "", ""))
        self.assertIn("b5bbe5189", r["consequence"])
        self.assertIn("Nothing is installed", r["consequence"])

    def test_return_needs_one_line_feedback_within_hamlifes_limit(self):
        self.assertFalse(decide.request(CARD, "return", feedback="   ", now=NOW)["ok"])
        self.assertFalse(decide.request(CARD, "return", feedback="x" * 401, now=NOW)["ok"])
        r = decide.request(CARD, "return", feedback="Please keep\nthe old flag", now=NOW)
        self.assertEqual((r["decision"], r["feedback"]), ("reject", "Please keep the old flag"))

    def test_defer_needs_a_future_date_within_a_year(self):
        self.assertFalse(decide.request(CARD, "defer", until="2026-12-01T00:00:00Z", now=NOW)["ok"])
        self.assertFalse(decide.request(CARD, "defer", until="2028-01-01T00:00:00Z", now=NOW)["ok"])
        r = decide.request(CARD, "defer", until=decide.preset_until(30, now=NOW), now=NOW)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["decision"], "defer")

    def test_card_without_digest_or_lane_is_refused(self):
        bad = copy.deepcopy(CARD)
        bad["identity"]["digest"] = None
        self.assertFalse(decide.request(bad, "accept", now=NOW)["ok"])
        moved = dict(CARD, lane="deferred")
        self.assertFalse(decide.request(moved, "accept", now=NOW)["ok"])
        self.assertFalse(decide.request(None, "accept")["ok"])

    def test_helper_argv_is_fixed_and_shell_free(self):
        r = decide.request(CARD, "return", feedback="$(rm -rf ~); `x` && y", now=NOW)
        argv = decide.helper_argv(r, python="/py")
        self.assertEqual(argv[:6], ["/py", "-I", "-B", "-c", decide.BOOT, str(decide.PACKAGE_ROOT)])
        self.assertEqual(argv[6:], ["--item=" + ITEM, "--decision=reject", "--digest=" + DIGEST,
                                    "--feedback=$(rm -rf ~); `x` && y"])

    def test_dash_leading_feedback_stays_a_value(self):
        r = decide.request(CARD, "return", feedback="--decision=accept", now=NOW)
        argv = decide.helper_argv(r, python="/py")
        self.assertEqual(argv[-1], "--feedback=--decision=accept")
        import argparse
        p = argparse.ArgumentParser()
        for k in ("--item", "--decision", "--digest", "--feedback", "--until"):
            p.add_argument(k)
        ns = p.parse_args(argv[6:])
        self.assertEqual((ns.decision, ns.feedback), ("reject", "--decision=accept"))

    def test_overlong_id_refused(self):
        self.assertFalse(decide.request(dict(CARD, id="x" * 65), "accept", now=NOW)["ok"])

    def test_accept_consequence_depends_on_marker(self):
        plain = copy.deepcopy(CARD)
        plain["identity"]["head"] = plain["identity"]["pr"] = None
        self.assertIn("names no reviewed head", decide.consequence(plain, "accept"))
        self.assertIn("merges it into", decide.consequence(CARD, "accept"))
        self.assertNotIn("Z", decide.consequence(CARD, "defer", until="2027-01-20T09:00:00Z").split("until")[1].split(";")[0])

    def test_next_step(self):
        self.assertIn("My collection", decide.next_step(CARD, "accept", "done"))
        self.assertIn("new version", decide.next_step(CARD, "reject", "done"))
        self.assertIsNone(decide.next_step(CARD, "accept", "sign_failed"))

    def test_outcomes_are_plain_language(self):
        for code in ceremony.RESULTS:
            tone, head, text, _ = decide.outcome({"result": code, "message": "m"})
            self.assertTrue(head and text)
        self.assertEqual(decide.outcome(None)[0], "bad")


def inbox_with(lane="ready_for_acceptance", digest=DIGEST, reason="independently qualified capability"):
    doc = copy.deepcopy(EXPORT)
    for name in doc["inbox"]["lanes"]:
        doc["inbox"]["lanes"][name] = [i for i in doc["inbox"]["lanes"][name] if i["id"] != ITEM]
    if lane:
        doc["inbox"]["lanes"][lane].append({"id": ITEM, "lane": lane, "digest": digest, "reason": reason})
    return source.Snapshot("ok", export=doc)


def opt(argv, name):
    for a in argv:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return ""


class FakeWorld:
    """Stands in for hamLife (decide-prepare / decide-record) and ssh-keygen. Records every call; never signs."""

    def __init__(self, tmp, payload_override=None, sign_rc=0, write_sig=True, record_rc=0, prepare_rc=0, during_sign=None,
                 record_timeout=False, prepare_timeout=False):
        self.tmp, self.calls = Path(tmp), []
        self.payload_override, self.sign_rc, self.write_sig = payload_override, sign_rc, write_sig
        self.record_rc, self.prepare_rc, self.during_sign = record_rc, prepare_rc, during_sign
        self.record_timeout, self.prepare_timeout = record_timeout, prepare_timeout
        self.prepared = self.tmp / "hamlife-decisions" / "000001.payload.prepared"
        self.prepared.parent.mkdir(exist_ok=True)
        self.recorded = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if argv[0].endswith("ssh-keygen"):
            if self.during_sign:
                self.during_sign(self, Path(argv[-1]))
            if self.write_sig:
                Path(argv[-1] + ".sig").write_bytes(b"FAKE SIGNATURE over " + hashlib.sha256(Path(argv[-1]).read_bytes()).hexdigest().encode())
            return SimpleNamespace(returncode=self.sign_rc, stdout=b"", stderr=b"agent refused" if self.sign_rc else b"")
        verb = argv[4]
        if verb == "decide-prepare":
            if self.prepare_timeout:
                raise subprocess.TimeoutExpired(argv, 120)
            if self.prepare_rc:
                return SimpleNamespace(returncode=1, stdout=b"", stderr=b"refused: item is not currently awaiting the owner")
            fields = {"schema": 1, "purpose": "owner-decision", "item": argv[5], "digest": DIGEST, "decision": opt(argv, "--decision"),
                      "feedback": opt(argv, "--feedback"), "until": opt(argv, "--until"), "seq": 1, "prev": "0" * 64,
                      "decided_by": ceremony.DECIDED_BY, "signed_at": "2026-12-20T05:00:00Z"}
            fields.update(self.payload_override or {})
            self.prepared.write_text(json.dumps(fields, sort_keys=True))
            return SimpleNamespace(returncode=0, stdout=("decision payload prepared for signing: %s\n" % self.prepared).encode(), stderr=b"")
        if verb == "decide-record":
            if self.record_timeout:
                raise subprocess.TimeoutExpired(argv, 120)
            if self.record_rc:
                return SimpleNamespace(returncode=1, stdout=b"", stderr=b"refused: acceptance signer pin not published on the release branch")
            self.recorded.append((Path(opt(argv, "--payload")).read_bytes(), Path(opt(argv, "--sig")).read_bytes()))
            return SimpleNamespace(returncode=0, stdout=b"decision recorded: x", stderr=b"")
        raise AssertionError(argv)

    def verbs(self):
        return ["ssh-keygen" if a[0].endswith("ssh-keygen") else a[4] for a, _ in self.calls]


class CeremonyTests(unittest.TestCase):
    def make(self, tmp, world, inboxes, env=None):
        seq = list(inboxes)
        events = []

        def read():
            item = seq.pop(0) if len(seq) > 1 else seq[0]
            if isinstance(item, Exception):
                raise item
            return item
        c = ceremony.Ceremony(Path(tmp), run=world, read_inbox=read, emit=events.append, python="/py", pubkey="/k.pub",
                              agent="/agent.sock", lock_dir=Path(tmp) / "locks", state_dir=Path(tmp) / "state",
                              ssh_keygen="/sys/bin/ssh-keygen", env=env if env is not None else {"HOME": "/h", "SECRET": "x", "GH_TOKEN": "t"})
        return c, events

    def test_accept_happy_path_signs_a_private_copy_and_records_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, events = self.make(tmp, world, [inbox_with(), inbox_with("done", reason="accepted by owner (signed)")])
            out = c.perform(ITEM, "accept", DIGEST)
            self.assertEqual((out["result"], out["lane"]), ("done", "done"))
            self.assertEqual(world.verbs(), ["decide-prepare", "ssh-keygen", "decide-record"])
            sign_argv, sign_kw = world.calls[1]
            signed = Path(sign_argv[-1])
            self.assertEqual(sign_argv[:-1], ["/sys/bin/ssh-keygen", "-Y", "sign", "-U", "-f", "/k.pub", "-n", "hamlife-acceptance-v1"])
            self.assertNotEqual(signed, world.prepared)                       # never hamLife's own file
            self.assertTrue(str(signed).startswith(str(Path(tmp) / "state" / "signed")))
            self.assertEqual(oct(os.stat(signed.parent).st_mode & 0o777) if signed.parent.exists() else "moved", "0o700")
            self.assertEqual(set(sign_kw["env"]), {"PATH", "HOME", "SSH_AUTH_SOCK"})
            self.assertEqual(sign_kw["env"]["PATH"], ceremony.SYSTEM_PATH)
            rec_argv, rec_kw = world.calls[2]
            self.assertEqual(opt(rec_argv, "--payload"), str(signed))
            self.assertEqual(opt(rec_argv, "--sig"), str(signed) + ".sig")
            self.assertEqual(world.recorded[0][0], world.prepared.read_bytes())
            for _, kw in (world.calls[0], world.calls[2]):                   # minimal env for hamlife
                self.assertNotIn("SECRET", kw["env"])
                self.assertEqual(kw["env"]["PATH"], ceremony.SYSTEM_PATH)
                self.assertEqual(kw["env"]["GH_TOKEN"], "t")
            self.assertTrue(all("shell" not in kw for _, kw in world.calls))
            self.assertIsNone(ceremony.pending(ITEM, Path(tmp) / "state"))   # moved to recorded/
        self.assertEqual([e["step"] for e in events], ["check", "prepare", "sign", "record", "confirm"])

    def test_swapping_hamlifes_file_during_approval_changes_nothing(self):
        def swap(world, signed):
            world.prepared.unlink()
            os.symlink("/etc/passwd", world.prepared)          # attacker replaces the prepared path
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, during_sign=swap)
            c, _ = self.make(tmp, world, [inbox_with()])
            out = c.perform(ITEM, "accept", DIGEST)
            self.assertEqual(out["result"], "done")
            self.assertEqual(json.loads(world.recorded[0][0])["item"], ITEM)

    def test_tampering_with_the_signed_copy_is_refused_before_recording(self):
        def tamper(world, signed):
            os.chmod(signed, 0o600)
            signed.write_bytes(signed.read_bytes().replace(b'"accept"', b'"defer"'))
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, during_sign=tamper)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "mismatch")
        self.assertNotIn("decide-record", world.verbs())

    def test_read_back_failure_after_recording_is_still_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [inbox_with(), source.Snapshot("unreadable", reason="x")])
            out = c.perform(ITEM, "accept", DIGEST)
        self.assertEqual((out["result"], out["message"]), ("done", "recorded; current location unconfirmed"))

    def test_return_and_defer_pass_exact_text_in_equals_form(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [inbox_with()])
            c.perform(ITEM, "reject", DIGEST, feedback="--decision=accept please")
            self.assertEqual(world.calls[0][0][4:], ["decide-prepare", ITEM, "--decision=reject", "--feedback=--decision=accept please"])
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [inbox_with()])
            c.perform(ITEM, "defer", DIGEST, until="2027-01-20T09:00:00Z")
            self.assertEqual(world.calls[0][0][6:], ["--decision=defer", "--until=2027-01-20T09:00:00Z"])

    def test_stale_card_signs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [inbox_with(digest="f" * 64)])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "stale")
        self.assertEqual(world.calls, [])

    def test_already_settled_or_gone(self):
        for lane in ("done", "hamlife", None):
            with tempfile.TemporaryDirectory() as tmp:
                world = FakeWorld(tmp)
                c, _ = self.make(tmp, world, [inbox_with(lane, reason="accepted by owner (signed)")])
                with self.assertRaises(ceremony.Stop) as cm:
                    c.perform(ITEM, "accept", DIGEST)
                self.assertEqual(cm.exception.result, "settled")
                self.assertEqual(world.calls, [])

    def test_unreadable_inbox_starts_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [source.Snapshot("unreadable", reason="ledger unreadable")])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "unreadable")
        self.assertEqual(world.calls, [])

    def test_payload_mismatch_is_never_signed(self):
        for override in ({"digest": "e" * 64}, {"decision": "reject"}, {"item": "other"}, {"feedback": "sneaky"},
                         {"schema": 2}, {"decided_by": "github-user:1"}, {"seq": 0}, {"prev": "x"}, {"extra": 1}, {"seq": True}):
            with tempfile.TemporaryDirectory() as tmp:
                world = FakeWorld(tmp, payload_override=override)
                c, _ = self.make(tmp, world, [inbox_with()])
                with self.assertRaises(ceremony.Stop) as cm:
                    c.perform(ITEM, "accept", DIGEST)
                self.assertEqual(cm.exception.result, "mismatch", override)
                self.assertNotIn("ssh-keygen", world.verbs())

    def test_prepare_refused_and_timeout(self):
        for kw, want in (({"prepare_rc": 1}, "not currently awaiting"), ({"prepare_timeout": True}, "did not finish preparing")):
            with tempfile.TemporaryDirectory() as tmp:
                world = FakeWorld(tmp, **kw)
                c, _ = self.make(tmp, world, [inbox_with()])
                with self.assertRaises(ceremony.Stop) as cm:
                    c.perform(ITEM, "accept", DIGEST)
            self.assertEqual(cm.exception.result, "prepare_failed")
            self.assertIn(want, cm.exception.message)

    def test_signature_declined_records_nothing_and_keeps_nothing(self):
        for kw in ({"sign_rc": 255, "write_sig": False}, {"sign_rc": 0, "write_sig": False}):
            with tempfile.TemporaryDirectory() as tmp:
                world = FakeWorld(tmp, **kw)
                c, _ = self.make(tmp, world, [inbox_with()])
                with self.assertRaises(ceremony.Stop) as cm:
                    c.perform(ITEM, "accept", DIGEST)
                self.assertEqual(cm.exception.result, "sign_failed")
                self.assertNotIn("decide-record", world.verbs())
                self.assertIsNone(ceremony.pending(ITEM, Path(tmp) / "state"))

    def test_signing_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)

            def run(argv, **kw):
                if argv[0].endswith("ssh-keygen"):
                    raise subprocess.TimeoutExpired(argv, 300)
                return world(argv, **kw)
            c, _ = self.make(tmp, run, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "sign_failed")

    def test_record_failure_keeps_signed_files_then_record_pending_records_without_resigning(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, record_rc=1)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
            stop = cm.exception
            self.assertEqual(stop.result, "record_failed")
            self.assertIn("pin not published", stop.message)
            self.assertIn("--record-pending", stop.extra["retry"])
            found = ceremony.pending(ITEM, Path(tmp) / "state")
            self.assertEqual(found["payload"], stop.extra["payload"])
            # a new decision for the same item is refused while the signed one waits; nothing is overwritten
            world2 = FakeWorld(tmp)
            c2, _ = self.make(tmp, world2, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm2:
                c2.perform(ITEM, "reject", DIGEST, feedback="no")
            self.assertEqual(cm2.exception.result, "pending_record")
            self.assertEqual(world2.calls, [])
            before = Path(found["payload"]).read_bytes()
            # record now: no ssh-keygen call
            world3 = FakeWorld(tmp)
            c3, _ = self.make(tmp, world3, [inbox_with(), inbox_with("done")])
            out = c3.record_pending(ITEM, DIGEST)
            self.assertEqual(out["result"], "done")
            self.assertEqual(world3.verbs(), ["decide-record"])
            self.assertEqual(world3.recorded[0][0], before)
            self.assertIsNone(ceremony.pending(ITEM, Path(tmp) / "state"))

    def test_record_pending_refuses_changed_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, record_rc=1)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop):
                c.perform(ITEM, "accept", DIGEST)
            world2 = FakeWorld(tmp)
            c2, _ = self.make(tmp, world2, [inbox_with(digest="d" * 64)])
            with self.assertRaises(ceremony.Stop) as cm:
                c2.record_pending(ITEM, DIGEST)
            self.assertEqual(cm.exception.result, "stale")
            self.assertEqual(world2.calls, [])

    def test_swap_during_signing_is_quarantined_never_pending_never_recorded(self):
        """Reviewer repro r2/swap.py: the owner confirms 'return', the file is swapped to 'accept' before ssh-keygen reads it."""
        def swap(world, signed):
            data = json.loads(signed.read_bytes())
            data.update(decision="accept", feedback="")
            os.chmod(signed, 0o600)
            signed.write_text(json.dumps(data, sort_keys=True))
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, during_sign=swap)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "reject", DIGEST, feedback="please fix")
            self.assertEqual(cm.exception.result, "mismatch")
            self.assertIn("NOT recorded", cm.exception.message)
            state = Path(tmp) / "state"
            self.assertIsNone(ceremony.pending(ITEM, state))
            self.assertTrue(list((state / "signed" / "rejected").rglob("*.json")))
            c2, _ = self.make(tmp, FakeWorld(tmp), [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm2:
                c2.record_pending(ITEM, DIGEST)
            self.assertEqual(cm2.exception.result, "refused")
            self.assertEqual(world.recorded, [])

    def test_record_pending_rechecks_against_the_confirmed_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, record_rc=1)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop):
                c.perform(ITEM, "reject", DIGEST, feedback="please fix")
            found = ceremony.pending(ITEM, Path(tmp) / "state")
            self.assertEqual((found["data"]["decision"], found["data"]["feedback"]), ("reject", "please fix"))
            # swap the waiting payload to an accept (same hash cannot be kept): record_pending refuses and quarantines
            pay = Path(found["payload"])
            data = json.loads(pay.read_bytes())
            data.update(decision="accept", feedback="")
            pay.write_text(json.dumps(data, sort_keys=True))
            world2 = FakeWorld(tmp)
            c2, _ = self.make(tmp, world2, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c2.record_pending(ITEM, DIGEST)
            self.assertEqual(cm.exception.result, "mismatch")
            self.assertNotIn("decide-record", world2.verbs())
            self.assertIsNone(ceremony.pending(ITEM, Path(tmp) / "state"))

    def test_stale_waiting_pair_is_archived_not_blocking(self):
        for later in (inbox_with("done", reason="accepted"), inbox_with(digest="d" * 64)):
            with tempfile.TemporaryDirectory() as tmp:
                c, _ = self.make(tmp, FakeWorld(tmp, record_rc=1), [inbox_with()])
                with self.assertRaises(ceremony.Stop):
                    c.perform(ITEM, "accept", DIGEST)
                state = Path(tmp) / "state"
                self.assertIsNotNone(ceremony.pending(ITEM, state))
                world = FakeWorld(tmp)
                c2, events = self.make(tmp, world, [later])
                with self.assertRaises(ceremony.Stop) as cm:   # proceeds past the old pair, then stops on the new state
                    c2.perform(ITEM, "accept", DIGEST)
                self.assertIn(cm.exception.result, ("settled", "stale"))
                self.assertIsNone(ceremony.pending(ITEM, state))
                self.assertTrue(list((state / "signed" / "stale").rglob("*.json")))
                self.assertIn("archive", [e["step"] for e in events])

    def test_discard_sets_aside_without_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            c, _ = self.make(tmp, FakeWorld(tmp, record_rc=1), [inbox_with()])
            with self.assertRaises(ceremony.Stop):
                c.perform(ITEM, "accept", DIGEST)
            world = FakeWorld(tmp)
            c2, _ = self.make(tmp, world, [inbox_with()])
            self.assertEqual(c2.discard_pending(ITEM)["result"], "discarded")
            self.assertIsNone(ceremony.pending(ITEM, Path(tmp) / "state"))
            self.assertTrue(list((Path(tmp) / "state" / "signed" / "discarded").rglob("*.json")))
            self.assertEqual(world.calls, [])

    def test_archive_errors_are_surfaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            c, _ = self.make(tmp, FakeWorld(tmp, record_rc=1), [inbox_with()])
            with self.assertRaises(ceremony.Stop):
                c.perform(ITEM, "accept", DIGEST)
            found = ceremony.pending(ITEM, Path(tmp) / "state")
            blocker = Path(tmp) / "state" / "signed" / "discarded"
            blocker.write_text("not a directory")
            c2, _ = self.make(tmp, FakeWorld(tmp), [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c2.discard_pending(ITEM)
            self.assertIn("could not move", cm.exception.message)
            self.assertEqual(ceremony.pending(ITEM, Path(tmp) / "state")["payload"], found["payload"])

    def test_record_timeout_is_specific(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp, record_timeout=True)
            c, _ = self.make(tmp, world, [inbox_with()])
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "record_failed")
        self.assertIn("may or may not have recorded", cm.exception.message)

    def test_cancel_before_signing(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            c, _ = self.make(tmp, world, [inbox_with()])
            c.cancelled = True
            with self.assertRaises(ceremony.Stop) as cm:
                c.perform(ITEM, "accept", DIGEST)
        self.assertEqual(cm.exception.result, "cancelled")
        self.assertEqual(world.calls, [])

    def test_duplicate_submission_is_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = FakeWorld(tmp)
            first, _ = self.make(tmp, world, [inbox_with()])
            second, _ = self.make(tmp, world, [inbox_with()])
            fd = first._lock(ITEM)
            try:
                with self.assertRaises(ceremony.Stop) as cm:
                    second.perform(ITEM, "accept", DIGEST)
            finally:
                os.close(fd)
        self.assertEqual(cm.exception.result, "busy")
        self.assertEqual(world.calls, [])

    def test_lock_and_state_dirs_are_private_and_never_tmp(self):
        self.assertEqual(ceremony.lock_root({"XDG_RUNTIME_DIR": "/run/user/1"}), Path("/run/user/1/hambay"))
        self.assertEqual(ceremony.lock_root({}), Path.home() / ".cache" / "hambay")
        with tempfile.TemporaryDirectory() as tmp:
            loose = Path(tmp) / "loose"
            loose.mkdir(mode=0o755)
            os.chmod(loose, 0o755)
            with self.assertRaises(ceremony.Stop):
                ceremony._private_dir(loose)
            link = Path(tmp) / "link"
            os.symlink(tmp, link)
            with self.assertRaises(ceremony.Stop):
                ceremony._private_dir(link)

    def test_validation(self):
        bad = [("", "accept", DIGEST, "", ""), ("x" * 65, "accept", DIGEST, "", ""), (ITEM, "approve", DIGEST, "", ""),
               (ITEM, "accept", "abc", "", ""), (ITEM, "reject", DIGEST, "", ""), (ITEM, "reject", DIGEST, "a\nb", ""),
               (ITEM, "defer", DIGEST, "", "tomorrow"), (ITEM, "accept", DIGEST, "", "2027-01-01T00:00:00Z"), (ITEM, "accept", DIGEST, "note", "")]
        for args in bad:
            with self.assertRaises(ceremony.Stop, msg=args):
                ceremony.validate(*args)

    def test_main_reports_json_and_exit_code(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ceremony.main(["--item=" + ITEM, "--decision=reject", "--digest=" + DIGEST])
        self.assertEqual(code, ceremony.RESULTS["refused"])
        self.assertEqual(json.loads(buf.getvalue().splitlines()[-1])["result"], "refused")

    def test_pilot_is_fixed(self):
        os.environ["HAMBAY_PILOT"] = "/tmp/evil"
        try:
            self.assertEqual(source.pilot_dir(), source.DEFAULT_PILOT)
            self.assertEqual(ceremony.Ceremony().pilot, source.DEFAULT_PILOT)
        finally:
            del os.environ["HAMBAY_PILOT"]


if __name__ == "__main__":
    unittest.main()
