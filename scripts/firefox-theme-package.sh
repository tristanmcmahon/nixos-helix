#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
python3 - "$root" <<'PY'
from pathlib import Path
import sys
import zipfile

source = Path(sys.argv[1]) / "config/theme/firefox"
out = Path.home() / ".local/share/helix/firefox-signing/helix-firefox-theme.zip"
out.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for name in ("manifest.json", "background.js"):
        info = zipfile.ZipInfo(name)
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, (source / name).read_bytes())
print(out)
PY
