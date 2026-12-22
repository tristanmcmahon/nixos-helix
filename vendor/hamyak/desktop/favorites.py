"""Explicit, local Google Chat shortcuts."""
import re
from urllib.parse import urlsplit
import json
import os

def chat_link(value):
    try:
        u=urlsplit(value.strip())
        if u.scheme!="https" or u.netloc!="chat.google.com":return None
        if not re.fullmatch(r"/(?:u/[0-9]+/)?(?:dm|room)/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){0,2}/?",u.path):return None
        return "https://chat.google.com"+u.path
    except (ValueError,AttributeError):return None

def load(path):
    try:
        rows=json.loads(path.read_text())
        if not isinstance(rows,list):return []
        return [dict(label=r["label"],url=chat_link(r["url"])) for r in rows
                if isinstance(r,dict) and isinstance(r.get("label"),str)
                and 0<len(r["label"])<=100 and chat_link(r.get("url",""))][:100]
    except (OSError,ValueError,TypeError):return []

def save(path,rows):
    tmp=path.with_suffix(".tmp")
    with tmp.open("w") as f:json.dump(rows,f)
    os.chmod(tmp,0o600)
    os.replace(tmp,path)
