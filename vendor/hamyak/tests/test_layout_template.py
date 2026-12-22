import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
from layout_template import render_layout, layout_report_script
from theme import DEFAULT

class LayoutTemplateTests(unittest.TestCase):
    def test_actual_template_in_both_modes(self):
        template = (ROOT / "desktop/chat-layout.js").read_text()
        for compact in (True, False):
            colors = dict(DEFAULT, background="#123456", surface="#ABCDEF")
            result = render_layout(template, compact, colors)
            self.assertIn("const enabled=" + ("true" if compact else "false") + ";", result)
            for token in ("COMPACT", "CANVAS_BACKGROUND", "LIST_SURFACE", "HELIX_PALETTE"):
                self.assertNotIn(token, result)
            self.assertIn("#123456", result)

    def test_repeated_tokens(self):
        self.assertEqual(render_layout("LIST_SURFACE LIST_SURFACE", True, DEFAULT),
                         DEFAULT["surface"] + " " + DEFAULT["surface"])

    def test_report_wrapper(self):
        expression="(() => { return {ok:true}; })()"
        wrapped=layout_report_script(expression+"\n")
        self.assertIn("JSON.stringify("+expression+")",wrapped)
        self.assertIn("catch (error)",wrapped)
        self.assertNotIn("error.message",wrapped)

    def test_palette_payload(self):
        import json
        colors=dict(DEFAULT, surface="#ABCDEF")
        self.assertEqual(json.loads(render_layout("HELIX_PALETTE", True, colors)), colors)
        with self.assertRaises(ValueError):
            render_layout("HELIX_PALETTE",True,dict(colors,accent="not a color"))
