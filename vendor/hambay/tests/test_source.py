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
        self.assertEqual(seen["argv"][1:], ["-I", "-B", str(source.PROBE), str(pilot)])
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
