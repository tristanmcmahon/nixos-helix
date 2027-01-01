"""CONTRACT ACCOUNTING
R1: MET | extension/inbox.css:@media (forced-colors: active) block | InboxForcedColorsTests.test_balanced_ascii_and_no_new_important
R2: MET | decomposition note only (hamYak/C2); no code needed | n/a
R3: MET | extension/inbox.css:@media (forced-colors: active) | InboxForcedColorsTests.test_media_block_present
R4: MET | extension/inbox.css:.entry.active outline 2px solid Highlight | InboxForcedColorsTests.test_active_entry_outline_highlight
R5: MET | extension/inbox.css:button:focus-visible,input:focus-visible outline-color | InboxForcedColorsTests.test_focus_visible_outline_color_highlight
R6: MET | extension/inbox.css (brace count) | InboxForcedColorsTests.test_balanced_ascii_and_no_new_important
R7: MET | extension/inbox.css:.entry.active{background:var(--accent)} untouched | InboxForcedColorsTests.test_existing_active_background_kept
Note: tests were written without being run (no execution available).

Earlier accounting, kept as is (newer work from #106 follows the first line of each block unchanged):
R1: MET | tests/test_plane_theme.py:ManageIdleLabelTests (uses _effective surface fallback; no hex added to template) | ManageIdleLabelTests.test_idle_manage_uses_text_secondary_and_contrast
R2: MET | decomposition note only (hamYak/C3); no code needed | n/a
R3: MET | desktop/theme.py:stylesheet | ManageIdleLabelTests.test_idle_manage_uses_text_secondary_and_contrast
R4: MET | desktop/theme.py:stylesheet | ManageIdleLabelTests.test_idle_manage_uses_text_secondary_and_contrast
R5: MET | desktop/theme.py:stylesheet (hover, pressed, focus lines untouched) | ManageIdleLabelTests.test_manage_hover_pressed_focus_unchanged
R6: MET | desktop/theme.py:stylesheet (palette role only) | ManageIdleLabelTests.test_idle_manage_uses_text_secondary_and_contrast
R7: MET | desktop/theme.py:stylesheet (palette role only) | PaletteLegibilityTests.test_no_hex_literal_in_template
Note: tests were written without being run (no execution available).

Earlier accounting, kept as is:
R1: MET | extension/signal.css:button:active:not(:disabled) | PaneActiveFeedbackTests.test_signal_generic_active_rule
R2: MET | extension/inbox.css:button:active:not(:disabled) | PaneActiveFeedbackTests.test_inbox_generic_active_rule
R3: MET | extension/signal.css (generic rule after hover, before .composer rules) | PaneActiveFeedbackTests.test_signal_generic_before_composer_active
R4: MET | extension/signal.css:.composer button:active (untouched) | PaneActiveFeedbackTests.test_composer_active_rule_unchanged
R5: MET | extension/inbox.css, extension/signal.css (all active rules use :not(:disabled)) | PaneActiveFeedbackTests.test_no_active_rule_targets_disabled_or_transform_in_inbox
Note: tests were written without being run (no execution available).

Earlier accounting (rail disabled work), kept as is:
R1: MET | desktop/theme.py:stylesheet (findChat:disabled textMuted, border) | RailDisabledTests.test_find_chat_disabled_rule
R2: MET | desktop/theme.py:stylesheet (manage:disabled textMuted, transparent background) | RailDisabledTests.test_manage_disabled_rule
R3: MET | desktop/theme.py:stylesheet (disabled after hover, pressed, focus) | RailDisabledTests.test_disabled_after_hover_and_pressed
R4: MET | desktop/theme.py:stylesheet (existing palette keys only) | RailDisabledTests.test_formats_without_keyerror_and_hotdog
R5: MET | existing tests untouched; DECORATIVE and PAIRS gained entries for the new rules | RailDisabledTests.test_existing_rules_kept
Note: tests were written without being run (no execution available).

Earlier accounting (inbox hover work), kept as is:
R1: MET | extension/inbox.css:--hover in :root | InboxHoverTests.test_hover_property_differs
R2: MET | extension/inbox.css:.entry:hover:not(.active) | InboxHoverTests.test_hover_rule_uses_var_hover
R3: MET | extension/inbox.css:.entry.active (unchanged) | InboxHoverTests.test_active_rule_keeps_accent
R4: MET | extension/inbox.css (rule appended at end) | InboxHoverTests.test_hover_rule_after_generic_button_hover
R5: MET | extension/inbox.css (append only) | InboxHoverTests.test_braces_balance_and_selectors_kept
Note: tests were written without being run (no execution available).

Earlier accounting (placeholder work), kept as is:
R1: MET | desktop/theme.py:stylesheet | PlaceholderColourTests.test_default_placeholder_rule
R2: MET | desktop/theme.py:stylesheet | PlaceholderColourTests.test_default_disabled_placeholder_rule
R3: MET | desktop/theme.py:stylesheet | PlaceholderColourTests.test_custom_palette_uses_own_values
R4: MET | desktop/theme.py:stylesheet (existing rules untouched) | PlaceholderColourTests.test_existing_rules_still_present
R5: MET | tests/test_plane_theme.py:contrast | PlaceholderColourTests.test_text_secondary_contrast_on_surface
Note: tests were written without being run (no execution available).

Earlier accounting (inactive selection work), kept as is:
R1: MET | desktop/theme.py:stylesheet (surfaceHover falls back to background) | InactiveSelectionTests.test_bright_surface_fallback_formats_and_passes
R2: MET | desktop/theme.py:stylesheet | InactiveSelectionTests.test_rule_exists_after_selected
R3: MET | desktop/theme.py:stylesheet | InactiveSelectionTests.test_rule_exists_after_selected
R4: MET | desktop/theme.py:stylesheet | InactiveSelectionTests.test_keeps_2px_accent_left_border
R5: MET | desktop/theme.py:stylesheet | InactiveSelectionTests.test_text_contrast_on_all_palettes
R6: MET | desktop/theme.py:stylesheet (selected and focus lines untouched) | InactiveSelectionTests.test_selected_and_focus_rules_unchanged
Note: tests were written without being run (no execution available).

Earlier accounting for the disabled menu line edit work, kept as is:
R1: MET | tests/test_plane_theme.py:DisabledMenuLineEditTests | DisabledMenuLineEditTests.test_bright_surface_fallback_formats
R2: MET | desktop/theme.py:stylesheet | DisabledMenuLineEditTests.test_default_rules_present
R3: MET | desktop/theme.py:stylesheet | DisabledMenuLineEditTests.test_default_rules_present
R4: MET | tests/test_plane_theme.py:PAIRS (textMuted on background 4.5, same as composer-disabled) | DisabledMenuLineEditTests.test_disabled_contrast_all_palettes
R5: MET | desktop/theme.py:stylesheet | DisabledMenuLineEditTests.test_line_edit_disabled_after_focus
R6: MET | desktop/theme.py:stylesheet (palette roles only) | DisabledMenuLineEditTests.test_no_placeholder_or_hex_added
Note: tests were written without being run (no execution available).

Earlier accounting (earlier work), kept as is:
R1: MET | tests/test_plane_theme.py:HandlePressedTests | HandlePressedTests.test_hotdog_keeps_background_and_accent_and_no_placeholders
R2: MET | decomposition note only (hamYak/C2); no code needed | n/a
R3: MET | desktop/theme.py:stylesheet | HandlePressedTests.test_pressed_rules_exist_after_hover_on_all_palettes
R4: MET | desktop/theme.py:stylesheet | HandlePressedTests.test_pressed_rules_exist_after_hover_on_all_palettes
R5: MET | desktop/theme.py:stylesheet | HandlePressedTests.test_pressed_rules_exist_after_hover_on_all_palettes
R6: MET | desktop/theme.py:stylesheet (accent passes 3:1 on all seven, so accentBright fallback not needed) | HandlePressedTests.test_pressed_contrast_against_track_background
R7: MET | desktop/theme.py:stylesheet | HandlePressedTests.test_no_placeholder_remains
Note: tests were written without being run (no execution available).

Earlier accounting, kept as is (its R-numbers refer to that earlier work):
R1: MET | desktop/theme.py:stylesheet | GenericPressedTests.test_generic_pressed_rule_default
R2: MET | desktop/theme.py:stylesheet | GenericPressedTests.test_generic_pressed_rule_order
R3: MET | desktop/theme.py:stylesheet (#primary:pressed untouched) | GenericPressedTests.test_primary_pressed_keeps_accent
R4: MET | tests/test_plane_theme.py:PALETTES (seven palettes) | GenericPressedTests.test_generic_pressed_on_all_palettes
R5: MET | desktop/theme.py:stylesheet | GenericPressedTests.test_default_formats_without_keyerror
Note: tests were written without being run (no execution available).

Earlier accounting for the disabled-send work, kept as is:
R1: MET | tests/test_plane_theme.py:DisabledSendTests | DisabledSendTests.test_disabled_send_rule_acceptance
R2: MET | desktop/theme.py:stylesheet | DisabledSendTests.test_disabled_send_rule_acceptance
R3: MET | desktop/theme.py:stylesheet | DisabledSendTests.test_disabled_send_rule_acceptance
R4: MET | desktop/theme.py:stylesheet | DisabledSendTests.test_disabled_composer_rule
R5: MET | desktop/theme.py:stylesheet | DisabledSendTests.test_disabled_send_hotdog_fallback
R6: MET | no existing test or constant edited | PlaneThemeTests.test_plane_header_and_readable_typography

Earlier accounting for the secondary-button pressed work, kept as is:
R1: MET | desktop/theme.py:stylesheet (:pressed rules for findChat, manage, quiet) | PaletteLegibilityTests.test_secondary_button_pressed_rules
R2: MET | desktop/theme.py:stylesheet (each pressed rule directly after its :hover rule) | PaletteLegibilityTests.test_secondary_button_pressed_rules
R3: MET | tests/test_plane_theme.py:PAIRS (selectionInk vs selection 4.5 on all seven palettes) | PaletteLegibilityTests.test_secondary_button_pressed_rules
R4: MET | hover, focus and disabled rules untouched | PaletteLegibilityTests.test_every_border_is_accounted_for

Plane theme tests: stylesheet shape, and legibility on the seven Helix palettes.

Earlier accounting for the history-pane focus work, kept as is:
R1: MET | desktop/theme.py:stylesheet (QTextBrowser:focus border accent) | PaletteLegibilityTests.test_history_pane_focus_ring
R2: MET | desktop/theme.py:stylesheet (QTextBrowser border:1px solid transparent, no border:0) | PaletteLegibilityTests.test_history_pane_focus_ring
R3: MET | tests/test_plane_theme.py:PAIRS (accent vs background 3.0 on all seven palettes) | PaletteLegibilityTests.test_history_pane_focus_ring
R4: MET | existing rules untouched | PaletteLegibilityTests.test_every_border_is_accounted_for

Earlier accounting for the rail-button focus work, kept as is:
R1: MET | desktop/theme.py:stylesheet (QPushButton#findChat:focus accent) | PaletteLegibilityTests.test_rail_button_focus_rules_on_all_palettes
R2: MET | desktop/theme.py:stylesheet (QPushButton#manage:focus accent) | PaletteLegibilityTests.test_rail_button_focus_rules_on_all_palettes
R3: MET | desktop/theme.py:stylesheet (manage border:1px solid transparent, padding 5px 9px) | PaletteLegibilityTests.test_rail_button_focus_rules_on_all_palettes
R4: MET | tests/test_plane_theme.py:PAIRS (accent vs background/surface/surfaceRaised at 3.0; not executed) | PaletteLegibilityTests.test_pairs_legible_on_all_palettes
R5: MET | existing rules untouched; tests written without being run | PaletteLegibilityTests.test_every_border_is_accounted_for

Earlier accounting (earlier work), kept as is:
R1: MET | desktop/theme.py:stylesheet (scrollbar handles use textMuted) | PlaneThemeTests.test_horizontal_scrollbar_and_tooltip
R2: MET | desktop/theme.py:stylesheet (splitter handle textMuted, hover accent) | PlaneThemeTests.test_splitter_handle_uses_text_muted_and_accent_hover
R3: MET | tests/test_plane_theme.py:PAIRS (handle pairs at 3.0; not executed) | PaletteLegibilityTests.test_pairs_legible_on_all_palettes
R4: MET | tests/test_plane_theme.py:DECORATIVE (handle selectors removed) | PaletteLegibilityTests.test_every_border_is_accounted_for
R5: MET | desktop/theme.py:stylesheet (no hex literals added) | PaletteLegibilityTests.test_no_hex_literal_in_template

Earlier accounting for the focus and disabled-rule work (hamYak#31), kept as is:
R1: MET | desktop/theme.py:stylesheet (focus rules for QLineEdit, list items, Send; palette roles only; no geometry change) | PaletteLegibilityTests.test_focus_rules_shape_and_order
R2: MET | desktop/theme.py:stylesheet (QLineEdit:focus border-color accent vs textMuted) | PaletteLegibilityTests.test_focus_colours_differ_from_unfocused_on_all_palettes
R3: MET | desktop/theme.py:stylesheet (QListWidget::item:focus 2px left border accentBright; outline:0 kept) | PaletteLegibilityTests.test_focus_rules_shape_and_order
R4: MET | desktop/theme.py:stylesheet (QPushButton#primary:focus border-color text, after base primary rule, vs accentBright) | PaletteLegibilityTests.test_focus_colours_differ_from_unfocused_on_all_palettes
R5: MET | desktop/theme.py:stylesheet (disabled, hover, pressed rules untouched) | PaletteLegibilityTests.test_disabled_rules_exist_in_order
R6: MET | tests/test_plane_theme.py:PAIRS (focus pairs at 3.0, items also against selection) | PaletteLegibilityTests.test_focus_colours_differ_from_unfocused_on_all_palettes
R7: MET | desktop/theme.py:stylesheet | PaletteLegibilityTests.test_focus_rules_shape_and_order
R8: MET | tests/test_plane_theme.py:PAIRS | PaletteLegibilityTests.test_pairs_legible_on_all_palettes (written without running; not executed)
R9: MET | desktop/theme.py:stylesheet | PaletteLegibilityTests.test_focus_rules_shape_and_order
R10: MET | earlier tests unchanged (not run) | PlaneThemeTests.test_primary_hover_and_pressed_feedback
R11: MET | desktop/theme.py:stylesheet | PaletteLegibilityTests.test_no_hex_literal_in_template
R12: MET | dependency on hamYak#24 noted; no code needed | n/a
"""
import inspect
import re
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import theme
from theme import DEFAULT, contrast_ink, stylesheet, HEADER_HEIGHT, HEADER_INSET, HEADER_GAP

