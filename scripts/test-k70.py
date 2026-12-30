import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import helix_k70 as k


class Lighting(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.colors = {"accent": "#BE7A55", "accentBright": "#D69772"}
        self.contract = {"schemaVersion": 1, "colors": self.colors}

    def device(self, n, features):
        directory = self.root / f"ckb{n}"
        directory.mkdir()
        (directory / "features").write_text(features)
        return directory / "cmd"

    def test_delivery(self):
        self.device(1, "corsair k70pro rgb")
        path = self.device(2, "corsair k70 bind rgb")
        os.mkfifo(path)
        reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        k.send(k.keyboard(self.root), k.command(self.contract))
        self.assertEqual(os.read(reader, 128), b"active rgb BE7A55 esc,up,down,left,right:D69772\n")

    def test_injection(self):
        self.colors["accent"] = "#123456\nhwsave"
        with self.assertRaises(ValueError):
            k.command(self.contract)

    def test_ambiguous_and_absent(self):
        self.device(1, "corsair k70 bind")
        with self.assertRaises(ValueError):
            k.keyboard(self.root)
        for n in [2, 3]:
            self.device(n, "corsair k70 rgb")
        with self.assertRaises(ValueError):
            k.keyboard(self.root)

    def test_no_reader_or_regular_file(self):
        path = self.device(2, "corsair k70 rgb")
        os.mkfifo(path)
        with self.assertRaises(OSError):
            k.send(path, b"idle\n")
        path.unlink()
        path.touch()
        with self.assertRaises(ValueError):
            k.send(path, b"idle\n")
        self.assertEqual(path.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
