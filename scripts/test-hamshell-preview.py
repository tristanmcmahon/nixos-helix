#!/usr/bin/env python3
"""The hamShell preview validates a complete, private file before launch."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("hamshell-preview.sh")

MOCK = """#!/usr/bin/env python3
import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
root = pathlib.Path(os.environ["FIXTURE"])
active = root / "active"
with (root / "calls").open("a") as f:
    f.write(json.dumps([name, args, os.environ.get("XDG_CONFIG_HOME")]) + "\\n")
if name == "ghostty":
    assert args == ["+validate-config"], args
    config = pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "ghostty/config.ghostty"
    assert "class = org.helix.hamShellCandidate" in config.read_text()
    assert "quick-terminal-size = 28%,72%" in config.read_text()
    (root / "validated").write_bytes(config.read_bytes())
    sys.exit(int(os.environ.get("REJECT", "0")))
if name == "systemd-run":
    assert active.exists() is False
    config = pathlib.Path(next(a.split("=", 1)[1] for a in args if a.startswith("--config-file=")))
    assert config.read_bytes() == (root / "validated").read_bytes()
    assert os.environ.get("XDG_CONFIG_HOME") == str(root / "user-config")
    (root / "exec").write_text("argv[]=" + " ".join(args) + " ;")
    active.touch()
elif name == "systemctl":
    if "is-active" in args:
        sys.exit(0 if active.exists() else 3)
    if "ExecStart" in args:
        print((root / "exec").read_text())
elif name == "busctl" and "NameHasOwner" in args:
    print("b true" if active.exists() or (root / "foreign-owner").exists() else "b false")
"""

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("ghostty", "systemctl", "systemd-run", "busctl"):
            target = self.bin / name
            target.write_text(MOCK)
            target.chmod(0o755)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.user_config = self.root / "user-config"
        self.palette = self.user_config / "helix/theme/current/ghostty.ghostty"
        self.palette.parent.mkdir(parents=True)
        self.palette.write_text("background = #1D1917\nfont-size = 13.5\n")
        self.expected_config = self.runtime / "helix-hamshell-preview/ghostty/config.ghostty"
        self.env = dict(os.environ, FIXTURE=str(self.root),
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        HOME=str(self.root), XDG_RUNTIME_DIR=str(self.runtime),
                        XDG_CONFIG_HOME=str(self.user_config), XDG_SESSION_TYPE="wayland",
                        XDG_CURRENT_DESKTOP="KDE", WAYLAND_DISPLAY="wayland-fixture")

    def invoke(self, command, **extra):
        return subprocess.run(["bash", str(SCRIPT), command],
                              env=self.env | extra, capture_output=True, text=True)

    def calls(self):
        return [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]

    def test_complete_validation_then_launch_and_summon(self):
        result = self.invoke("summon")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.expected_config.read_bytes(), (self.root / "validated").read_bytes())
        self.assertIn("font-size = 16", self.expected_config.read_text())
        calls = self.calls()
        validator = next(c for c in calls if c[0] == "ghostty")
        self.assertEqual(validator[1], ["+validate-config"])
        self.assertNotEqual(validator[2], str(self.user_config))
        self.assertFalse(Path(validator[2]).exists())
        self.assertLess(calls.index(validator), next(i for i,c in enumerate(calls) if c[0] == "systemd-run"))
        self.assertTrue(any("toggle-quick-terminal" in c[1] for c in calls))
        self.assertEqual(self.palette.read_text(), "background = #1D1917\nfont-size = 13.5\n")

    def test_failed_validator_never_launches_or_publishes(self):
        result = self.invoke("summon", REJECT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rejected", result.stderr)
        self.assertFalse(self.expected_config.exists())
        self.assertFalse(any(c[0] == "systemd-run" or "toggle-quick-terminal" in c[1] for c in self.calls()))

    def test_summon_reuses_running_candidate(self):
        self.assertEqual(self.invoke("summon").returncode, 0)
        original = self.expected_config.read_bytes()
        self.assertEqual(self.invoke("summon").returncode, 0)
        self.assertEqual(self.expected_config.read_bytes(), original)
        calls = self.calls()
        self.assertEqual(sum(c[0] == "systemd-run" for c in calls), 1)
        self.assertEqual(sum("toggle-quick-terminal" in c[1] for c in calls), 2)

    def test_reload_preserves_last_good_file_on_validation_failure(self):
        self.assertEqual(self.invoke("start").returncode, 0)
        original = self.expected_config.read_bytes()
        self.palette.write_text("background = #181C19\n")
        self.assertNotEqual(self.invoke("reload", REJECT="1").returncode, 0)
        self.assertEqual(self.expected_config.read_bytes(), original)
        self.assertFalse(any("--signal=SIGUSR2" in c[1] for c in self.calls()))
        result = self.invoke("reload")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("#181C19", self.expected_config.read_text())
        self.assertEqual(sum("--signal=SIGUSR2" in c[1] for c in self.calls()), 1)

    def test_foreign_bus_owner_and_oneoff_config_are_not_replaced(self):
        (self.root / "foreign-owner").touch()
        self.assertNotEqual(self.invoke("start").returncode, 0)
        self.assertFalse(any(c[0] == "systemd-run" for c in self.calls()))
        (self.root / "foreign-owner").unlink()
        (self.root / "active").touch()
        (self.root / "exec").write_text("argv[]=ghostty --config-file=/tmp/one-off ;")
        self.assertNotEqual(self.invoke("reload").returncode, 0)
        self.assertFalse(self.expected_config.exists())
        self.assertFalse(any("--signal=SIGUSR2" in c[1] for c in self.calls()))
        self.assertEqual(self.invoke("summon").returncode, 0)

if __name__ == "__main__":
    unittest.main()
