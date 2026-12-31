"""helix-estate server: what it refuses, what it serves, and the Bagger synopsis (against a stub hamLife loader)."""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "packages" / "helix-estate" / "estate.py"

STUB = textwrap.dedent('''
    FILE = "programme.json"
    MAX_BYTES = 4 * 1024 * 1024
    def load(root):
        n = lambda i, state, kind="capability", okind=None: {"id": i, "state": state, "kind": kind,
            "owner": {"okind": okind} if okind else None}
        return {"nodes": [n("a", "accepted"), n("b", "candidate_ready", okind="acceptance"),
                          n("c", "candidate_ready", kind="engineering"), n("d", "retired")],
                "events": [{"at": "2026-12-24T01:00:00Z", "type": "advance", "state": "accepted"},
                           {"at": "2026-12-24T02:00:00Z", "type": "node"},
                           {"at": "2026-12-25T01:00:00Z", "type": "exceptional"}],
                "entries": 3, "register": [{"closure": None}, {"closure": {"at": "x"}}]}, None
''')


def load_estate(env):
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        spec = importlib.util.spec_from_file_location("estate_under_test", SRC)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class EstateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(cls.tmp.name)
        (t / "hl" / "hamlife").mkdir(parents=True)
        (t / "hl" / "hamlife" / "__init__.py").write_text("")
        (t / "hl" / "hamlife" / "programme.py").write_text(STUB)
        (t / "state").mkdir()
        (t / "state" / "programme.json").write_text("x" * 1000)
        (t / "state" / "owner-hold.json").write_text("{}")
        hw = t / "hwmon" / "hwmon3"
        hw.mkdir(parents=True)
        (hw / "name").write_text("k10temp\n")
        (hw / "temp1_input").write_text("63125\n")
        (hw / "temp1_label").write_text("Tctl\n")
        other = t / "hwmon" / "hwmon1"
        other.mkdir()
        (other / "name").write_text("nvme\n")
        (other / "temp1_input").write_text("41000\n")
        cls.mod = load_estate({"HELIX_ESTATE_HAMLIFE": str(t / "hl"), "HELIX_ESTATE_STATE": str(t / "state"),
                               "HELIX_ESTATE_HWMON": str(t / "hwmon"), "HELIX_ESTATE_PARENT": "http://127.0.0.1:9"})
        cls.mod._timer_active = lambda unit: "inactive"
        cls.httpd = cls.mod.serve()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()
        sys.modules.pop("hamlife", None)
        sys.modules.pop("hamlife.programme", None)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_refuses_hosts_and_charts_outside_the_estate(self):
        for q in ("host=evil&chart=system.cpu", "host=helix&chart=..%2F..%2Fetc", "host=helix&chart=a%20b",
                  "host=helix&chart=system.cpu&after=-99999999", "host=helix&chart=system.cpu&group=median",
                  "host=helix&chart=system.cpu&dimensions=%3Cscript%3E"):
            code, body = self.get("/api/nd/data?" + q)
            self.assertEqual(code, 400, q)
            self.assertIn("error", json.loads(body))

    def test_find_is_allow_listed(self):
        self.assertEqual(self.get("/api/nd/find?host=helix&context=system.cpu")[0], 400)
        self.assertEqual(self.get("/api/nd/find?host=router&context=ping.host_rtt")[0], 400)

    def test_upstream_failure_is_reported_not_raised(self):
        code, body = self.get("/api/nd/data?host=helix&chart=system.cpu")
        self.assertEqual(code, 502)
        self.assertIn("upstream", json.loads(body)["error"])

    def test_static_pages_only_from_the_web_directory(self):
        self.assertEqual(self.get("/hosts.html")[0], 200)
        self.assertEqual(self.get("/")[0], 200)
        for p in ("/../estate.py", "/%2e%2e/estate.py", "/estate.py", "/nothing.html"):
            self.assertEqual(self.get(p)[0], 404, p)

    def test_every_page_and_script_is_served(self):
        for name in ("hosts", "bagger", "connectivity", "traffic"):
            code, body = self.get(f"/{name}.html")
            self.assertEqual(code, 200)
            for ref in ("estate.css", "estate.js", f"{name}.js"):
                self.assertIn(ref.encode(), body)
                self.assertEqual(self.get("/" + ref)[0], 200, ref)

    def test_bagger_synopsis(self):
        b = json.loads(self.get("/api/bagger")[1])
        self.assertEqual(b["nodes"], 4)
        self.assertEqual(b["desk"], 1)  # only the candidate_ready capability with an acceptance brief
        self.assertEqual(b["states"], {"accepted": 1, "candidate_ready": 2, "retired": 1})
        self.assertEqual(b["open_register"], 1)
        self.assertEqual(b["ledger_bytes"], 1000)
        self.assertTrue(b["owner_hold"])
        self.assertEqual(b["pilot_timer"], "inactive")
        self.assertEqual(b["days"], [{"day": "2026-12-24", "entries": 2, "accepted": 1},
                                     {"day": "2026-12-25", "entries": 1, "accepted": 0}])

    def test_local_temps_read_cpu_sensors_only(self):
        t = json.loads(self.get("/api/local")[1])["temps"]
        self.assertEqual(t, [{"chip": "k10temp", "label": "Tctl", "c": 63.1}])

    def test_pages_need_no_inline_script(self):
        # The server's CSP forbids inline script; every page loads its logic from files.
        for name in ("hosts", "bagger", "connectivity", "traffic"):
            html = (ROOT / "packages" / "helix-estate" / "web" / f"{name}.html").read_text()
            self.assertNotRegex(html, r"<script>(?!</script>)|<script(?![^>]*\bsrc=)[^>]*>")


if __name__ == "__main__":
    unittest.main()
