import copy
import json
import os
import unittest
from pathlib import Path

from effect_manifest import bind_observations, compare, envelope, parse_projection

DRV = "/nix/store/" + "0" * 32 + "-system.drv"
OUT = "/nix/store/" + "1" * 32 + "-system"
NEW = "/nix/store/" + "2" * 32 + "-system"
B, C = "a" * 40, "b" * 40
H, J = "0" * 64, "1" * 64


def projection():
    return {"version": 1, "derivation": DRV, "output": OUT, "sections": {
        "system_units": {"example.service": H}, "user_units": {},
        "etc": {"example": H}, "activation": {"example": H},
        "packages": {"ordered": H}, "boot": {"loader": H, "kernel": H},
        "storage": {"filesystems": H, "swap": H}, "network": {"firewall": H, "ssh": H},
        "recovery": {"golden": H, "state_version": H}}}


def parse(data, drv=DRV, output=OUT):
    return parse_projection(json.dumps(data).encode(), expected_drv=drv, expected_output=output)


class EffectTests(unittest.TestCase):
    def test_equal_is_partial_unqualified(self):
        p = parse(projection())
        d = compare(p, p)["observation"]
        self.assertTrue(d["projected_values_equal"])
        self.assertEqual(d["coverage"], "PARTIAL")
        self.assertEqual(d["qualification"], "UNQUALIFIED")

    def test_system_user_activation_changes(self):
        b, a = projection(), projection()
        a["sections"]["system_units"]["example.service"] = J
        a["sections"]["user_units"]["new.service"] = J
        a["sections"]["activation"]["example"] = J
        d = compare(parse(b), parse(a))["observation"]
        self.assertEqual(d["changes"]["system_units"]["modified"], ["example.service"])
        self.assertEqual(d["changes"]["user_units"]["added"], ["new.service"])
        self.assertEqual(d["changes"]["activation"]["modified"], ["example"])
        self.assertFalse(d["projected_values_equal"])

    def test_incomplete_or_unknown_projection(self):
        for key in projection()["sections"]:
            p = projection()
            del p["sections"][key]
            with self.subTest(section=key), self.assertRaises(ValueError):
                parse(p)
        p = projection()
        p["sections"]["extra"] = {}
        with self.assertRaises(ValueError):
            parse(p)

    def test_invalid_digest_and_missing_fixed_field(self):
        p = projection()
        p["sections"]["etc"]["example"] = True
        with self.assertRaises(ValueError):
            parse(p)
        p = projection()
        del p["sections"]["boot"]["kernel"]
        with self.assertRaises(ValueError):
            parse(p)

    def test_identity_mismatch(self):
        with self.assertRaises(ValueError):
            parse(projection(), output=NEW)
        with self.assertRaises(ValueError):
            parse(projection(), drv=OUT)

    def test_duplicate_json_rejected(self):
        with self.assertRaises(ValueError):
            parse_projection(b'{"version":1,"version":1}', expected_drv=DRV, expected_output=OUT)

    def test_source_and_closure_binding_never_authenticates(self):
        s = envelope({"baseline_sha": B, "candidate_sha": C})
        p = parse(projection())
        cl = envelope({"root": OUT})
        kwargs = {"expected_baseline": B, "expected_candidate": C}
        result = bind_observations(s, p, p, cl, cl, **kwargs)["observation"]
        self.assertEqual(result["source_evaluation_provenance"], "UNVERIFIED")
        self.assertEqual(result["qualification"], "UNQUALIFIED")
        with self.assertRaises(ValueError):
            bind_observations(s, p, p, cl, envelope({"root": NEW}), **kwargs)
        with self.assertRaises(ValueError):
            bind_observations(s, p, p, cl, cl, expected_baseline=C, expected_candidate=B)
        bad = copy.deepcopy(p)
        bad["observation"]["sections"]["boot"]["kernel"] = J
        with self.assertRaises(ValueError):
            bind_observations(s, p, bad, cl, cl, **kwargs)

    @unittest.skipUnless(os.environ.get("HELIX_EFFECT_FIXTURE_DIR"), "requires Nix evaluation CI")
    def test_real_production_projection_and_mutation(self):
        root = Path(os.environ["HELIX_EFFECT_FIXTURE_DIR"])
        def read(name):
            return parse_projection((root / (name + ".json")).read_bytes(),
                                    expected_drv=(root / (name + ".drv")).read_text().strip(),
                                    expected_output=(root / (name + ".out")).read_text().strip())
        d = compare(read("baseline"), read("mutated"))["observation"]
        self.assertIn("helix-autonomy-fixture.service", d["changes"]["system_units"]["added"])
        self.assertIn("helix-autonomy-fixture.service", d["changes"]["user_units"]["added"])
        self.assertIn("helix-autonomy-fixture", d["changes"]["etc"]["added"])
        self.assertFalse(d["derivation_equal"])
        self.assertFalse(d["projected_values_equal"])
