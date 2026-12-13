#!/usr/bin/env python3
"""Fixture tests for the browser-owned palette stream."""
import importlib.util
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "config/theme/firefox/host.py"
spec = importlib.util.spec_from_file_location("firefox_host", HOST)
module = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(module)

def palette(name, color):
    colors = {role: color for role in set(module.ROLES.values())}
    colors["background"] = "#0B0D0C"
    return {"schemaVersion": 1, "id": name, "colors": colors}

class Tests(unittest.TestCase):
    def test_mapping(self):
        for name in ("fern", "petrol", "plum", "oxide", "amber", "rosewood", "hotdog"):
            value = palette(name, "#B66E7D")
            colors = module.theme_from_palette(value)["colors"]
            self.assertEqual(colors["tab_line"], "#B66E7D")
            self.assertEqual(colors["frame"], "#0B0D0C")
            self.assertEqual(set(colors), set(module.ROLES))
        value["schemaVersion"] = 2
        with self.assertRaises(ValueError):
            module.theme_from_palette(value)
        value = palette("fern", "not a color")
        with self.assertRaises(ValueError):
            module.theme_from_palette(value)

    def test_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            directory = base / "helix/theme"
            directory.mkdir(parents=True)
            for name, color in (("fern", "#67B87A"), ("rosewood", "#B66E7D")):
                (base / name).mkdir()
                (base / name / "palette.json").write_text(json.dumps(palette(name, color)))
            current = directory / "current"
            current.symlink_to(base / "fern")
            with subprocess.Popen([sys.executable, str(HOST)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, env={**os.environ, "XDG_CONFIG_HOME": tmp}) as proc:
                def receive():
                    self.assertTrue(select.select([proc.stdout], [], [], 3)[0], "no palette notification")
                    size = struct.unpack("=I", proc.stdout.read(4))[0]
                    return json.loads(proc.stdout.read(size))
                try:
                    self.assertEqual(receive()["colors"]["tab_line"], "#67B87A")
                    replacement = directory / ".replacement"
                    replacement.symlink_to(base / "rosewood")
                    replacement.replace(current)
                    self.assertEqual(receive()["colors"]["tab_line"], "#B66E7D")
                    proc.stdin.close()
                    self.assertEqual(proc.wait(timeout=3), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()

if __name__ == "__main__":
    unittest.main()
