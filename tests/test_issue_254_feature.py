"""Offline guards for nixos-helix#254 (GridPlayer 0.7.0 upgrade intake).

The upgrade itself (packages/gridplayer.nix, docs) was outside the allowed
files, so only invariants that must hold across the upgrade are checked:
Haruna stays the single-video player, VLC and mpv stay installed, MIME
defaults are untouched, and the media profile adds no service. Physical
playback, NVIDIA decoding and NAS access are attended qualification and are
not tested here.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MEDIA = (ROOT / "profiles/workstation/media.nix").read_text()


class MediaProfileGuard(unittest.TestCase):
    def test_haruna_vlc_mpv_still_declared_and_no_mime_defaults(self):
        for pkg in ("pkgs.haruna", "pkgs.vlc", "pkgs.mpv"):
            self.assertIn(pkg, MEDIA)
        self.assertNotIn("defaultApplications", MEDIA)
        self.assertNotIn("mimeapps", MEDIA.lower())

    def test_gridplayer_still_packaged_natively(self):
        self.assertIn("callPackage ../../packages/gridplayer.nix", MEDIA)
        self.assertNotIn("appimage", MEDIA.lower())

    def test_no_new_service_in_media_profile(self):
        code = re.sub(r"#[^\n]*", "", MEDIA)  # comments may mention services
        self.assertIsNone(re.search(r"\bservices\.|systemd\.", code))


if __name__ == "__main__":
    unittest.main()
