#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
python3 - "$root" <<'PY'
import json
from pathlib import Path
import sys

source = Path(sys.argv[1]) / "config/theme/firefox"
home = Path.home()
preview = home / ".local/share/helix/firefox-live-preview"
manifest = home / ".mozilla/native-messaging-hosts/org.helix.firefox_theme.json"
desired = {"name": "org.helix.firefox_theme", "description": "Read-only Helix palette",
           "path": str(preview / "host.py"), "type": "stdio",
           "allowed_extensions": ["firefox-theme@helix.local"]}
managed = Path("/etc/helix/firefox/native-host.json")
managed_link = manifest.is_symlink() and managed.exists() and manifest.resolve() == managed.resolve()
if not managed_link and (manifest.is_symlink() or (manifest.exists() and json.loads(manifest.read_text()) != desired)):
    raise SystemExit("Refusing to remove an unowned native host registration")
if preview.is_symlink():
    raise SystemExit("Refusing symlinked preview directory")
names = ("manifest.json", "background.js", "host.py")
for name in names:
    target = preview / name
    if target.is_symlink() or (target.exists() and target.read_bytes() != (source / name).read_bytes()):
        raise SystemExit("Refusing to remove modified preview: " + str(target))
if not managed_link:
    manifest.unlink(missing_ok=True)
for name in names:
    (preview / name).unlink(missing_ok=True)
if preview.exists() and not any(preview.iterdir()):
    preview.rmdir()
print("Owned live preview removed; unrelated Firefox files untouched.")
PY
