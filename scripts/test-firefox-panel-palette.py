#!/usr/bin/env python3
"""Offline tests: preserve the selected profile and follow the published pointer."""
import contextlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("installer", Path(__file__).with_name("firefox-panel-palette.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profile = self.root / "profile"
        self.profile.mkdir()
        (self.profile / "prefs.js").write_text("// fixture")
        (self.profile / "chrome").mkdir()
        self.chrome = self.profile / "chrome"
        self.css = self.chrome / "userChrome.css"
        self.current = self.root / "current"
        for name, color in [("oxide", "#1D1917"), ("fern", "#181C19")]:
            directory = self.root / name
            directory.mkdir()
            (directory / "palette.css").write_text(f":root {{ --helix-surface: {color}; }}")
        self.current.symlink_to(self.root / "oxide")
        self.palette = self.current / "palette.css"

    def install(self):
        with contextlib.redirect_stdout(io.StringIO()):
            module.install(self.profile, self.palette)

    def test_preserve_existing_styles_and_follow_atomic_publication(self):
        original = b'@charset "UTF-8";\n@namespace url("http://www.mozilla.org/keymaster/gatekeeper/there.is.only.xul");\n#nav-bar { border-radius: 0; }\n'
        self.css.write_bytes(original)
        self.install()
        result = self.css.read_bytes()
        self.assertEqual(result, original.replace(b'@charset "UTF-8";\n', b'@charset "UTF-8";\n' + module.IMPORT, 1))
        backup, = self.chrome.glob("userChrome.css.backup-*")
        self.assertEqual(backup.read_bytes(), original)
        self.install()
        self.assertEqual(self.css.read_bytes(), result)
        self.assertEqual(list(self.chrome.glob("userChrome.css.backup-*")), [backup])
        link = self.chrome / "helix-panel-palette.css"
        self.assertEqual(link.readlink(), self.palette)
        replacement = self.root / "next"
        replacement.symlink_to(self.root / "fern")
        replacement.replace(self.current)
        self.assertIn("#181C19", link.read_text())

    def test_refuse_conflict_without_overwrite(self):
        self.css.write_bytes(b"#nav-bar { color: red; }")
        (self.chrome / "helix-panel-strip.css").write_bytes(b"unrelated")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.css.read_bytes(), b"#nav-bar { color: red; }")
        self.assertFalse((self.chrome / "helix-panel-palette.css").exists())

    def test_missing_profile_or_palette_refused(self):
        self.current.unlink()
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse(self.css.exists())


if __name__ == "__main__":
    unittest.main()
