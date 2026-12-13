#!/usr/bin/env python3
"""Regenerate config/plasma/desktoptheme/helix/widgets/tasks.svg from Plasma's default task-button artwork.

The Helix style has no `colors` file, so every colour still comes from the active Helix colour scheme; this only changes how much
of each task-button frame is drawn. A frame is nine parts. All fills, corners and bottom-edge pieces are removed in every state.
What remains is a single 2 px line along the TOP edge of the button (the panel's upper edge, so it reads as part of the panel and
not as a decoration of the icon): a muted rosewood line in the scheme's focus colour for the focused window, a much dimmer neutral
line for a running (or minimised) one, and nothing for a launcher that is not running. Hover is a slightly brighter neutral line.
Urgent (attention) keeps its own colour. Geometry is identical in every state, so nothing moves when focus changes.

Usage: generate-helix-plasma-style.py [DEFAULT_TASKS_SVG(Z)]   (default: the system Plasma default style)
"""
import gzip
import pathlib
import re
import sys

DEFAULT = "/run/current-system/sw/share/plasma/desktoptheme/default/widgets/tasks.svgz"
OUT = pathlib.Path(__file__).resolve().parent.parent / "config/plasma/desktoptheme/helix/widgets/tasks.svg"

# Opacity of the one remaining part (the top edge line) per state; every other part is 0.
TOP_LINE = {"normal": 0.22, "minimized": 0.12, "hover": 0.36, "focus": 0.78, "attention": 0.95}
# The default artwork stacks a 2 px and a 1 px strip to make a 3 px edge; the 1 px strip is removed to leave 2 px.
EXTRA_STRIP = re.compile(r'\s*<path id="[^"]*" transform="scale\(1[ ,]+-1\)" d="m5-29h26v1h-26z"[^>]*/>')
FRAME = re.compile(r'<g id="(?P<id>(?:north-|west-|east-)?(?P<state>normal|minimized|hover|focus|attention)-(?P<part>[a-z]+))"(?P<attrs>[^>]*)>')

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


if __name__ == "__main__":
    main()
