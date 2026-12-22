import base64
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop"))
from signal_avatar import decode_avatar, fetch_avatar, MAX_AVATAR

class AvatarTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(decode_avatar(json.dumps({"data":base64.b64encode(b"fixture").decode()})),b"fixture")
    def test_invalid(self):
        for obj in ([],{},{"data":None},{"data":"!"},{"data":""},{"data":"A"*(((MAX_AVATAR+2)//3)*4+4)}):
            self.assertIsNone(decode_avatar(json.dumps(obj)))
    def test_invalid_peer(self):
        self.assertIsNone(fetch_avatar(None,"not a recipient"))
