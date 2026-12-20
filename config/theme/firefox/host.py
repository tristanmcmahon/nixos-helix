#!/usr/bin/env python3
"""Read-only Firefox native-messaging publisher; lifetime is browser-owned."""
import ctypes
import json
import os
from pathlib import Path
import re
import select
import struct
import sys

HOST = "org.helix.firefox_theme"
ADDON = "firefox-theme@helix.local"
ROLES = dict(
    frame="background", frame_inactive="background",
    tab_background_text="textSecondary", tab_selected="surfaceRaised",
    tab_text="text", tab_line="accent", toolbar="surface", toolbar_text="text",
    toolbar_field="background", toolbar_field_text="text",
    toolbar_field_border="border", toolbar_field_focus="background",
    toolbar_field_text_focus="text", toolbar_field_border_focus="accent",
    toolbar_field_highlight="selection", toolbar_field_highlight_text="text",
    toolbar_top_separator="border", toolbar_bottom_separator="border",
    icons="textSecondary", icons_attention="accent", button_background_hover="surfaceHover",
    button_background_active="selection", popup="surfaceRaised", popup_text="text",
    popup_border="border", popup_highlight="selection", popup_highlight_text="text",
    sidebar="surface", sidebar_text="text", sidebar_border="border",
    ntp_background="background", ntp_text="text",
)

def theme_from_palette(palette):
    if palette["schemaVersion"] != 1:
        raise ValueError("unsupported palette schema")
    if palette["id"] not in ("fern", "petrol", "plum", "oxide", "amber", "rosewood", "hotdog"):
        raise ValueError("unknown palette")
    c = palette["colors"]
    if not all(isinstance(c[role], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c[role])
               for role in set(ROLES.values())):
        raise ValueError("invalid palette color")
    colors = {key: c[role] for key, role in ROLES.items()}
    # Diagnostic yellow/red surfaces need dark foregrounds; normal palettes
    # retain exactly the accepted static preview mapping.
    if palette["id"] == "hotdog":
        for key in ("toolbar_text", "icons", "tab_text", "popup_text",
                    "popup_highlight_text", "sidebar_text", "toolbar_field_highlight_text"):
            colors[key] = c["background"]
        colors["icons_attention"] = c["background"]
        colors["button_background_hover"] = c["selection"]
    return {"colors": colors}

def send(value):
    raw = json.dumps(value, separators=(",", ":")).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(raw)) + raw)
    sys.stdout.buffer.flush()

def serve(directory):
    # Watch the directory, not the replaced symlink or its immutable target.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        mask = 0x00000004 | 0x00000008 | 0x00000040 | 0x00000080 | 0x00000100 | 0x00000200 | 0x00000400 | 0x00000800
        if libc.inotify_add_watch(fd, os.fsencode(directory), mask) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch")
        previous = None
        while True:
            try:
                with (directory / "current/palette.json").open("rb") as handle:
                    raw = handle.read(16385)
                if len(raw) > 16384:
                    raise ValueError("oversize palette")
                theme = theme_from_palette(json.loads(raw))
            except (OSError, ValueError, TypeError, KeyError):
                theme = None
            if theme is not None and theme != previous:
                send(theme)
                previous = theme
            ready, _, _ = select.select([fd, sys.stdin.fileno()], [], [])
            # Browser closing its pipe ends our lifetime. No input commands.
            if sys.stdin.fileno() in ready:
                return
            events = os.read(fd, 65536)
            offset = 0
            while offset + 16 <= len(events):
                _, event_mask, _, name_length = struct.unpack_from("=iIII", events, offset)
                if event_mask & (0x00000400 | 0x00000800 | 0x00008000):
                    return
                offset += 16 + name_length
    finally:
        os.close(fd)

if __name__ == "__main__":
    directory = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "helix/theme"
    try:
        serve(directory)
    except (OSError, BrokenPipeError):
        sys.exit(1)
