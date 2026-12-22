import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop"))
from send_intent import SendIntent

class IntentTests(unittest.TestCase):
    def test_single_explicit_intent(self):
        q=SendIntent()
        self.assertTrue(q.request("peer","draft"))
        self.assertFalse(q.request("peer","second"))
        self.assertEqual(q.take("peer",True,False),"draft")
        self.assertIsNone(q.take("peer",True,False))
    def test_cancel_pause_and_close(self):
        for peer,connected,closing in [("other",True,False),("peer",False,False),("peer",True,True)]:
            q=SendIntent();q.request("peer","draft")
            self.assertIsNone(q.take(peer,connected,closing))
        q=SendIntent();q.request("peer","draft");q.cancel()
        self.assertIsNone(q.take("peer",True,False))
    def test_invalid(self):
        q=SendIntent()
        self.assertFalse(q.request("peer"," "))
        self.assertFalse(q.request("peer","x"*8001))
