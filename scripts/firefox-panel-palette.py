#!/usr/bin/env python3
"""Opt in one explicitly named Firefox profile to Helix's launch-time palette."""
import argparse
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time

SOURCE = Path(__file__).resolve().parent.parent / "config/theme/firefox/chrome-panel-strip.css"
IMPORT = b'@import url("helix-panel-strip.css"); /* Helix panel palette */\n'


def install(profile: Path, palette: Path, source: Path = SOURCE) -> None:
    if not profile.is_dir() or not (profile / "prefs.js").is_file():
        raise ValueError("Select the Firefox profile directory shown in about:support")
    if not palette.is_file() or not re.search(rb"--helix-surface:\s*#[0-9a-fA-F]{6};", palette.read_bytes()):
        raise ValueError("No valid active Helix palette.css; run helix-theme --check")
    content = source.read_bytes()
    directory = profile / "chrome"
    if directory.is_symlink():
        raise ValueError("Refusing a symlinked chrome directory")
    directory.mkdir(exist_ok=True)
    css = directory / "userChrome.css"
    strip = directory / "helix-panel-strip.css"
    link = directory / "helix-panel-palette.css"
    if css.is_symlink() or (css.exists() and not css.is_file()):
        raise ValueError("Refusing a non-regular userChrome.css")
    if strip.is_symlink() or (strip.exists() and (not strip.is_file() or strip.read_bytes() != content)):
        raise ValueError("Existing helix-panel-strip.css differs; refusing to replace it")
    if os.path.lexists(link) and (not link.is_symlink() or link.readlink() != palette):
        raise ValueError("Existing helix-panel-palette.css differs; refusing to replace it")
    original = css.read_bytes() if css.exists() else b""
    if IMPORT not in original and b"helix-panel-strip.css" in original:
        raise ValueError("Existing panel import differs; inspect userChrome.css")
    # CSS permits @import only before other style rules/@namespace. Preserve
    # a leading UTF-8 BOM and optional canonical @charset as the first bytes.
    match = re.match(rb'^(?:\xef\xbb\xbf)?(?:@charset "[^"]+";[^\S\r\n]*(?:\r?\n)?)?', original)
    offset = match.end()
    revised = original if IMPORT in original else original[:offset] + IMPORT + original[offset:]
    if not strip.exists():
        strip.write_bytes(content)
    if not link.is_symlink():
        # Never resolve this path: it must follow the active-palette pointer.
        link.symlink_to(palette)
    if revised != original:
        if css.exists():
            backup = css.with_name(f"userChrome.css.backup-{time.time_ns()}")
            shutil.copy2(css, backup)
            print(f"Backup: {backup}")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(revised)
                handle.flush()
                if css.exists():
                    os.fchmod(handle.fileno(), stat.S_IMODE(css.stat().st_mode))
                os.replace(temp, css)
            finally:
                temp.unlink(missing_ok=True)
    print("Panel strip linked to the current Helix palette; restart Firefox normally.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path, help="Exact profile directory from about:support")
    args = parser.parse_args()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config").absolute()
    palette = config / "helix/theme/current/palette.css"
    try:
        install(args.profile.expanduser().absolute(), palette)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
