"""Offline guards for the GridPlayer 0.7.0 upgrade (nixos-helix#254).

The derivation itself lives in packages/gridplayer.nix, which is outside the
files this change may touch, so the upgrade is NOT delivered here. These tests
are version-aware: while the pin is still 0.5.4 they protect the rollback pin
and the untouched Haruna/VLC/mpv defaults; once the pin moves to 0.6+ they
enforce the 0.7.0 contract (exact tag, Qt 6 / MPV, no AppImage or foreign
runtime). They are static text checks, not a build, and not playback or GPU
qualification, which remain attended hardware work.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = (ROOT / "packages/gridplayer.nix").read_text()
MEDIA = (ROOT / "profiles/workstation/media.nix").read_text()
VERSION = re.search(r'version\s*=\s*"([^"]+)"', PACKAGE).group(1)
UPGRADED = tuple(int(p) for p in VERSION.split(".")[:2]) >= (0, 6)


def code(text):
    return "\n".join(re.sub(r"#.*", "", line) for line in text.splitlines())


class GridPlayerPin(unittest.TestCase):
    def test_pin_is_a_fixed_upstream_tag_with_hash(self):
        self.assertIn('owner = "vzhd1701"', PACKAGE)
        self.assertIn('repo = "gridplayer"', PACKAGE)
        self.assertIn('rev = "v${version}"', PACKAGE)
        self.assertRegex(PACKAGE, r'hash = "sha256-[A-Za-z0-9+/]{43}="')

    def test_rollback_pin_intact_until_upgrade(self):
        if UPGRADED:
            self.skipTest("pin already moved; rollback is the git history")
        self.assertEqual(VERSION, "0.5.4")
        self.assertIn("sha256-kAA3O7I+uPO3nJ1x4KANrUlKv6iJWRu4VC8NpgWsTww=", PACKAGE)

    def test_upgraded_derivation_contract(self):
        if not UPGRADED:
            self.skipTest("GridPlayer still at 0.5.4: upgrade not delivered")
        body = code(PACKAGE).lower()
        self.assertEqual(VERSION, "0.7.0")
        for foreign in ("appimage", "appimage-run", "fetchurl"):
            self.assertNotIn(foreign, body)
        for old in ("pyqt5", "python-vlc", "vlc"):
            self.assertNotIn(old, body)
        self.assertTrue("pyqt6" in body or "pyside6" in body)
        self.assertIn("mpv", body)
        self.assertIn("makedesktopitem", body)
        self.assertIn('exec = "gridplayer %f"', body)


class MediaProfileUnchanged(unittest.TestCase):
    def test_players_still_declared(self):
        body = code(MEDIA)
        for player in ("gridplayer", "haruna", "mpv", "vlc"):
            self.assertRegex(body, r"\b%s\b" % player)

    def test_no_mime_defaults_or_services(self):
        body = code(MEDIA)
        for forbidden in ("mimeapps", "defaultApplication", "xdg.mime", "systemd.services"):
            self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
