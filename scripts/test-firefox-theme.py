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
import zipfile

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
    def test_xpi_payload(self):
        source = HOST.parent
        verify_spec = importlib.util.spec_from_file_location("verify_xpi", source / "verify-xpi.py")
        verifier = importlib.util.module_from_spec(verify_spec)
        verify_spec.loader.exec_module(verifier)
        with tempfile.TemporaryDirectory() as tmp:
            xpi = Path(tmp) / "test.xpi"
            def write(extra=None):
                with zipfile.ZipFile(xpi, "w") as archive:
                    for name in ("manifest.json", "background.js"):
                        archive.writestr(name, (source / name).read_bytes())
                    archive.writestr("META-INF/test.sig", "fixture only")
                    if extra:
                        archive.writestr(extra, "not allowed")
            write()
            verifier.verify(xpi, source)
            write("extra.js")
            with self.assertRaises(ValueError):
                verifier.verify(xpi, source)
            with zipfile.ZipFile(xpi, "w") as archive:
                archive.writestr("manifest.json", (source / "manifest.json").read_bytes())
                archive.writestr("background.js", (source / "background.js").read_bytes())
            with self.assertRaises(ValueError):
                verifier.verify(xpi, source)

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
