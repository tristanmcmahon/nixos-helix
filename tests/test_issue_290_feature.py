"""Offline static tests for the system-wide hamYak marker (nixos-helix#290)."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIX = (ROOT / "desktop/workspace.nix").read_text()
SH = (ROOT / "scripts/workspace-recall.sh").read_text()
JS = (ROOT / "config/workspace/recall.js").read_text()


class SystemMarkerTests(unittest.TestCase):
    def test_nix_declares_marker(self):
        self.assertIn('environment.etc."xdg/helix/desktop-prime-hamyak".text', NIX)

    def test_script_references_system_marker_and_config_dirs(self):
        self.assertIn("/etc/xdg/helix/desktop-prime-hamyak", SH)
        self.assertIn("XDG_CONFIG_DIRS:-/etc/xdg", SH)

    def test_user_marker_still_honoured(self):
        self.assertIn("${XDG_CONFIG_HOME:-$HOME/.config}/helix/desktop-prime-hamyak", SH)

    def test_fail_closed_message_kept(self):
        self.assertIn(
            "hamYak launcher absent; retaining standalone messaging slots.", SH)
        marker = SH.index("if [[ $login == true ]] && hamyak_marker_present")
        block = SH[marker:SH.index("if [[ $hamyak == true ]]")]
        self.assertIn('find_entry "${entries[hamyak]}"', block)
        self.assertIn("retaining standalone", block)

    def test_preview_still_requires_flag(self):
        self.assertIn("--preview-hamyak) hamyak=true", SH)
        self.assertIn("hamyak=false", SH)
        # The marker only applies on login.
        self.assertNotIn("hamyak_marker_present &&", SH)

    def test_recall_js_layouts_retained(self):
        for s in ("desktopPrimeHamYak", "signal", "google-chat"):
            self.assertIn(s, JS)


if __name__ == "__main__":
    unittest.main()
