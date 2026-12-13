"""Opt-in development registration. Does not edit Firefox profiles."""
import json
import os
from pathlib import Path
import sys

os.umask(0o077)
root=Path(__file__).resolve().parent
state=Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"helix-firefox"
manifests=Path.home()/".mozilla/native-messaging-hosts"
manifest=manifests/"org.helix.appearance.json"
host=state/"palette-host"
expected={"name":"org.helix.appearance","description":"Read-only Helix palette","path":str(host),"type":"stdio","allowed_extensions":["helix-appearance@helix.local"]}
def atomic(path,data,mode):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(data)
    try:
        tmp.chmod(mode)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
if manifest.exists() and json.loads(manifest.read_text())!=expected:
    sys.exit("Existing registration differs; refusing to overwrite")
if sys.argv[1:]==["--remove"]:
    manifest.unlink(missing_ok=True)
    print("Registration removed; remove temporary add-on in Firefox.")
elif not sys.argv[1:]:
    state.mkdir(mode=0o700,parents=True,exist_ok=True)
    manifests.mkdir(mode=0o700,parents=True,exist_ok=True)
    if state.is_symlink() or state.stat().st_uid!=os.getuid() or state.stat().st_mode&0o077:
        sys.exit("State directory must be private")
    atomic(host,("#!"+sys.executable+"\n"+(root/"host.py").read_text()).encode(),0o700)
    atomic(manifest,json.dumps(expected,indent=2).encode(),0o600)
    print("Load temporary add-on:",root/"extension/manifest.json")
else:sys.exit("Usage: register.py [--remove]")
