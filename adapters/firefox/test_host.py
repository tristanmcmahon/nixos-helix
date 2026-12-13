import json
from pathlib import Path
import tempfile
import unittest
from host import read_palette, ROLES

class PaletteTest(unittest.TestCase):
    def test_contract_and_atomic_pointer(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ("fern","rosewood"):
                d=root/name;d.mkdir()
                (d/"palette.json").write_text(json.dumps({"schemaVersion":1,"appearance":"dark","id":name,"colors":dict.fromkeys(ROLES,"#123456"),"private":"not exported"}))
            current=root/"current";current.symlink_to(root/"fern",target_is_directory=True)
            self.assertEqual(read_palette(current/"palette.json")["id"],"fern")
            nextp=root/"next";nextp.symlink_to(root/"rosewood",target_is_directory=True);nextp.replace(current)
            self.assertEqual(read_palette(current/"palette.json")["id"],"rosewood")
            self.assertNotIn("private",read_palette(current/"palette.json"))
            (root/"rosewood"/"palette.json").write_text("{}")
            self.assertIsNone(read_palette(current/"palette.json"))
