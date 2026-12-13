#!/usr/bin/env bash

set -euo pipefail

# The discovery worker's closure lists files by name (services/hamcomp-discovery.nix).
# A module the worker imports but the list omits fails on the host with an
# ImportError and silently stops all discovery, so every relative import in the
# vendored worker must be in the list, and every listed file must exist.
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo_root"
python3 - <<'PY'
import ast, pathlib, re, sys
package = pathlib.Path("vendor/hamcomp/hamcomp")
nix = pathlib.Path("services/hamcomp-discovery.nix").read_text()
block = nix[nix.index("lib.fileset.unions"):]
block = block[:block.index("];")]
listed = set(re.findall(r'"([A-Za-z0-9_/]+\.py)"', block))
missing_files = sorted(f for f in listed if not (package / f).is_file())

def local_imports(path):
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                found.add(node.module.replace(".", "/"))
            else:
                found.update(alias.name for alias in node.names)
    return found

# Walk the import graph from the entry point through only the listed files.
seen, queue = set(), ["discovery_worker.py", "bloodborne.py"]
needed = set(queue)
while queue:
    name = queue.pop()
    if name in seen:
        continue
    seen.add(name)
    path = package / name
    if not path.is_file():
        continue
    for mod in local_imports(path):
        candidates = [f"{mod}.py", f"{mod}/__init__.py"]
        hit = next((c for c in candidates if (package / c).is_file()), None)
        if hit:
            needed.add(hit)
            if "/" in mod:
                needed.add(mod.split("/")[0] + "/__init__.py")
            queue.append(hit)
unlisted = sorted(n for n in needed if n not in listed)
if missing_files or unlisted:
    print("worker closure mismatch:", {"listed but absent": missing_files, "imported but not listed": unlisted}, file=sys.stderr)
    sys.exit(1)
print("worker closure covers", len(needed) + 1, "modules")
PY
