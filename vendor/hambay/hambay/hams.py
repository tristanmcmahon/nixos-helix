"""Per-Ham identity for the showroom: a glyph, an accent and a one-line role.

Groups match the Observatory's Ham groups (live.json ``hams[].group``). A role is written only where
the Ham's purpose is evident from its own repository; otherwise it is None and nothing is invented.
Unknown Hams get a neutral identity derived from the name, so a new Ham still renders.
"""
from __future__ import annotations

import hashlib

# name: (group, glyph, accent, role)
HAMS = {
    "hamLife": ("command", "cog", "#c9a24a", "The factory: plans, builds, reviews and presents the work"),
    "hamBay": ("command", "bay", "#d08a3c", "The Acceptance Bay: where finished work is inspected and accepted"),
    "hamComp": ("gaming", "cartridge", "#b8483e", "Library, ROM matcher and downloader for decompilation ports"),
    "hamCade": ("gaming", "joystick", "#c45a3a", "The arcade: RetroArch, ROM assets and its front end"),
    "hamTunes": ("gaming", "disc", "#b86a8c", "Native Qt music console"),
    "hamSteam": ("gaming", "valve", "#7f8fa6", "Keeps the Steam library useful across the SSDs"),
    "hamCintosh": ("platform", "terminal", "#8fa3a0", "The Mac workstation's bootstrap and health check"),
    "hamFence": ("platform", "fence", "#7d9a6a", "Networking, TLS, private DNS and remote access"),
    "hamKeyDist": ("platform", "key", "#b39a5a", "SSH key access among the home machines"),
    "hamology": ("platform", "lens", "#8f8aa8", "Operating toolkit for the media and infrastructure stack"),
    "hamLLM": ("intelligence", "lattice", "#9a7fc0", "Capability and policy layer for local models"),
    "hamSidian": ("intelligence", "crystal", "#7a74b8", "A safer, navigable derived Obsidian vault"),
    "hamYak": ("home", "speech", "#c08a5a", "Native messaging workspace"),
    "hamLights": ("home", "lamp", "#e0b04a", "Philips Hue control panel"),
    "hamWorld": ("home", "globe", "#6f9ab0", None),
    "nixos-helix": ("substrate", "helix", "#6f8fb8", "Helix: the desktop and its operating system"),
}
GLYPHS = ("cog", "bay", "cartridge", "joystick", "disc", "valve", "terminal", "fence", "key", "lens",
          "lattice", "crystal", "speech", "lamp", "globe", "helix")


def identity(name):
    """{'name', 'display', 'group', 'glyph', 'accent', 'role'} for a Ham name (None gives the unknown identity)."""
    if not isinstance(name, str) or not name:
        return {"name": None, "display": "Unattributed", "group": None, "glyph": "cog", "accent": "#8a8178", "role": None}
    if name in HAMS:
        group, glyph, accent, role = HAMS[name]
    else:
        h = hashlib.sha256(name.encode()).digest()
        group, glyph, role = None, GLYPHS[h[0] % len(GLYPHS)], None
        accent = "#%02x%02x%02x" % (120 + h[1] % 80, 110 + h[2] % 70, 100 + h[3] % 60)
    display = "Helix" if name == "nixos-helix" else name
    return {"name": name, "display": display, "group": group, "glyph": glyph, "accent": accent, "role": role}
