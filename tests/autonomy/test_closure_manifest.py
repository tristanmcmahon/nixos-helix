import base64
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from closure_manifest import collect, compare, parse_manifest

A = "/nix/store/" + "0" * 32 + "-system"
B = "/nix/store/" + "1" * 32 + "-dependency"
C = "/nix/store/" + "2" * 32 + "-candidate"
HASH = "sha256-" + base64.b64encode(bytes(32)).decode("ascii")


def row(path, refs=(), size=100):
    return {"path": path, "narHash": HASH, "narSize": size, "references": list(refs)}


def parse(rows, root=A):
    return parse_manifest(json.dumps(rows).encode(), root)


class ManifestTests(unittest.TestCase):
    def test_order_independent_and_self_reference(self):
        rows = [row(A, [A, B]), row(B)]
        self.assertEqual(parse(rows), parse(rows[::-1]))
        self.assertEqual(parse(rows), parse({r["path"]: r for r in rows}))

    def test_identical_is_unqualified(self):
        m = parse([row(A)])
        result = compare(m, m)["observation"]
        self.assertTrue(result["closure_metadata_equal"])
        self.assertEqual(result["qualification"], "UNQUALIFIED")

    def test_actual_delta(self):
        b = parse([row(A, [B]), row(B)])
        a = parse([row(C, [B], 200), row(B)], C)
        d = compare(b, a)["observation"]
        self.assertEqual(d["added"], [C])
        self.assertEqual(d["removed"], [A])
        self.assertEqual(d["nar_size_delta"], 100)
        self.assertFalse(d["closure_metadata_equal"])

    def test_same_path_metadata_conflict(self):
        d = compare(parse([row(A)]), parse([row(A, size=200)]))["observation"]
        self.assertEqual(d["inconsistent_shared_paths"], [A])
        self.assertFalse(d["closure_metadata_equal"])

    def test_missing_transitive_reference(self):
        with self.assertRaises(ValueError):
            parse([row(A, [B])])

    def test_extra_unreachable(self):
        with self.assertRaises(ValueError):
            parse([row(A), row(B)])

    def test_missing_root(self):
        with self.assertRaises(ValueError):
            parse([row(B)])

    def test_duplicate_paths_and_keys(self):
        with self.assertRaises(ValueError):
            parse([row(A), row(A)])
        with self.assertRaises(ValueError):
            parse_manifest(b'{"a": 1, "a": 2}', A)

    def test_malformed_metadata(self):
        for replacement in ({"narSize": True}, {"narSize": -1}, {"narHash": "fake"},
                            {"references": [B, B]}, {"references": ["../bad"]}, {"references": None}):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                parse([{**row(A), **replacement}])

    def test_wrong_embedded_path(self):
        with self.assertRaises(ValueError):
            parse({A: row(B)})

    def test_bad_root(self):
        with self.assertRaises(ValueError):
            parse([row(A)], "/run/current-system")

    def test_no_caller_config_or_candidate_ref(self):
        with self.assertRaises(ValueError):
            collect(A, nix="nix")
        with self.assertRaises(ValueError):
            collect(A, nix="/usr/bin/nix", store="https://example.invalid")

    @unittest.skipUnless(os.environ.get("HELIX_TEST_REAL_NIX") == "1", "requires disposable Nix CI")
    def test_real_store_observation(self):
        nix = shutil.which("nix")
        nix_store = shutil.which("nix-store")
        self.assertIsNotNone(nix)
        self.assertIsNotNone(nix_store)
        with tempfile.TemporaryDirectory() as directory:
            dependency = Path(directory) / "dependency"
            dependency.write_text("fixture dependency")
            b = subprocess.check_output([nix_store, "--add", str(dependency)], text=True).strip()
            root = Path(directory) / "root"
            root.write_text(b)
            a = subprocess.check_output([nix_store, "--add", str(root)], text=True).strip()
            # nix-store --add does not infer references for imported files.
            # Use both actual realized independent roots to exercise CLI metadata.
            before = collect(b, nix=nix)
            after = collect(a, nix=nix)
            self.assertEqual(before, collect(b, nix=nix))
            delta = compare(before, after)["observation"]
            self.assertEqual(delta["qualification"], "UNQUALIFIED")
            self.assertIn(a, delta["added"])
            self.assertFalse(delta["closure_metadata_equal"])
