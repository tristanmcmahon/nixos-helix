"""CONTRACT ACCOUNTING
R1: MET | desktop/plasma.nix:environment | tests/test_issue_236_feature.py:XdgDefaultsTests.test_single_environment_and_single_kwinrc (also test_issue_234_feature.py:test_single_environment_key_contains_kwinrc, test_kwinrc_text_exact_and_not_immutable)
R2: MET | desktop/plasma.nix:environment.etc."xdg/kdeglobals".text | tests/test_issue_236_feature.py:XdgDefaultsTests.test_kdeglobals
R3: MET | desktop/plasma.nix:environment.etc."xdg/ksplashrc".text | tests/test_issue_236_feature.py:XdgDefaultsTests.test_ksplashrc
R4: MET | desktop/plasma.nix:environment.etc."xdg/baloofilerc".text | tests/test_issue_236_feature.py:XdgDefaultsTests.test_baloofilerc
R5: MET | desktop/plasma.nix:environment.etc | tests/test_issue_236_feature.py:XdgDefaultsTests.test_not_immutable
R6: MET | desktop/theme.nix unchanged | tests/test_issue_236_feature.py:XdgDefaultsTests.test_theme_script_keeps_kwriteconfig6_line
Note: tests were not executed here (no shell), and nix evaluation/formatting was not run.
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
        self.assertRegex(env, r"# [^\n]*hamLife #134")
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