_BASE = dict(background="#0B0D0C", text="#E4E8E5", textSecondary="#AEB8B1",
             textMuted="#7E8981", warning="#D6AD63", error="#D77A78")
_THEME_ROLES = ("accent", "accentBright", "accentDeep", "selection",
                "surface", "surfaceRaised", "surfaceHover", "border")


def _palette(values, **override):
    return dict(_BASE, **dict(zip(_THEME_ROLES, values.split())), **override)


PALETTES = {
    "fern": _palette("#67B87A #81C995 #3E7650 #315E3E #181C19 #232824 #303832 #3A443C"),
    "petrol": _palette("#5FA8A3 #79C2BC #386D69 #2D5754 #171D1C #222B29 #2E3937 #394846"),
    "plum": _palette("#A47AB8 #C096D0 #654A73 #50395B #1C181E #29232C #37303A #473C4B"),
    "oxide": _palette("#BE7A55 #D69772 #794C35 #603B2B #1D1917 #2B2521 #39312C #4A4039"),
    "amber": _palette("#C3A35D #D8BC7A #786537 #5D4E2C #1D1B16 #2A2720 #38342A #494435"),
    "rosewood": _palette("#C48782 #DEA49E #865D59 #674441 #19191A #202022 #2A2829 #3B3839",
                         background="#171719"),
    "hotdog": _palette("#FF0000 #FFFFFF #C00000 #FF0000 #FFFF00 #FF0000 #000000 #FFFFFF"),
}


