"""CONTRACT ACCOUNTING
R1: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_all_selectors_scoped_to_compact
R2: NOT MET | "Decomposes: hamYak/C2" is a tracking reference to a parent item, not a testable code behaviour; nothing to implement or assert in the allowed files
R3: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_nav_role_button_focus_visible_rule
R4: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_all_selectors_scoped_to_compact
R5: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_outline_declaration
R6: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_existing_rules_remain
R7: MET | tests/test_layout_template.py:ChatCompactFocusRingTests | test_braces_balanced
"""
import re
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


def _luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class ChatCompactFocusRingTests(unittest.TestCase):
    SCOPE = 'html[data-hamyak="compact"]'

    @classmethod
    def setUpClass(cls):
        cls.css = (ROOT / "extension/chat.css").read_text()
        cls.focus_rules = [
            (sel, body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", cls.css)
            if ":focus-visible" in sel
        ]

    def _selectors(self):
        out = []
        for sel, _ in self.focus_rules:
            out.extend(s.strip() for s in sel.split(","))
        return out

    def test_nav_role_button_focus_visible_rule(self):
        sels = self._selectors()
        for tail in ('[role="navigation"] [role="button"]:focus-visible',
                     'nav [role="button"]:focus-visible',
                     '[role="navigation"] button:focus-visible',
                     'nav button:focus-visible'):
            self.assertIn(self.SCOPE + " " + tail, sels)

    def test_all_selectors_scoped_to_compact(self):
        self.assertTrue(self.focus_rules)
        for sel in self._selectors():
            self.assertTrue(sel.startswith(self.SCOPE + " "), sel)

    def test_outline_declaration(self):
        for _, body in self.focus_rules:
            self.assertRegex(body, r"outline:\s*2px solid #9cb9d5\s*!important")
            self.assertRegex(body, r"outline-offset:\s*-2px")

    def test_existing_rules_remain(self):
        for var in ("--hy-bg", "--hy-nav", "--hy-border", "--hy-fg"):
            self.assertIn(var + ":", self.css)
        self.assertRegex(self.css, r'nav \[role="button"\]\s*\{\s*border-radius: 5px !important;')

    def test_braces_balanced(self):
        self.assertEqual(self.css.count("{"), self.css.count("}"))


class SignalSendButtonFeedbackTests(unittest.TestCase):
    TEXT = "#e0e6ee"
    HOVER = r"\.composer button:hover:not\(:disabled\)\{([^}]*)\}"
    ACTIVE = r"\.composer button:active:not\(:disabled\)\{([^}]*)\}"

    @classmethod
    def setUpClass(cls):
        cls.css = (ROOT / "extension/signal.css").read_text()

    def _bg(self, pattern):
        rule = re.search(pattern, self.css)
        self.assertIsNotNone(rule)
        bg = re.search(r"background:(#[0-9a-fA-F]{6})\b", rule.group(1))
        self.assertIsNotNone(bg)
        return bg.group(1).lower()

    def test_hover_rule_differs_from_resting(self):
        self.assertNotEqual(self._bg(self.HOVER), "var(--accent)")
        self.assertNotEqual(self._bg(self.HOVER), "#344a61")

    def test_active_rule_differs_from_hover_and_resting(self):
        active = self._bg(self.ACTIVE)
        self.assertNotEqual(active, self._bg(self.HOVER))
        self.assertNotEqual(active, "#344a61")
        self.assertIn("translateY(1px)", re.search(self.ACTIVE, self.css).group(1))

    def test_hover_and_active_contrast(self):
        for pattern in (self.HOVER, self.ACTIVE):
            self.assertGreaterEqual(_contrast(self._bg(pattern), self.TEXT), 4.5)

    def test_rules_after_base_rule(self):
        base = self.css.index(".composer button{")
        self.assertGreater(re.search(self.HOVER, self.css).start(), base)
        self.assertGreater(re.search(self.ACTIVE, self.css).start(), base)

    def test_disabled_rule_unchanged(self):
        self.assertIn("button:disabled{opacity:.45;cursor:default}", self.css)
