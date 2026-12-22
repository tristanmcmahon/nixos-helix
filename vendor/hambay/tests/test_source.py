"""The read-only adapter: fixed argv, bounded output, and failures that are never an empty inbox."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from hambay import source

FIX = Path(__file__).with_name("fixtures")
EXPORT = (FIX / "export-2026-12-20.json").read_bytes()


def fake_pilot(tmp):
    (Path(tmp) / "hamlife").mkdir()
    (Path(tmp) / "hamlife" / "inbox.py").write_text("")
    return Path(tmp)


class Read(unittest.TestCase):
    def test_runs_fixed_isolated_argv_without_shell(self):
        seen = {}

        def run(argv, **kw):
            seen.update(argv=argv, **kw)
            return SimpleNamespace(returncode=0, stdout=EXPORT, stderr=b"")
        with tempfile.TemporaryDirectory() as tmp:
            pilot = fake_pilot(tmp)
            snap = source.read(pilot, run=run)
        self.assertTrue(snap.ok)
        self.assertEqual(seen["argv"][1:], ["-I", "-B", "-c", source.LAUNCH, str(pilot), "inbox", "--json"])
        self.assertNotIn("shell", seen)
        self.assertEqual(seen["timeout"], source.TIMEOUT)
        self.assertEqual(len(snap.export["inbox"]["lanes"]["ready_for_acceptance"]), 7)

    def test_missing_checkout_is_unavailable(self):
        snap = source.read("/nonexistent/hamlife-pilot", run=None)
        self.assertEqual(snap.state, "unavailable")
        self.assertIn("not found", snap.reason)

    def test_failures_are_unreadable_with_a_reason(self):
        cases = [
            (SimpleNamespace(returncode=3, stdout=b"", stderr=b"export failed: OSError: boom"), "boom"),
            (SimpleNamespace(returncode=0, stdout=b"not json", stderr=b""), "not JSON"),
            (SimpleNamespace(returncode=0, stdout=b'{"schema": "other"}', stderr=b""), "schema"),
            (SimpleNamespace(returncode=0, stdout=json.dumps({"schema": source.SCHEMA, "inbox": {"state": "unreadable"}}).encode(), stderr=b""), "ledger unreadable"),
            (SimpleNamespace(returncode=0, stdout=json.dumps({"schema": source.SCHEMA, "inbox": {"state": "absent"}}).encode(), stderr=b""), "ledger absent"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            pilot = fake_pilot(tmp)
            for proc, why in cases:
                snap = source.read(pilot, run=lambda argv, proc=proc, **kw: proc)
                self.assertEqual(snap.state, "unreadable", why)
                self.assertIn(why, snap.reason)

    def test_timeout_and_spawn_failure(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 30)

        def broken(argv, **kw):
            raise FileNotFoundError(2, "No such file")
        with tempfile.TemporaryDirectory() as tmp:
            pilot = fake_pilot(tmp)
            self.assertIn("did not answer", source.read(pilot, run=slow).reason)
            self.assertEqual(source.read(pilot, run=broken).state, "unreadable")

    def test_oversized_output_refused(self):
        self.assertEqual(source.parse(b"x" * (source.MAX_OUTPUT + 1), 0).state, "unreadable")


class HamlifeFeed(unittest.TestCase):
    """hamBay D6: the documented ``hamlife inbox --json`` feed replaces export_probe's reading of hamLife internals."""

    FEED = json.dumps({"schema": "hamlife-inbox/1", "inbox": {"state": "ok", "lanes": {}}, "collection": [], "sources": {"direct": ["register"]},
                       "direct": [{"id": "register:x", "repo": "tristanmcmahon/hamBay", "pr": 15, "sources": ["register"]}]}).encode()

    def test_the_feed_schema_is_accepted_and_merged_prs_is_a_fixed_flag(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            return SimpleNamespace(returncode=0, stdout=self.FEED, stderr=b"")
        with tempfile.TemporaryDirectory() as tmp:
            pilot = fake_pilot(tmp)
            self.assertTrue(source.read(pilot, run=run).ok)
            self.assertTrue(source.read(pilot, run=run, merged_prs=True).ok)
        self.assertEqual(seen[0][-2:], ["inbox", "--json"])
        self.assertEqual(seen[1][-3:], ["inbox", "--json", "--merged-prs"])
        self.assertTrue(all(str(source.PROBE) not in a for a in seen))       # internals are not read when the feed answers

    def test_a_pilot_that_predates_the_feed_falls_back_to_the_legacy_probe(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            if "--json" in argv:
                return SimpleNamespace(returncode=2, stdout=b"", stderr=b"hamlife: error: unrecognized arguments: --json")
            return SimpleNamespace(returncode=0, stdout=EXPORT, stderr=b"")
        with tempfile.TemporaryDirectory() as tmp:
            snap = source.read(fake_pilot(tmp), run=run)
        self.assertTrue(snap.ok)
        self.assertEqual(snap.export["schema"], source.SCHEMA)
        self.assertEqual(seen[1][3], str(source.PROBE))

    def test_any_other_feed_failure_is_unreadable_not_a_fallback(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"Traceback: boom")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(source.read(fake_pilot(tmp), run=run).state, "unreadable")
        self.assertEqual(len(calls), 1)

    def test_reader_asks_for_merged_prs_rarely_and_carries_them_between(self):
        t = [1000.0]
        with_prs = json.loads(self.FEED)
        with_prs["sources"] = {"direct": ["register", "github"]}
        with_prs["direct"].append({"id": "github:hamBay#13", "repo": "tristanmcmahon/hamBay", "pr": 13, "sources": ["github"]})
        flags = []

        def run(argv, **kw):
            flags.append("--merged-prs" in argv)
            return SimpleNamespace(returncode=0, stdout=json.dumps(with_prs).encode() if "--merged-prs" in argv else self.FEED, stderr=b"")
        with tempfile.TemporaryDirectory() as tmp:
            r = source.Reader(fake_pilot(tmp), run=run, clock=lambda: t[0])
            first = r()
            t[0] += 60
            second = r()
            t[0] += source.MERGED_PRS_EVERY
            r()
        self.assertEqual(flags, [True, False, True])
        self.assertEqual(len(first.export["direct"]), 2)
        self.assertEqual(sorted(d["id"] for d in second.export["direct"]), ["github:hamBay#13", "register:x"])
        self.assertEqual(second.export["sources"]["direct"], ["github", "register"])

    def test_a_failed_merged_prs_read_falls_back_offline_at_once_and_backs_off(self):
        t = [1000.0]
        calls = []

        def run(argv, **kw):
            calls.append(("--merged-prs" in argv, kw["timeout"]))
            if "--merged-prs" in argv:
                raise subprocess.TimeoutExpired(argv, kw["timeout"])
            return SimpleNamespace(returncode=0, stdout=self.FEED, stderr=b"")
        with tempfile.TemporaryDirectory() as tmp:
            r = source.Reader(fake_pilot(tmp), run=run, clock=lambda: t[0])
            first = r()
            t[0] += 60
            second = r()
            t[0] += source.MERGED_PRS_EVERY
            r()
        self.assertTrue(first.ok and second.ok)                                # GitHub never blanks the window
        self.assertEqual(calls, [(True, source.MERGED_PRS_TIMEOUT), (False, source.TIMEOUT), (False, source.TIMEOUT),
                                 (True, source.MERGED_PRS_TIMEOUT), (False, source.TIMEOUT)])     # the attempt backs off 30 min
        self.assertGreater(source.MERGED_PRS_TIMEOUT, 45)                      # gh's own per-call timeout fits inside

    def test_carry_direct_is_pure_and_new_rows_win(self):
        old = {"sources": {"direct": ["github", "register"]}, "direct": [{"repo": "r", "pr": 1, "sources": ["github"], "title": "old"},
                                                                          {"repo": "r", "pr": 2, "sources": ["register"]}]}
        new = {"sources": {"direct": ["register"]}, "direct": [{"repo": "r", "pr": 1, "sources": ["register"], "title": "new"}]}
        out = source.carry_direct(new, old)
        self.assertEqual([d.get("title") for d in out["direct"]], ["new"])
        self.assertEqual(new["sources"], {"direct": ["register"]})              # inputs untouched
        self.assertIs(source.carry_direct(old, new), old)


class Feed(unittest.TestCase):
    def test_reads_bounded_and_refuses_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "live.json"
            good.write_bytes((FIX / "observatory-live-sample.json").read_bytes())
            self.assertEqual(source.read_feed(good)["schema"], 1)
            link = Path(tmp) / "link.json"
            os.symlink(good, link)
            self.assertIsNone(source.read_feed(link))
            big = Path(tmp) / "big.json"
            big.write_bytes(b" " * (source.MAX_FEED + 2))
            self.assertIsNone(source.read_feed(big))
            self.assertIsNone(source.read_feed(None))
            self.assertIsNone(source.read_feed(Path(tmp) / "absent.json"))


class Probe(unittest.TestCase):
    def test_probe_is_standalone_and_never_imports_hambay(self):
        text = source.PROBE.read_text()
        self.assertNotIn("import hambay", text)
        self.assertNotIn("from hambay", text)
        for verb in ("write_text", "write_bytes", "open(", "unlink", "rename", "replace("):
            self.assertNotIn(verb, text, verb)


if __name__ == "__main__":
    unittest.main()
