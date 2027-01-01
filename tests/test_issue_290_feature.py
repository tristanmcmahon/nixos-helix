"""Offline static tests for nixos-helix#290: system-wide hamYak marker."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIX = (ROOT / "desktop/workspace.nix").read_text()
SH = (ROOT / "scripts/workspace-recall.sh").read_text()
JS = (ROOT / "config/workspace/recall.js").read_text()


class SystemMarkerTests(unittest.TestCase):
    def test_nix_declares_marker(self):
        self.assertIn('environment.etc."xdg/helix/desktop-prime-hamyak"', NIX)

    def test_script_checks_system_marker_and_config_dirs(self):
        self.assertIn("/etc/xdg/helix/desktop-prime-hamyak", SH)
        self.assertIn("XDG_CONFIG_DIRS:-/etc/xdg", SH)

    def test_user_marker_still_honoured(self):
        self.assertIn("${XDG_CONFIG_HOME:-$HOME/.config}/helix/desktop-prime-hamyak", SH)

    def test_login_only_and_fail_closed(self):
        self.assertIn("if [[ $login == true ]] && hamyak_marker; then", SH)
        self.assertIn("hamYak launcher absent; retaining standalone messaging slots.", SH)
        self.assertIn("hamYak desktop entry missing; register it before preview.", SH)

    def test_recall_layouts_unchanged(self):
        for name in ('"name": "hamyak"', '"name": "signal"', '"name": "google-chat"'):
            self.assertIn(name, JS)


if __name__ == "__main__":
    unittest.main()
