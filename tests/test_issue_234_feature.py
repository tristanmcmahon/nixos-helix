"""CONTRACT ACCOUNTING
R1: MET | desktop/plasma.nix:environment | tests/test_issue_236_feature.py:test_single_environment_and_unchanged_kwinrc (kwinrc also asserted by test_kwinrc_text_exact_and_not_immutable here)
R2: MET | desktop/plasma.nix:environment.etc."xdg/kdeglobals".text | tests/test_issue_236_feature.py:test_kdeglobals
R3: MET | desktop/plasma.nix:environment.etc."xdg/ksplashrc".text | tests/test_issue_236_feature.py:test_ksplashrc
R4: MET | desktop/plasma.nix:environment.etc."xdg/baloofilerc".text | tests/test_issue_236_feature.py:test_baloofilerc
R5: MET | desktop/plasma.nix:environment | tests/test_issue_236_feature.py:test_not_immutable
R6: MET | desktop/theme.nix (unmodified) | tests/test_issue_236_feature.py:test_theme_script_lines_kept
(Tests were written but could not be executed here: no shell.)
"""
import pathlib
import re
import unittest

SRC = (pathlib.Path(__file__).resolve().parent.parent / "desktop" / "plasma.nix").read_text()


def environment_block():
    m = re.search(r"^  environment = \{\n(.*?)^  \};\n", SRC, re.S | re.M)
    assert m, "environment set not found"
    return m.group(1)


def kwinrc_text():
    m = re.search(r"etc\.\"xdg/kwinrc\"\.text = ''\n(.*?)^\s*'';", environment_block(), re.S | re.M)
    assert m, "kwinrc text not found"
    return m.group(1)


class KwinrcTests(unittest.TestCase):
    def test_single_environment_key_contains_kwinrc(self):
        self.assertEqual(len(re.findall(r"^  environment\b", SRC, re.M)), 1)
        self.assertEqual(SRC.count('etc."xdg/kwinrc"'), 1)
        self.assertIn('etc."xdg/kwinrc".text', environment_block())

    def test_kwinrc_inside_environment_with_comment(self):
        env = environment_block()
        self.assertRegex(env, r"# [^\n]*Overview hot corner")
        self.assertIn("default", env.split('etc."xdg/kwinrc"')[0].lower())

    def test_kwinrc_text_exact_and_not_immutable(self):
        lines = [l.strip() for l in kwinrc_text().splitlines() if l.strip()]
        self.assertEqual(lines, ["[Effect-overview]", "BorderActivate=1"])
        self.assertNotIn("[$i]", kwinrc_text())

    def test_packages_unchanged(self):
        env = environment_block()
        self.assertIn(
            "plasma6.excludePackages = with pkgs.kdePackages; [\n"
            "      discover\n      elisa\n      krdp\n      dolphin\n    ];", env)
        self.assertIn(
            "systemPackages = [ (import ../packages/helix-dolphin.nix { inherit pkgs; }) ];", env)


if __name__ == "__main__":
    unittest.main()
