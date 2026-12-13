#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
python3 - "$root" <<'PY'
import json, pathlib, shutil, subprocess, sys, zipfile
root=pathlib.Path(sys.argv[1])
print("Candidate pin:", json.loads((root/"nixpkgs.json").read_text())["release"])
exe=shutil.which("firefox")
if not exe:
    raise SystemExit("Firefox not found")
print("Firefox:", subprocess.check_output([exe,"--version"],text=True).strip())
closure=subprocess.check_output(["nix-store","-qR",str(pathlib.Path(exe).resolve()).split("/bin/")[0]],text=True).splitlines()
found=0
for item in closure:
    if "firefox" not in pathlib.Path(item).name.lower():
        continue
    for archive in pathlib.Path(item).rglob("omni.ja"):
        try:
            with zipfile.ZipFile(archive) as z:
                entries=z.namelist()
                catalogs=[n for n in entries if n.endswith("/built_in_addons.json")]
                for n in catalogs:
                    found+=1
                    print("ARCHIVE",archive)
                    print("CATALOG",n,z.read(n).decode())
                for n in entries:
                    if n.endswith("/manifest.json") and "builtin-addons" in n:
                        print("BUILTIN",n)
                for n in entries:
                    if n.endswith("chrome.manifest") and b"builtin-addons" in z.read(n):
                        print("MAPPING",n)
                        for line in z.read(n).decode(errors="replace").splitlines():
                            if "builtin-addons" in line: print(line)
        except zipfile.BadZipFile:
            print("Unsupported archive format:",archive)
if not found:
    raise SystemExit("No built-in catalogue located; do not attempt packaging")
PY
