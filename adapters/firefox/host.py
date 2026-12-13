"""Read-only Firefox native host. No arguments/paths supplied by browser."""
import json
import os
from pathlib import Path
import re
import struct
import sys

ROLES=("background","text","textSecondary","textMuted","warning","error","accent","accentBright","accentDeep","selection","surface","surfaceRaised","surfaceHover","border")

def read_palette(path):
    try:
        with path.open("rb") as f:
            data=f.read(16385)
        if len(data)>16384:return None
        p=json.loads(data)
        if not isinstance(p,dict) or type(p.get("schemaVersion")) is not int or p["schemaVersion"]!=1 or p.get("appearance") not in ("light","dark"):return None
        colors=p.get("colors")
        if not isinstance(colors,dict) or any(not isinstance(colors.get(k),str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",colors[k]) for k in ROLES):return None
        if not isinstance(p.get("id"),str) or not re.fullmatch(r"[a-z0-9-]{1,32}",p["id"]):return None
        return {"schemaVersion":1,"id":p["id"],"appearance":p["appearance"],"colors":{k:colors[k] for k in ROLES}}
    except (OSError,ValueError,TypeError):return None

def main():
    path=Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"helix/theme/current/palette.json"
    while True:
        head=sys.stdin.buffer.read(4)
        if len(head)!=4:return
        n=struct.unpack("=I",head)[0]
        if not 0<n<=1024:return
        data=sys.stdin.buffer.read(n)
        if len(data)!=n:return
        try:request=json.loads(data)
        except (ValueError,TypeError):return
        if request!={"op":"palette"}:return
        out=json.dumps({"palette":read_palette(path)}).encode()
        sys.stdout.buffer.write(struct.pack("=I",len(out))+out)
        sys.stdout.buffer.flush()

if __name__=="__main__":main()
