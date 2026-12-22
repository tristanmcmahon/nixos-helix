"""Render the local presentation script without requiring Qt."""
import json
import re

def render_layout(template, compact, colors):
    safe_colors = {key: value for key, value in colors.items()
                   if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)}
    if any(key not in safe_colors for key in ("background", "surface", "surfaceRaised", "surfaceHover", "border", "text", "accent", "selection")):
        raise ValueError("Invalid theme roles")
    return (template.replace("COMPACT", "true" if compact else "false")
            .replace("CANVAS_BACKGROUND", colors["background"])
            .replace("LIST_SURFACE", colors["surface"])
            .replace("HELIX_PALETTE", json.dumps(safe_colors)))

def layout_report_script(script):
    # Transport a primitive string through Qt/PySide, not a nested JS object.
    # Do not return page content or exception messages.
    return ("(() => { try { return JSON.stringify(" + script.strip() +
            "); } catch (error) { return JSON.stringify({ok:false,"
            "reason:'layout-exception',errorType:error instanceof TypeError?'TypeError':"
            "error instanceof ReferenceError?'ReferenceError':"
            "error instanceof RangeError?'RangeError':'Error'}); } })()")
