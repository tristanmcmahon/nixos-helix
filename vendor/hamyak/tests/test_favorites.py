import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop"))
from favorites import chat_link
class Links(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(chat_link("https://chat.google.com/dm/ABC/DEF/DEF?x=1"),"https://chat.google.com/dm/ABC/DEF/DEF")
        self.assertEqual(chat_link("https://chat.google.com/room/ABC"),"https://chat.google.com/room/ABC")
    def test_invalid(self):
        for url in ("https://chat.google.com.evil.example/dm/ABC","https://chat.google.com@evil.example/dm/ABC","http://chat.google.com/dm/ABC","https://chat.google.com/app/home","https://chat.google.com/dm/../ABC"):
            self.assertIsNone(chat_link(url))
