#!/usr/bin/env python3
"""Regenerate config/plasma/desktoptheme/helix/widgets/tasks.svg from Plasma's default task-button artwork.

The Helix style has no `colors` file, so every colour still comes from the active Helix colour scheme; this only changes how much
of each task-button frame is drawn. A frame is nine parts. All fills, corners and bottom-edge pieces are removed in every state.
What remains is a single 2 px line along the TOP edge of the button (the panel's upper edge, so it reads as part of the panel and
not as a decoration of the icon): a muted rosewood line in the scheme's focus colour for the focused window, a much dimmer neutral
line for a running (or minimised) one, and nothing for a launcher that is not running. Hover is a slightly brighter neutral line.
Urgent (attention) keeps its own colour. Geometry is identical in every state, so nothing moves when focus changes.

It also regenerates widgets/panel-background.svg from Plasma's default: square corners (the rounded ones notch the seam against
the windows below and the screen corner), a solid fill (the default is 85 percent opaque), and the shadow parts switched off (a
soft shadow falling on the terminal is a decorative seam). No margin, inset or size hint is touched, so geometry is unchanged.

Usage: generate-helix-plasma-style.py [DEFAULT_TASKS_SVG(Z)]   (default: the system Plasma default style)
"""
import gzip
import pathlib
import re
import sys

DEFAULT = "/run/current-system/sw/share/plasma/desktoptheme/default/widgets/tasks.svgz"
OUT = pathlib.Path(__file__).resolve().parent.parent / "config/plasma/desktoptheme/helix/widgets/tasks.svg"
PANEL_OUT = OUT.with_name("panel-background.svg")
SOLID_PANEL_OUT = OUT.parent.parent / "solid/widgets/panel-background.svg"
PANEL_DEFAULT = "/run/current-system/sw/share/plasma/desktoptheme/default/widgets/panel-background.svgz"
SQUARE = "M 0,0 H 6 V 6 H 0 Z"

# Opacity of the one remaining part (the top edge line) per state; every other part is 0.
TOP_LINE = {"normal": 0.22, "minimized": 0.12, "hover": 0.36, "focus": 0.78, "attention": 0.95}
# The default artwork stacks a 2 px and a 1 px strip to make a 3 px edge; the 1 px strip is removed to leave 2 px.
EXTRA_STRIP = re.compile(r'\s*<path id="[^"]*" transform="scale\(1[ ,]+-1\)" d="m5-29h26v1h-26z"[^>]*/>')
FRAME = re.compile(r'<g id="(?P<id>(?:north-|west-|east-)?(?P<state>normal|minimized|hover|focus|attention)-(?P<part>[a-z]+))"(?P<attrs>[^>]*)>')

# The visual frame and the compositor mask must describe identical rectangles.
# The default mask deliberately cuts one pixel out of each rounded corner.
MASK_CORNERS = {
    "topleft": "M 113,10 H 119 V 16 H 113 Z",
    "topright": "M 151,10 H 157 V 16 H 151 Z",
    "bottomleft": "M 113,48 H 119 V 54 H 113 Z",
    "bottomright": "M 151,48 H 157 V 54 H 151 Z",
}


def flat_panel_edges(text: str) -> str:
    """Use a single solid fill per edge and a square compositor mask."""
    for corner, path in MASK_CORNERS.items():
        pattern = rf'(<path\b[^>]*\bid="mask-{corner}"[^>]*\bd=")[^"]*(")'
        text, count = re.subn(pattern, lambda m: m.group(1) + path + m.group(2), text)
        assert count == 1, f"expected one mask-{corner}, found {count}"

    def strip_edge(match):
        # The stock side groups draw a rectangle plus a redundant 1px outline.
        # Keep the rectangle and its extent; omit only the outline path.
        group, count = re.subn(r'\n[ \t]*<path\b[^>]*/>', "", match.group(0))
        assert count <= 1, "unexpected extra panel edge artwork"
        return group

    text, count = re.subn(r'<g\s+id="(?:top|bottom|left|right)"[^>]*>.*?</g>',
                         strip_edge, text, flags=re.S)
    assert count == 4, f"expected four panel edges, found {count}"
    return text


def panel_background(text: str) -> str:
    """Square corners, solid fill, no shadow parts; every hint-* element is left exactly as it is."""
    corners = 0
    def square(match):
        nonlocal corners
        corners += 1
        return re.sub(r'(<path\b[^>]*?\bd=")[^"]*(")', r'\g<1>' + SQUARE + r'\g<2>', match.group(0), count=1, flags=re.S)
    text = re.sub(r'<g\s+id="(?:topleft|topright|bottomleft|bottomright)"[^>]*>.*?</g>', square, text, flags=re.S)
    text = text.replace("opacity:0.85", "opacity:1")
    def hide(match):
        tag = match.group(0)
        if re.search(r'\bstyle="', tag):
            return re.sub(r'\bstyle="', 'style="opacity:0;', tag, count=1)
        return tag[:-1] + ' style="opacity:0">' if not tag.endswith("/>") else tag[:-2] + ' style="opacity:0"/>'
    text = re.sub(r'<(?:g|rect|path)\b[^>]*\bid="shadow-(?:center|top|bottom|left|right|topleft|topright|bottomleft|bottomright)"[^>]*>', hide, text, flags=re.S)
    assert corners == 4, f"expected four corner parts, found {corners}"
    return flat_panel_edges(text)


def main() -> None:
    src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
    data = src.read_bytes()
    text = (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode()
    counts = {}

    def fix(match):
        state, part, attrs = match.group("state"), match.group("part"), match.group("attrs")
        value = TOP_LINE[state] if part == "top" else 0
        attrs = re.sub(r'\s+opacity="[^"]*"', "", attrs)          # some groups carry none (fully opaque by default)
        counts[(state, part == "top")] = counts.get((state, part == "top"), 0) + 1
        return '<g id="%s"%s opacity="%g">' % (match.group("id"), attrs, value)

    out = FRAME.sub(fix, text)
    out = re.sub(r'<g id="(?:north-|west-|east-)?(?:normal|minimized|hover|focus|attention)-top"[^>]*>.*?</g>',
                 lambda m: EXTRA_STRIP.sub("", m.group(0)), out, flags=re.S)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out)
    print("wrote", OUT, "adjusted", sum(counts.values()), "groups")
    pdata = pathlib.Path(PANEL_DEFAULT).read_bytes()
    ptext = (gzip.decompress(pdata) if pdata[:2] == b"\x1f\x8b" else pdata).decode()
    panel = panel_background(ptext)
    for output in (PANEL_OUT, SOLID_PANEL_OUT):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(panel)
        print("wrote", output)


if __name__ == "__main__":
    main()
