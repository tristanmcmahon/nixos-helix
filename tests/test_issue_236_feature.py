"""Offline text-parsing tests for hamLife #236 (xdg performance defaults)."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = (ROOT / "desktop" / "plasma.nix").read_text()
THEME = (ROOT / "desktop" / "theme.nix").read_text()


def environment_block():
    m = re.search(r"^  environment = \{\n(.*?)^  \};\n", SRC, re.S | re.M)
    assert m, "environment set not found"
    return m.group(1)


def etc_text(name):
    m = re.search(
        r"etc\.\"xdg/" + re.escape(name) + r"\"\.text = ''\n(.*?)^\s*'';",
        environment_block(), re.S | re.M)
    assert m, name + " text not found"
    return m.group(1)


def lines(name):
    return [l.strip() for l in etc_text(name).splitlines() if l.strip()]


class XdgDefaultsTests(unittest.TestCase):
    def test_single_environment_and_single_kwinrc(self):
        self.assertEqual(len(re.findall(r"^\s*environment\s*=", SRC, re.M)), 1)
        self.assertEqual(SRC.count('etc."xdg/kwinrc"'), 1)
        self.assertEqual(lines("kwinrc"), ["[Effect-overview]", "BorderActivate=1"])

    def test_kdeglobals(self):
        self.assertEqual(SRC.count('etc."xdg/kdeglobals"'), 1)
        self.assertEqual(lines("kdeglobals"), ["[KDE]", "AnimationDurationFactor=0"])

    def test_ksplashrc(self):
        self.assertEqual(SRC.count('etc."xdg/ksplashrc"'), 1)
        self.assertEqual(lines("ksplashrc"), ["[KSplash]", "Theme=None"])

    def test_baloofilerc(self):
        self.assertEqual(SRC.count('etc."xdg/baloofilerc"'), 1)
        self.assertEqual(lines("baloofilerc"), ["[Basic Settings]", "Indexing-Enabled=false"])

    def test_not_immutable(self):
        for name in ("kwinrc", "kdeglobals", "ksplashrc", "baloofilerc"):
            self.assertNotIn("[$i]", etc_text(name))

    def test_comments_name_refinement(self):
        env = environment_block()
        for name in ("kdeglobals", "ksplashrc", "baloofilerc"):
            before = env.split('etc."xdg/' + name + '"')[0].rstrip().splitlines()[-1]
            self.assertIn("#", before)
        self.assertIn("hamLife #236", env)

    def test_packages_unchanged(self):
        env = environment_block()
        self.assertIn(
            "plasma6.excludePackages = with pkgs.kdePackages; [\n"
            "      discover\n      elisa\n      krdp\n      dolphin\n    ];", env)
        self.assertIn(
            "systemPackages = [ (import ../packages/helix-dolphin.nix { inherit pkgs; }) ];", env)

    def test_theme_script_keeps_kwriteconfig6_line(self):
        self.assertIn(
            "kwriteconfig6 --file kdeglobals --group KDE --key AnimationDurationFactor 0",
            THEME)


if __name__ == "__main__":
    unittest.main()
