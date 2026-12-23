"""hamStatus (nixos-helix#219): unknown never reads as healthy; lamp hover
names the failing services.

Reads main.qml as text (no Plasma or QML runtime). When node is available
the pure status functions are also extracted and executed against fixtures.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
QML = (ROOT / "plasmoids/org.alienrobot.hamstatus/contents/ui/main.qml").read_text()


def block(src, start):
    """Return the brace-balanced block starting at the first '{' after start."""
    i = src.index("{", src.index(start))
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[src.index(start):j + 1]
    raise ValueError(start)


def groups_literal():
    start = QML.index("readonly property var groups: [") + len("readonly property var groups: ")
    depth = 0
    for j in range(start, len(QML)):
        depth += {"[": 1, "]": -1}.get(QML[j], 0)
        if depth == 0:
            return QML[start:j + 1]
    raise ValueError("groups")


FUNCS = ["serviceStatus", "groupStatus", "statusLabel", "overallSummary", "groupDetail"]

HARNESS = """
const i18n = (s, ...a) => a.reduce((t, v, k) => t.replace("%" + (k + 1), v), s);
const i18np = (one, many, n) => (n === 1 ? one : many).replace("%1", n);
let authorityReachable, serviceState;
const groups = @GROUPS@;
@FUNCS@
const out = [];
for (const fx of @FIXTURES@) {
  authorityReachable = fx.reachable; serviceState = fx.state;
  out.push({summary: overallSummary(), details: groups.map((_, i) => groupDetail(i))});
}
console.log(JSON.stringify(out));
"""

ALL_UP = {s: True for s in ["sonarr", "radarr", "prowlarr", "plex", "seerr",
                            "mylar", "sab", "deluge", "netdata", "pihole", "dsm"]}
# Retired by owner direction 2026-12-22 (the health feed no longer reports them): a row for either would hold its group at unknown/degraded.
RETIRED = {"whisparr": "xxx.home.alienrobot.org", "books": "books.home.alienrobot.org"}


def evaluate(fixtures):
    funcs = "\n".join(block(QML, "function %s(" % f) for f in FUNCS)
    js = (HARNESS.replace("@GROUPS@", groups_literal()).replace("@FUNCS@", funcs)
          .replace("@FIXTURES@", json.dumps(fixtures)))
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True,
                                     check=True).stdout)


class TextTests(unittest.TestCase):
    def test_unknown_branch_before_healthy(self):
        body = block(QML, "function overallSummary(")
        self.assertIn('"%1 group unknown", "%1 groups unknown"', body)
        self.assertLess(body.index("groups unknown"), body.index("all groups healthy"))
        self.assertIn("health authority unavailable", body)

    def test_group_detail_wired_to_lamp_tooltip(self):
        body = block(QML, "function groupDetail(")
        self.assertIn("serviceStatus(", body)
        self.assertRegex(body, r"if \(!authorityReachable\)\s+return \"\";")
        compact = block(QML, "compactRepresentation: Component")
        tip = re.search(r"QQC2\.ToolTip\.text:(.*?)\n\s*\}", compact, re.S).group(1)
        self.assertIn("root.groupDetail(", tip)

    def test_retired_services_have_no_rows(self):
        groups = groups_literal()
        for key, host in RETIRED.items():
            self.assertNotIn('key: "%s"' % key, groups)
            self.assertNotIn(host, QML)

    def test_no_new_imports(self):
        self.assertEqual(len(re.findall(r"^import ", QML, re.M)), 6)


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class BehaviourTests(unittest.TestCase):
    def test_fixtures(self):
        partial = dict(ALL_UP)
        del partial["sab"], partial["deluge"]          # GET group: no known services
        arr = dict(ALL_UP, sonarr=False)
        del arr["prowlarr"]
        r = evaluate([
            {"reachable": True, "state": ALL_UP},
            {"reachable": True, "state": partial},
            {"reachable": True, "state": arr},
            {"reachable": False, "state": ALL_UP},
        ])
        self.assertEqual(r[0]["summary"], "all groups healthy")
        self.assertEqual(r[0]["details"], ["", "", "", ""])
        self.assertEqual(r[1]["summary"], "1 group unknown")
        self.assertEqual(r[1]["details"][2], "SABnzbd unknown, Deluge unknown")
        self.assertEqual(r[2]["summary"], "1 group degraded")
        self.assertEqual(r[2]["details"][0], "Sonarr down, Prowlarr unknown")
        self.assertEqual(r[3]["summary"], "health authority unavailable")
        self.assertEqual(r[3]["details"], ["", "", "", ""])


if __name__ == "__main__":
    unittest.main()
