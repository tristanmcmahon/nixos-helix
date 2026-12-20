"""hamStatus (nixos-helix#220): popup shows feed freshness; the refresh
glyph's tooltip can appear.

Reads main.qml as text (no Plasma or QML runtime); ageText() is also
executed with node when available.
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_issue_219_feature import QML, block  # noqa: E402


def age_texts(last, nows):
    js = ("const i18n = (s, ...a) => a.reduce((t, v, k) => t.replace('%' + (k + 1), v), s);\n"
          "let lastUpdatedEpoch = " + json.dumps(last) + ";\n" + block(QML, "function ageText(") +
          "\nconsole.log(JSON.stringify(" + json.dumps(nows) + ".map(ageText)));")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True,
                                     check=True).stdout)


class TextTests(unittest.TestCase):
    def test_age_text_handles_never(self):
        body = block(QML, "function ageText(")
        self.assertRegex(body, r"lastUpdatedEpoch === 0\)\s+return i18n\(\"never\"\)")

    def test_timer_bound_to_expanded_without_requests(self):
        timer = block(QML, "id: ageTimer")
        # Plasma 6: expansion lives on the PlasmoidItem (root), not on the
        # Applet attached as `plasmoid`; `plasmoid.expanded` is undefined and
        # a timer bound to it never runs (the age would never advance).
        self.assertIn("running: root.expanded", timer)
        self.assertNotIn("plasmoid.expanded", QML)
        self.assertIn("triggeredOnStart: true", timer)
        self.assertIn("root.nowEpoch", timer)
        self.assertNotIn("XMLHttpRequest", timer)
        self.assertNotIn("refresh(", timer)

    def test_footer_uses_age_for_both_branches(self):
        full = block(QML, "fullRepresentation: Component")
        footer = re.search(r"text: root\.authorityReachable\s*\?(.*?)color:", full, re.S).group(1)
        self.assertEqual(footer.count("root.ageText(root.nowEpoch)"), 2)

    def test_refresh_hover_enabled(self):
        full = block(QML, "fullRepresentation: Component")
        refresh = full[full.index('text: "↻"'):]
        self.assertIn("hoverEnabled: true", block(refresh, "MouseArea"))


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class BehaviourTests(unittest.TestCase):
    def test_age_advances_with_the_clock(self):
        # What the open popup shows as the timer advances nowEpoch every 5 s.
        ticks = [1000 + 5 * i for i in range(0, 30)]
        texts = age_texts(1000, ticks)
        self.assertEqual(texts[0], "just now")
        self.assertEqual(texts[2], "10 s ago")
        self.assertEqual(texts[13], "1 min ago")
        self.assertGreater(len(set(texts)), 10)

    def test_age_text(self):
        self.assertEqual(age_texts(0, [100]), ["never"])
        self.assertEqual(age_texts(1000, [1002, 1030, 1000 + 125, 1000 + 7300, 990]),
                         ["just now", "30 s ago", "2 min ago", "2 h ago", "just now"])


if __name__ == "__main__":
    unittest.main()
