#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
python3 - "$root" <<'PY'
import json
import os
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
source = root / "config/theme/firefox"
home = Path.home()
preview = home / ".local/share/helix/firefox-live-preview"
manifest = home / ".mozilla/native-messaging-hosts/org.helix.firefox_theme.json"
host = preview / "host.py"
desired = {"name": "org.helix.firefox_theme", "description": "Read-only Helix palette",
           "path": str(host), "type": "stdio", "allowed_extensions": ["firefox-theme@helix.local"]}
if manifest.is_symlink() or (manifest.exists() and json.loads(manifest.read_text()) != desired):
    raise SystemExit("Existing native messaging manifest is not owned by this preview")
preview.mkdir(parents=True, exist_ok=True, mode=0o700)
for name in ("manifest.json", "background.js", "host.py"):
    target = preview / name
    if target.is_symlink():
        raise SystemExit("Refusing symlink in preview")
    shutil.copyfile(source / name, target)
host.chmod(0o700)
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text(json.dumps(desired, indent=2) + "\n")
print("Load temporary add-on:", preview / "manifest.json")
print("Remove the old static preview first. No browser restart needed for the new theme.")
PY
