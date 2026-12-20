"""Verify signed artifact payload matches the reviewed extension; Firefox verifies the signature."""
import json
from pathlib import Path
import sys
import zipfile

def verify(path, source):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("duplicate XPI entries")
        allowed = {"manifest.json", "background.js"}
        if not allowed.issubset(names) or any(
            name not in allowed and not name.startswith("META-INF/") for name in names
        ):
            raise ValueError("unexpected XPI payload")
        if not any(name.startswith("META-INF/") and not name.endswith("/") for name in names):
            raise ValueError("missing signature metadata")
        if json.loads(archive.read("manifest.json")) != json.loads((source / "manifest.json").read_text()):
            raise ValueError("manifest differs from reviewed source")
        if archive.read("background.js") != (source / "background.js").read_bytes():
            raise ValueError("background script differs from reviewed source")

if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
