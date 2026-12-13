#!/usr/bin/env python3
"""Regenerate config/plasma/desktoptheme/helix/widgets/tasks.svg from Plasma's default task-button artwork.

The Helix style has no `colors` file, so every colour still comes from the active Helix colour scheme; this only changes how
much of each frame is drawn. A task button is a nine-part frame. The idle and running states lose their fill entirely and keep
only the thin edge as a marker (faint when running, fainter when minimised); hover is a whisper of fill plus a stronger edge; the
focused window is a very soft wash with a bright marker in the scheme's focus colour.

Usage: generate-helix-plasma-style.py [DEFAULT_TASKS_SVG(Z)]   (default: the system Plasma default style)
"""
import gzip
import pathlib
import re
import sys

DEFAULT = "/run/current-system/sw/share/plasma/desktoptheme/default/widgets/tasks.svgz"
OUT = pathlib.Path(__file__).resolve().parent.parent / "config/plasma/desktoptheme/helix/widgets/tasks.svg"

# (fill-part opacity, marker-part opacity) per state; None keeps the original.
TABLE = {"normal": (0.0, 0.40), "minimized": (0.0, 0.22), "hover": (0.07, 0.55), "focus": (0.10, 0.95)}
MARKER = {"bottom", "bottomleft", "bottomright"}


def main() -> None:
    src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
    data = src.read_bytes()
    text = (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode()
    counts = {}

    def fix(match):
        state, part = match.group("state"), match.group("part")
        fill, marker = TABLE[state]
        value = marker if part in MARKER else fill
        counts[(state, part in MARKER)] = counts.get((state, part in MARKER), 0) + 1
        return match.group("head") + 'opacity="%g"' % value

    pattern = re.compile(r'(?P<head><g id="(?:north-|west-|east-)?(?P<state>normal|minimized|hover|focus)-(?P<part>[a-z]+)"[^>]*?)opacity="[0-9.]+"')
    out = pattern.sub(fix, text)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out)
    print("wrote", OUT, "adjusted", sum(counts.values()), "groups")


if __name__ == "__main__":
    main()