def _luminance(color):
    def linear(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r, g, b = map(linear, bytes.fromhex(color[1:]))
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    """WCAG 2 contrast ratio, using the luminance contrast_ink uses."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def _effective(palette):
    """Roles as stylesheet() sees them: computed inks and the surface fallback."""
    c = dict(palette)
    c["selectionInk"] = contrast_ink(c["selection"])
    c["primaryHoverInk"] = contrast_ink(c["accentDeep"])
    c["primaryPressedInk"] = contrast_ink(c["accent"])
    if contrast_ink(c["surface"]) == "#000000":
        for role in ("surface", "surfaceRaised", "surfaceHover"):
            c[role] = c["background"]
    return c


# (foreground role, background role, minimum ratio, stylesheet selector)
# 4.5 = enabled text; 3.0 = identifying border against the window background.
PAIRS = [
    ("text", "background", 4.5, "QWidget"),
    ("text", "surface", 4.5, "QFrame#rail QLabel"),
    ("textSecondary", "surface", 4.5, "QLabel#sectionLabel"),
    ("textSecondary", "background", 4.5, "QLabel#sectionLabel"),
    ("textSecondary", "surfaceRaised", 4.5, "QFrame#conversationHeader QLabel#muted"),
    ("selectionInk", "selection", 4.5, "QLabel#profileAvatar"),
    ("textSecondary", "background", 4.5, "QPushButton#quiet"),
    ("text", "surfaceHover", 4.5, "QPushButton#quiet:hover"),
    ("accent", "background", 3.0, "QPushButton#quiet:focus"),
    ("selectionInk", "selection", 4.5, "QPushButton#quiet:pressed"),
    ("selectionInk", "selection", 4.5, "QPushButton#findChat:pressed"),
    ("selectionInk", "selection", 4.5, "QPushButton#manage:pressed"),
    ("textSecondary", "surfaceRaised", 4.5, "QPushButton#findChat"),
    ("textMuted", "background", 3.0, "QPushButton#findChat"),
    ("text", "surfaceHover", 4.5, "QPushButton#findChat:hover"),
    ("textSecondary", "surface", 4.5, "QPushButton#manage"),
    ("text", "surfaceHover", 4.5, "QPushButton#manage:hover"),
    ("accent", "background", 3.0, "QPushButton#findChat:focus"),
    ("accent", "surface", 3.0, "QPushButton#findChat:focus"),
    ("accent", "surfaceRaised", 3.0, "QPushButton#findChat:focus"),
    ("accent", "background", 3.0, "QPushButton#manage:focus"),
    ("accent", "surface", 3.0, "QPushButton#manage:focus"),
    ("text", "surfaceRaised", 4.5, "QMenu"),
    ("selectionInk", "selection", 4.5, "QMenu::item:selected"),
    ("accent", "background", 4.5, "QLabel#brand"),
    ("textSecondary", "background", 4.5, "QLabel#muted"),
    ("text", "surface", 4.5, "QLineEdit,QTextEdit"),
    ("textMuted", "background", 3.0, "QLineEdit,QTextEdit"),
    ("selectionInk", "selection", 4.5, "QLineEdit,QTextEdit selection"),
    ("textSecondary", "background", 4.5, "QListWidget::item"),
    ("selectionInk", "selection", 4.5, "QListWidget::item:selected"),
    ("accent", "background", 3.0, "QListWidget::item:selected"),
    ("textSecondary", "surfaceHover", 4.5, "QListWidget::item:hover:!selected"),
    ("text", "surfaceHover", 4.5, "QListWidget::item:selected:!active"),
    ("accent", "background", 3.0, "QListWidget::item:selected:!active"),
    ("text", "surfaceRaised", 4.5, "QPushButton"),
    ("textMuted", "background", 3.0, "QPushButton"),
    ("text", "surfaceHover", 4.5, "QPushButton:hover"),
    ("accent", "background", 3.0, "QPushButton:focus"),
    ("selectionInk", "selection", 4.5, "QPushButton#primary"),
    ("accentBright", "background", 3.0, "QPushButton#primary"),
    ("primaryHoverInk", "accentDeep", 4.5, "QPushButton#primary:hover"),
    ("primaryPressedInk", "accent", 4.5, "QPushButton#primary:pressed"),
    ("textMuted", "background", 4.5, "QPushButton#primary:disabled"),
    ("textMuted", "background", 3.0, "QPushButton#primary:disabled"),
    ("textMuted", "background", 4.5, "QTextEdit#messageComposer:disabled"),
    ("text", "background", 4.5, "QTextBrowser"),
    ("accent", "background", 3.0, "QTextBrowser:focus"),
    ("text", "surface", 4.5, "QTextEdit#messageComposer"),
    ("textMuted", "background", 3.0, "QTextEdit#messageComposer"),
    ("accent", "background", 3.0, "QTextEdit#messageComposer:focus"),
    ("text", "surfaceRaised", 4.5, "QToolTip"),
    ("accent", "background", 3.0, "QLineEdit:focus"),
    ("accentBright", "background", 3.0, "QListWidget::item:focus"),
    ("accentBright", "selection", 3.0, "QListWidget::item:focus"),
    ("text", "background", 3.0, "QPushButton#primary:focus"),
    ("text", "selection", 3.0, "QPushButton#primary:focus"),
    ("textMuted", "background", 3.0, "QScrollBar::handle:vertical"),
    ("textMuted", "background", 3.0, "QScrollBar::handle:horizontal"),
    ("textMuted", "background", 3.0, "QSplitter#messagingSplit::handle"),
    ("textSecondary", "background", 3.0, "QScrollBar::handle:hover"),
    ("textMuted", "background", 4.5, "QLineEdit:disabled"),
    ("textMuted", "background", 4.5, "QPushButton#findChat:disabled"),
    ("textMuted", "background", 4.5, "QPushButton#manage:disabled"),
]

# Borders that identify no control, keyed by stylesheet selector.
DECORATIVE = {
    "QFrame#rail": "rail edge only separates the rail from the pane",
    "QFrame#conversationHeader": "header rule only separates the header from the transcript",
    "QMenu": "menu border frames a popup that is already raised",
    "QMenu::separator": "menu separator is a divider between items",
    "QToolTip": "tooltip border frames transient help text",
    "QLineEdit:disabled": "disabled field is inert; its quiet border need not identify a control",
    "QPushButton#findChat:disabled": "disabled button is inert; its quiet border need not identify a control",
}

_SENTINELS = {role: "#%02X%02X%02X" % (1 + i, 2 + i, 3 + i)
              for i, role in enumerate(DEFAULT)}


def _border_uses():
    """(selector, role) for every border colour the stylesheet emits."""
    by_color = {v: k for k, v in _SENTINELS.items()}
    uses = set()
    for line in stylesheet(_SENTINELS).splitlines():
        if " {" not in line:
            continue
        selector, body = line.rstrip("}").split(" {", 1)
        for decl in body.split(";"):
            prop, _, value = decl.partition(":")
            if prop.startswith("border") and not prop.startswith("border-radius"):
                for color, role in by_color.items():
                    if color in value:
                        uses.add((selector, role))
            elif prop == "background" and value == _SENTINELS["border"]:
                uses.add((selector, "border"))
    return uses


class PaletteLegibilityTests(unittest.TestCase):
    def test_palettes_shape(self):
        self.assertEqual(list(PALETTES), ["fern", "petrol", "plum", "oxide", "amber", "rosewood", "hotdog"])
        for name, p in PALETTES.items():
            self.assertEqual(set(p), set(DEFAULT), name)
        self.assertEqual(PALETTES["rosewood"]["background"], "#171719")
        self.assertEqual(PALETTES["hotdog"]["border"], "#FFFFFF")

    def test_pairs_legible_on_all_palettes(self):
        for name, palette in PALETTES.items():
            c = _effective(palette)
            for fg, bg, minimum, selector in PAIRS:
                with self.subTest(theme=name, selector=selector, fg=fg, bg=bg):
                    ratio = contrast(c[fg], c[bg])
                    self.assertGreaterEqual(
                        ratio, minimum,
                        "%s: %s %s on %s (%s) is %.2f, needs %.1f" % (
                            name, selector, fg, bg, c[fg] + "/" + c[bg], ratio, minimum))

    def test_every_border_is_accounted_for(self):
        identifying = {(sel, fg) for fg, bg, minimum, sel in PAIRS if minimum == 3.0}
        for selector, role in sorted(_border_uses()):
            self.assertTrue(
                (selector, role) in identifying or selector in DECORATIVE,
                "border %s on %s is neither in PAIRS nor DECORATIVE" % (role, selector))
        for selector, role in sorted(_border_uses()):
            if selector in DECORATIVE and selector not in {s for s, _ in identifying}:
                self.assertEqual(role, "border", selector)
        for selector, reason in DECORATIVE.items():
            self.assertTrue(reason, selector)

    def test_no_hex_literal_in_template(self):
        source = inspect.getsource(theme.stylesheet)
        template = source[source.index('"""'):]
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", template.replace('"#000000"', "")))

    def test_disabled_rules_exist_in_order(self):
        css = stylesheet(DEFAULT)
        hover = css.index("QPushButton#primary:hover {")
        pressed = css.index("QPushButton#primary:pressed {")
        disabled = css.rindex("QPushButton#primary:disabled {")
        self.assertGreater(disabled, hover)
        self.assertGreater(disabled, pressed)
        composer = css.index("QTextEdit#messageComposer {")
        focus = css.index("QTextEdit#messageComposer:focus {")
        # rindex: the placeholder rule "QLineEdit:disabled,QTextEdit#messageComposer:disabled {"
        # also contains this text, earlier in the sheet; the colour rule is the last match.
        cdis = css.rindex("QTextEdit#messageComposer:disabled {")
        self.assertGreater(cdis, composer)
        self.assertGreater(cdis, focus)

    def test_focus_rules_shape_and_order(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QLineEdit:focus {border-color:", css)
        self.assertGreater(css.index("QLineEdit:focus {"), css.index("QLineEdit,QTextEdit {"))
        self.assertIn("QListWidget {background:transparent;border:0;outline:0}", css)
        self.assertIn("QListWidget::item:focus {border-left:2px solid ", css)
        self.assertIn("QListWidget::item {padding:8px 9px;border-radius:0px;border-left:2px solid transparent", css)
        self.assertGreater(css.index("QListWidget::item:focus {"), css.index("QListWidget::item:selected {"))
        self.assertGreater(css.index("QPushButton#primary:focus {"), css.index("QPushButton#primary {"))

    def test_focus_colours_differ_from_unfocused_on_all_palettes(self):
        for name, p in PALETTES.items():
            c = _effective(p)
            with self.subTest(theme=name):
                # input: unfocused border textMuted, focus accent
                self.assertNotEqual(c["accent"], c["textMuted"])
                # list item: focus accentBright vs transparent and selected accent stripe
                self.assertNotEqual(c["accentBright"], c["accent"])
                # Send: unfocused border accentBright, focus text
                self.assertNotEqual(c["text"], c["accentBright"])
                css = stylesheet(p)
                self.assertIn("QLineEdit:focus {border-color:%s}" % p["accent"], css)
                self.assertIn("QListWidget::item:focus {border-left:2px solid %s}" % p["accentBright"], css)
                self.assertIn("QPushButton#primary:focus {border-color:%s}" % p["text"], css)

    def test_rail_button_focus_rules_on_all_palettes(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                self.assertIn("QPushButton#findChat:focus {border-color:%s}" % p["accent"], css)
                self.assertIn("QPushButton#manage:focus {border-color:%s}" % p["accent"], css)
                manage = [l for l in css.splitlines() if l.startswith("QPushButton#manage {")]
                self.assertEqual(len(manage), 1)
                self.assertNotIn("border:0", manage[0])
                self.assertIn("border:1px solid transparent", manage[0])
                # focus rules come after the id rules they override
                self.assertGreater(css.index("QPushButton#findChat:focus {"),
                                   css.index("QPushButton#findChat {"))
                self.assertGreater(css.index("QPushButton#manage:focus {"),
                                   css.index("QPushButton#manage {"))
                c = _effective(p)
                for bg in ("background", "surface", "surfaceRaised"):
                    self.assertGreaterEqual(contrast(c["accent"], c[bg]), 3.0, (name, bg))

    def test_secondary_button_pressed_rules(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                ink = contrast_ink(p["selection"])
                for sel in ("findChat", "manage", "quiet"):
                    rule = "QPushButton#%s:pressed {background:%s;color:%s}" % (sel, p["selection"], ink)
                    self.assertIn(rule, css)
                    self.assertGreater(css.index("QPushButton#%s:pressed {" % sel),
                                       css.index("QPushButton#%s:hover {" % sel))
                c = _effective(p)
                self.assertGreaterEqual(contrast(c["selectionInk"], c["selection"]), 4.5, name)

    def test_history_pane_focus_ring(self):
        css = stylesheet(DEFAULT)
        lines = css.splitlines()
        base = [l for l in lines if l.startswith("QTextBrowser {")]
        self.assertEqual(len(base), 1)
        self.assertIn("border:1px solid transparent", base[0])
        self.assertNotIn("border:0", base[0])
        self.assertIn("QTextBrowser:focus {border:1px solid %s}" % DEFAULT["accent"], css)
        self.assertGreater(css.index("QTextBrowser:focus {"), css.index("QTextBrowser {"))
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                self.assertIn("QTextBrowser:focus {border:1px solid %s}" % p["accent"], stylesheet(p))
                c = _effective(p)
                self.assertGreaterEqual(contrast(c["accent"], c["background"]), 3.0, name)

    def test_disabled_send_background_differs_on_all_palettes(self):
        for name, palette in PALETTES.items():
            by_sel = {}
            for line in stylesheet(palette).splitlines():
                if " {" in line:
                    sel, body = line.rstrip("}").split(" {", 1)
                    by_sel.setdefault(sel, []).append(dict(
                        d.split(":", 1) for d in body.split(";") if ":" in d))
            enabled = by_sel["QPushButton#primary"][-1]["background"]
            disabled = by_sel["QPushButton#primary:disabled"][-1]
            self.assertNotEqual(disabled["background"], enabled, name)
            self.assertNotEqual(disabled["background"], palette["selection"], name)
            self.assertEqual(disabled["border"], "1px solid " + palette["textMuted"], name)


def _rules(css):
    out = {}
    for line in css.splitlines():
        if " {" in line:
            sel, body = line.rstrip("}").split(" {", 1)
            out.setdefault(sel, []).append(dict(
                d.split(":", 1) for d in body.split(";") if ":" in d))
    return out


class DisabledSendTests(unittest.TestCase):
    def test_disabled_send_rule_acceptance(self):
        css = stylesheet(DEFAULT)
        rules = _rules(css)
        enabled = rules["QPushButton#primary"][0]
        disabled = rules["QPushButton#primary:disabled"][-1]
        self.assertEqual(disabled["color"], DEFAULT["textMuted"])
        self.assertNotEqual(disabled["background"], enabled["background"])
        self.assertGreater(css.rindex("QPushButton#primary:disabled {"),
                           css.index("QPushButton#primary {"))

    def test_disabled_composer_rule(self):
        rules = _rules(stylesheet(DEFAULT))
        self.assertEqual(rules["QTextEdit#messageComposer:disabled"][-1]["color"],
                         DEFAULT["textMuted"])

    def test_disabled_send_hotdog_fallback(self):
        css = stylesheet(PALETTES["hotdog"])
        rules = _rules(css)
        for sel in ("QPushButton#primary:disabled", "QTextEdit#messageComposer:disabled"):
            bg = rules[sel][-1]["background"]
            self.assertEqual(bg, PALETTES["hotdog"]["background"], sel)
            self.assertNotIn(bg, ("#FFFF00", "#FF0000"), sel)


class DisabledMenuLineEditTests(unittest.TestCase):
    def test_default_rules_present(self):
        rules = _rules(stylesheet(DEFAULT))
        self.assertEqual(rules["QMenu::item:disabled"][-1]["color"], DEFAULT["textMuted"])
        self.assertEqual(rules["QMenu::item:disabled"][-1]["background"], "transparent")
        self.assertEqual(rules["QLineEdit:disabled"][-1]["background"], DEFAULT["background"])

    def test_rules_on_all_palettes(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                self.assertIn("QMenu::item:disabled {color:%s;background:transparent}" % p["textMuted"], css)
                self.assertIn("QLineEdit:disabled {background:%s;color:%s;border:1px solid %s}"
                              % (p["background"], p["textMuted"], p["border"]), css)
                self.assertGreater(css.index("QMenu::item:disabled {"),
                                   css.index("QMenu::item:selected {"))

    def test_line_edit_disabled_after_focus(self):
        css = stylesheet(DEFAULT)
        self.assertGreater(css.index("QLineEdit:disabled {"), css.index("QLineEdit:focus {"))

    def test_disabled_contrast_all_palettes(self):
        composer = [m for f, b, m, s in PAIRS if s == "QTextEdit#messageComposer:disabled"]
        line = [m for f, b, m, s in PAIRS if s == "QLineEdit:disabled"]
        self.assertEqual(composer, line)
        for name, p in PALETTES.items():
            c = _effective(p)
            rule = _rules(stylesheet(p))["QLineEdit:disabled"][-1]
            with self.subTest(theme=name):
                self.assertGreaterEqual(contrast(rule["color"], rule["background"]), line[0], name)
                self.assertGreaterEqual(contrast(c["textMuted"], c["background"]), line[0], name)

    def test_bright_surface_fallback_formats(self):
        bright = dict(DEFAULT, surface="#FFFF00", surfaceRaised="#FF0000", surfaceHover="#000000")
        css = stylesheet(bright)
        self.assertNotIn("%(", css)
        self.assertIn("QLineEdit:disabled {background:%s;" % bright["background"], css)
        self.assertNotIn("%(", stylesheet(PALETTES["hotdog"]))

    def test_no_placeholder_or_hex_added(self):
        for name, p in PALETTES.items():
            self.assertNotIn("%(", stylesheet(p), name)
        source = inspect.getsource(theme.stylesheet)
        for line in source.splitlines():
            if line.startswith(("QMenu::item:disabled", "QLineEdit:disabled")):
                self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", line), line)


class RailDisabledTests(unittest.TestCase):
    def test_find_chat_disabled_rule(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QPushButton#findChat:disabled {background:%s;color:%s;border:1px solid %s}"
                      % (DEFAULT["background"], DEFAULT["textMuted"], DEFAULT["border"]), css)

    def test_manage_disabled_rule(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QPushButton#manage:disabled {background:transparent;color:%s;"
                      "border:1px solid transparent}" % DEFAULT["textMuted"], css)

    def test_disabled_after_hover_and_pressed(self):
        for name, p in PALETTES.items():
            css = stylesheet(p)
            for sel in ("findChat", "manage"):
                dis = css.index("QPushButton#%s:disabled {" % sel)
                with self.subTest(theme=name, sel=sel):
                    self.assertGreater(dis, css.index("QPushButton#%s:hover {" % sel))
                    self.assertGreater(dis, css.index("QPushButton#%s:pressed {" % sel))
                    self.assertGreater(dis, css.index("QPushButton#%s:focus {" % sel))

    def test_formats_without_keyerror_and_hotdog(self):
        self.assertNotIn("%(", stylesheet(DEFAULT))
        bright = dict(DEFAULT, surface="#FFFF00", surfaceRaised="#FF0000", surfaceHover="#000000")
        css = stylesheet(bright)
        self.assertNotIn("%(", css)
        self.assertIn("QPushButton#findChat:disabled {background:%s;" % bright["background"], css)

    def test_existing_rules_kept(self):
        css = stylesheet(DEFAULT)
        for sel in ("findChat", "manage"):
            self.assertIn("QPushButton#%s:hover {background:%s;color:%s}"
                          % (sel, DEFAULT["surfaceHover"], DEFAULT["text"]), css)


class GenericPressedTests(unittest.TestCase):
    RULE = "QPushButton:pressed {background:%s;color:%s}"

    def test_generic_pressed_rule_default(self):
        css = stylesheet(DEFAULT)
        self.assertIn(self.RULE % (DEFAULT["selection"], contrast_ink(DEFAULT["selection"])), css)

    def test_generic_pressed_rule_order(self):
        css = stylesheet(DEFAULT)
        lines = css.splitlines()
        hover = lines.index("QPushButton:hover {background:%s}" % DEFAULT["surfaceHover"])
        self.assertTrue(lines[hover + 1].startswith("QPushButton:pressed {"))
        self.assertLess(css.index("QPushButton:pressed {"), css.index("QPushButton#primary"))
        self.assertEqual(css.count("\nQPushButton:pressed {"), 1)

    def test_primary_pressed_keeps_accent(self):
        rule = _rules(stylesheet(DEFAULT))["QPushButton#primary:pressed"][0]
        self.assertEqual(rule["background"], DEFAULT["accent"])

    def test_generic_pressed_on_all_palettes(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                self.assertIn(self.RULE % (p["selection"], contrast_ink(p["selection"])), css)
                c = _effective(p)
                self.assertGreaterEqual(contrast(c["selectionInk"], c["selection"]), 4.5, name)

    def test_bright_surface_fallback_leaves_pressed_rule(self):
        bright = dict(DEFAULT, surface="#FFFF00", surfaceRaised="#FF0000", surfaceHover="#000000")
        want = self.RULE % (bright["selection"], contrast_ink(bright["selection"]))
        self.assertIn(want, stylesheet(bright))
        self.assertEqual(_rules(stylesheet(bright))["QPushButton:pressed"],
                         _rules(stylesheet(dict(bright, surface="#101010")))["QPushButton:pressed"])

    def test_default_formats_without_keyerror(self):
        self.assertNotIn("%(", stylesheet(DEFAULT))


class InactiveSelectionTests(unittest.TestCase):
    SEL = "QListWidget::item:selected:!active"

    def test_rule_exists_after_selected(self):
        css = stylesheet(DEFAULT)
        self.assertIn(self.SEL + " {", css)
        self.assertGreater(css.index(self.SEL + " {"), css.index("QListWidget::item:selected {"))
        self.assertLess(css.index(self.SEL + " {"), css.index("QListWidget::item:focus {"))

    def test_keeps_2px_accent_left_border(self):
        line = next(l for l in stylesheet(DEFAULT).splitlines() if l.startswith(self.SEL + " {"))
        self.assertIn("border-left:2px solid %s" % DEFAULT["accent"], line)

    def test_text_contrast_on_all_palettes(self):
        for name, palette in PALETTES.items():
            c = _effective(palette)
            self.assertGreaterEqual(contrast(c["text"], c["surfaceHover"]), 4.5, name)

    def test_bright_surface_fallback_formats_and_passes(self):
        bright = dict(DEFAULT, surface="#FFFF00", surfaceRaised="#FF0000", surfaceHover="#000000")
        css = stylesheet(bright)
        self.assertNotIn("%(", css)
        line = next(l for l in css.splitlines() if l.startswith(self.SEL + " {"))
        self.assertIn("background:%s;" % bright["background"], line)
        self.assertGreaterEqual(contrast(bright["text"], bright["background"]), 4.5)

    def test_selected_and_focus_rules_unchanged(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QListWidget::item:selected {background:%s;color:%s;border-left:2px solid %s}"
                      % (DEFAULT["selection"], contrast_ink(DEFAULT["selection"]), DEFAULT["accent"]), css)
        self.assertIn("QListWidget::item:focus {border-left:2px solid %s}" % DEFAULT["accentBright"], css)


class HandlePressedTests(unittest.TestCase):
    SCROLL = "QScrollBar::handle"
    SPLIT = "QSplitter#messagingSplit::handle"

    def test_pressed_rules_exist_after_hover_on_all_palettes(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                scroll = "QScrollBar::handle:pressed {background:%s}" % p["accent"]
                split = "QSplitter#messagingSplit::handle:pressed {background:%s}" % p["accentBright"]
                self.assertEqual(css.count(scroll), 1)
                self.assertEqual(css.count(split), 1)
                self.assertGreater(css.index(scroll), css.index("QScrollBar::handle:hover {"))
                self.assertGreater(css.index(split),
                                   css.index("QSplitter#messagingSplit::handle:hover {"))

    def test_pressed_contrast_against_track_background(self):
        for name, p in PALETTES.items():
            c = _effective(p)
            with self.subTest(theme=name):
                self.assertGreaterEqual(contrast(c["accent"], c["background"]), 3.0, name)
                self.assertGreaterEqual(contrast(c["accentBright"], c["background"]), 3.0, name)
                scroll = _rules(stylesheet(p))["QScrollBar::handle:pressed"][-1]["background"]
                split = _rules(stylesheet(p))["QSplitter#messagingSplit::handle:pressed"][-1]["background"]
                self.assertGreaterEqual(contrast(scroll, c["background"]), 3.0, name)
                self.assertGreaterEqual(contrast(split, c["background"]), 3.0, name)

    def test_no_placeholder_remains(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                self.assertNotIn("%(", stylesheet(p))

    def test_hotdog_keeps_background_and_accent_and_no_placeholders(self):
        p = PALETTES["hotdog"]
        css = stylesheet(p)
        self.assertNotIn("%(", css)
        self.assertIn("QScrollBar:vertical {background:%s;" % p["background"], css)
        self.assertIn("QScrollBar::handle:pressed {background:%s}" % p["accent"], css)


class PlaceholderColourTests(unittest.TestCase):
    def test_default_placeholder_rule(self):
        rules = _rules(stylesheet(DEFAULT))
        found = [sel for sel, bodies in rules.items()
                 if "QLineEdit" in sel and "QTextEdit" in sel
                 and any(b.get("placeholder-text-color") == "#AEB8B1" for b in bodies)]
        self.assertTrue(found)
        self.assertIn("placeholder-text-color:#AEB8B1", stylesheet(DEFAULT))

    def test_default_disabled_placeholder_rule(self):
        css = stylesheet(DEFAULT)
        sel = "QLineEdit:disabled,QTextEdit#messageComposer:disabled"
        self.assertEqual(_rules(css)[sel][-1]["placeholder-text-color"], "#7E8981")
        self.assertGreater(css.index(sel + " {"), css.index("QLineEdit,QTextEdit {placeholder"))

    def test_custom_palette_uses_own_values(self):
        p = dict(DEFAULT, textSecondary="#123456", textMuted="#654321")
        css = stylesheet(p)
        self.assertNotIn("%(", css)
        self.assertIn("QLineEdit,QTextEdit {placeholder-text-color:#123456}", css)
        self.assertIn("QLineEdit:disabled,QTextEdit#messageComposer:disabled "
                      "{placeholder-text-color:#654321}", css)
        for name, pal in PALETTES.items():
            with self.subTest(theme=name):
                out = stylesheet(pal)
                self.assertNotIn("%(", out)
                self.assertIn("QLineEdit,QTextEdit {placeholder-text-color:%s}"
                              % pal["textSecondary"], out)
                self.assertIn("{placeholder-text-color:%s}" % pal["textMuted"], out)

    def test_existing_rules_still_present(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QLineEdit:focus {border-color:", css)
        self.assertIn("QLineEdit,QTextEdit {background:", css)
        self.assertIn("QTextEdit#messageComposer {background:", css)

    def test_text_secondary_contrast_on_surface(self):
        # WCAG 2 relative luminance and contrast ratio, computed independently.
        def lin(v):
            v /= 255
            return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

        def lum(h):
            r, g, b = (lin(x) for x in bytes.fromhex(h[1:]))
            return .2126 * r + .7152 * g + .0722 * b
        a, b = lum(DEFAULT["textSecondary"]), lum(DEFAULT["surface"])
        ratio = (max(a, b) + .05) / (min(a, b) + .05)
        self.assertGreaterEqual(ratio, 4.5)

    def test_bright_surface_fallback_keeps_text_secondary(self):
        p = PALETTES["hotdog"]
        css = stylesheet(p)
        self.assertIn("QLineEdit,QTextEdit {placeholder-text-color:%s}" % p["textSecondary"], css)


class InboxHoverTests(unittest.TestCase):
    CSS = (Path(__file__).resolve().parents[1] / "extension" / "inbox.css").read_text(encoding="utf-8")
    GENERIC = "button:hover:not(:disabled){background:var(--accent)}"
    RULE = ".entry:hover:not(.active){background:var(--hover)}"

    def _var(self, name):
        m = re.search(r"--%s:(#[0-9a-fA-F]{6})[;}]" % name, self.CSS)
        self.assertIsNotNone(m, name)
        return m.group(1).lower()

    def test_hover_property_differs(self):
        hover = self._var("hover")
        self.assertNotEqual(hover, self._var("accent"))
        self.assertNotEqual(hover, self._var("panel"))

    def test_hover_rule_uses_var_hover(self):
        self.assertEqual(self.CSS.count(self.RULE), 1)
        self.assertIn(".entry:not(.active) button.open:hover:not(:disabled){background:transparent}", self.CSS)

    def test_active_rule_keeps_accent(self):
        self.assertIn(".entry.active{background:var(--accent)}", self.CSS)

    def test_hover_rule_after_generic_button_hover(self):
        self.assertIn(self.GENERIC, self.CSS)
        self.assertGreater(self.CSS.index(self.RULE), self.CSS.index(self.GENERIC))
        self.assertGreater(
            self.CSS.index(".entry:not(.active) button.open:hover:not(:disabled)"),
            self.CSS.index(self.GENERIC))

    def test_braces_balance_and_selectors_kept(self):
        self.assertEqual(self.CSS.count("{"), self.CSS.count("}"))
        for sel in (".entry.active{", ".entry button.open{", ".remove{", "button:disabled{",
                    "button:focus-visible,input:focus-visible{", "#adopt{", "[hidden]{",
                    ".entry .protocol:empty{"):
            self.assertIn(sel, self.CSS)


class PaneActiveFeedbackTests(unittest.TestCase):
    EXT = Path(__file__).resolve().parents[1] / "extension"
    INBOX = (EXT / "inbox.css").read_text(encoding="utf-8")
    SIGNAL = (EXT / "signal.css").read_text(encoding="utf-8")
    GENERIC = "button:active:not(:disabled){background:#2a3d52}"
    COMPOSER = ".composer button:active:not(:disabled){background:#2a3d52;transform:translateY(1px)}"

    def test_signal_generic_active_rule(self):
        self.assertIn(self.GENERIC, self.SIGNAL)
        self.assertGreater(self.SIGNAL.index(self.GENERIC),
                           self.SIGNAL.index("button:hover:not(:disabled)"))

    def test_inbox_generic_active_rule(self):
        self.assertIn(self.GENERIC, self.INBOX)
        self.assertIn(".entry.active " + self.GENERIC, self.INBOX)
        self.assertGreater(self.INBOX.index(self.GENERIC),
                           self.INBOX.index("button:hover:not(:disabled)"))

    def test_signal_generic_before_composer_active(self):
        self.assertLess(self.SIGNAL.index(self.GENERIC),
                        self.SIGNAL.index(".composer button:active"))

    def test_composer_active_rule_unchanged(self):
        self.assertEqual(self.SIGNAL.count(self.COMPOSER), 1)
        self.assertEqual(self.SIGNAL.count(".composer button:active"), 1)

    def test_no_active_rule_targets_disabled_or_transform_in_inbox(self):
        for css in (self.INBOX, self.SIGNAL):
            self.assertEqual(css.count("{") , css.count("}"))
            for m in re.finditer(r"([^{}]*:active[^{}]*)\{", css):
                sel = m.group(1)
                self.assertIn(":not(:disabled)", sel)
                self.assertNotRegex(sel, r":disabled(?!\))")
        self.assertNotIn("transform", self.INBOX)


class InboxForcedColorsTests(unittest.TestCase):
    CSS = (Path(__file__).resolve().parents[1] / "extension" / "inbox.css").read_text(encoding="utf-8")
    OPEN = "@media (forced-colors: active){"

    def _block(self):
        start = self.CSS.index(self.OPEN) + len(self.OPEN)
        depth, i = 1, start
        while depth:
            c = self.CSS[i]
            depth += (c == "{") - (c == "}")
            i += 1
        return self.CSS[start:i - 1]

    def test_media_block_present(self):
        self.assertEqual(self.CSS.count(self.OPEN), 1)

    def test_active_entry_outline_highlight(self):
        b = self._block()
        self.assertIn(".entry.active{outline:2px solid Highlight;outline-offset:-2px}", b)
        self.assertIn(".entry.active .name{font-weight:600}", b)

    def test_focus_visible_outline_color_highlight(self):
        self.assertIn("button:focus-visible,input:focus-visible{outline-color:Highlight}", self._block())

    def test_footer_button_border(self):
        self.assertIn("footer button{border:1px solid ButtonText}", self._block())

    def test_existing_active_background_kept(self):
        self.assertIn(".entry.active{background:var(--accent)}", self.CSS)
        self.assertLess(self.CSS.index(".entry.active{background:var(--accent)}"),
                        self.CSS.index(self.OPEN))

    def test_balanced_ascii_and_no_new_important(self):
        self.assertEqual(self.CSS.count("{"), self.CSS.count("}"))
        self.CSS.encode("ascii")
        self.assertNotIn("!important", self._block())
        self.assertEqual(self.CSS.count("!important"), 1)


class ManageIdleLabelTests(unittest.TestCase):
    @staticmethod
    def _rule(css, selector):
        rules = [l for l in css.splitlines() if l.startswith(selector + " {")]
        assert len(rules) == 1, selector
        return rules[0]

    def test_idle_manage_uses_text_secondary_and_contrast(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                rule = self._rule(stylesheet(p), "QPushButton#manage")
                self.assertIn("color:%s;" % p["textSecondary"], rule)
                if p["textMuted"] != p["textSecondary"]:
                    self.assertNotIn(p["textMuted"], rule)
                c = _effective(p)
                self.assertGreaterEqual(
                    contrast(c["textSecondary"], c["surface"]), 4.5, name)

    def test_manage_hover_pressed_focus_unchanged(self):
        for name, p in PALETTES.items():
            with self.subTest(theme=name):
                css = stylesheet(p)
                c = _effective(p)
                self.assertIn("QPushButton#manage:hover {background:%s;color:%s}"
                              % (c["surfaceHover"], p["text"]), css)
                self.assertIn("QPushButton#manage:pressed {background:%s;color:%s}"
                              % (p["selection"], c["selectionInk"]), css)
                self.assertIn("QPushButton#manage:focus {border-color:%s}"
                              % p["accent"], css)


class PlaneThemeTests(unittest.TestCase):
    def test_native_selection_contrast(self):
        self.assertEqual(contrast_ink("#674441"), "#FFFFFF")
        self.assertEqual(contrast_ink("#FFFF00"), "#000000")
        c = dict(DEFAULT, surface="#FFFF00", surfaceRaised="#FF0000",
                 surfaceHover="#000000", selection="#FFFF00")
        css = stylesheet(c)
        self.assertIn("background:#FFFF00;color:#000000", css)
        self.assertIn("QFrame#conversationHeader {background:#0B0D0C", css)
        self.assertEqual(c["surface"], "#FFFF00")

    def test_primary_hover_and_pressed_feedback(self):
        light = dict(DEFAULT, background="#FFFFFF", surface="#F0F0F0", surfaceRaised="#EEEEEE",
                     surfaceHover="#E0E0E0", accent="#FFFF00", accentDeep="#FFEE00")
        for palette in (DEFAULT, light):
            before = dict(palette)
            css = stylesheet(palette)
            self.assertEqual(palette, before)
            self.assertNotIn("%(", css)
            self.assertIn("QPushButton#primary {background:", css)
            self.assertIn("QPushButton:focus {border-color:", css)
            rules = {line.split(" {")[0]: line for line in css.splitlines() if " {" in line}
            for sel, key in (("hover", "accentDeep"), ("pressed", "accent")):
                rule = rules["QPushButton#primary:" + sel]
                ink = contrast_ink(palette[key])
                self.assertIn("background:%s;color:%s}" % (palette[key], ink), rule)
                self.assertIn(ink, ("#000000", "#FFFFFF"))
            self.assertIn("QPushButton#primary:disabled {color:%s}" % palette["textMuted"], css)

    def test_horizontal_scrollbar_and_tooltip(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QScrollBar:vertical {background:#0B0D0C;width:7px;margin:0}", css)
        self.assertIn("QScrollBar::handle:vertical {background:#7E8981;min-height:24px;border-radius:3px}", css)
        self.assertIn("QScrollBar:horizontal {background:#0B0D0C;height:7px;margin:0}", css)
        self.assertIn("QScrollBar::handle:horizontal {background:#7E8981;min-width:24px;border-radius:3px}", css)
        self.assertIn("QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0}", css)
        self.assertIn("QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal {background:none}", css)
        self.assertIn("QScrollBar::handle:hover {background:#AEB8B1}", css)
        self.assertIn("QToolTip {background:#232824;color:#E4E8E5;border:1px solid #3A443C;padding:4px}", css)
        self.assertNotIn("%(", css)

    def test_splitter_handle_uses_text_muted_and_accent_hover(self):
        css = stylesheet(DEFAULT)
        self.assertIn("QSplitter#messagingSplit::handle {background:%s}" % DEFAULT["textMuted"], css)
        self.assertIn("QSplitter#messagingSplit::handle:hover {background:%s}" % DEFAULT["accent"], css)

    def test_plane_header_and_readable_typography(self):
        self.assertEqual((HEADER_HEIGHT, HEADER_INSET, HEADER_GAP), (44, 16, 8))
        css = stylesheet(DEFAULT)
        self.assertIn("QFrame#conversationHeader {background:#232824;border-bottom:1px solid #3A443C}", css)
        self.assertIn("QLabel#heading {font-size:16px;font-weight:600}", css)
        self.assertIn("QWidget {background:#0B0D0C;color:#E4E8E5;font-size:16px}", css)
        self.assertIn("QFrame#conversationHeader QLabel#muted {font-size:14px", css)
