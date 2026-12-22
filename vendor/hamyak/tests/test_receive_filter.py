import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("host", Path(__file__).parents[1] / "scripts/native-host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)

class ReceiveFilter(unittest.TestCase):
    def test_only_selected_nonexpiring_direct_text(self):
        peer = "+15550000001"
        def event(number=peer, **changes):
            data = {"message": "fixture", "timestamp": 1, "expiresInSeconds": 0}
            data.update(changes)
            return {"envelope": {"sourceNumber": number, "dataMessage": data}}
        rows = [event(), event("+15550000002"), event(groupInfo={}), event(expiresInSeconds=60),
                event(expiresInSeconds=None), event(viewOnce=True), event(remoteDelete={1: 2}),
                event(message=None), {"exception": {}, "envelope": {}}]
        messages, skipped = host.selected_messages("\n".join(map(json.dumps, rows)), peer)
        self.assertEqual(messages, [{"timestamp": 1, "text": "fixture"}])
        self.assertEqual(skipped, 8)

    def test_send_guard_and_confirmation(self):
        peer = "+15550000001"
        contact = {"number": peer, "messageExpirationTime": 0, "isBlocked": False, "unregistered": False}
        self.assertTrue(host.allowed_contact([contact], peer))
        self.assertFalse(host.allowed_contact([{**contact, "messageExpirationTime": 60}], peer))
        self.assertFalse(host.allowed_contact([{**contact, "isBlocked": True}], peer))
        self.assertFalse(host.allowed_contact([], peer))
        self.assertTrue(host.allowed_contact([{"number": "+15550000002"}, contact], peer))
        self.assertFalse(host.allowed_contact([contact, contact], peer))
        self.assertIn("0 exact number matches", host.contact_check([contact], "+15550000002")["error"])
        self.assertFalse(host.allowed_contact([{**contact, "messageExpirationTime": False}], peer))
        self.assertTrue(host.send_result({"timestamp": 1, "results": [{"type": "SUCCESS"}]})["ok"])
        self.assertFalse(host.send_result({"timestamp": 1, "results": []})["ok"])
        self.assertTrue(host.send_result({"timestamp": 1, "results": [{"type": "IDENTITY_FAILURE"}]})["uncertain"])

    def test_sync_sent(self):
        peer = "+15550000001"
        item = {"envelope": {"syncMessage": {"sentMessage": {"destinationNumber": peer,
                "message": "fixture", "timestamp": 2, "expiresInSeconds": 0}}}}
        self.assertEqual(host.selected_messages(json.dumps(item), peer),
                         ([{"timestamp": 2, "text": "fixture", "outgoing": True}], 0))

    def test_rejects_arbitrary_commands(self):
        self.assertFalse(host.handle({"op": "send", "peer": "+15550000001"})["ok"])
        self.assertFalse(host.handle({"op": "receive", "peer": "--help"})["ok"])

if __name__ == "__main__":
    unittest.main()
