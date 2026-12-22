"""Desktop-only, bounded Signal profile avatar retrieval."""
import base64
import binascii
import fcntl
import json
import os
import re
import subprocess

MAX_AVATAR = 4 * 1024 * 1024

def decode_avatar(output):
    value = json.loads(output)
    if not isinstance(value, dict):
        return None
    data = value.get("data")
    if not isinstance(data, str) or len(data) > ((MAX_AVATAR + 2) // 3) * 4:
        return None
    try:
        decoded = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        return None
    return decoded if 0 < len(decoded) <= MAX_AVATAR else None

def fetch_avatar(engine, peer):
    if not isinstance(peer,str) or not re.fullmatch(r"\+[1-9][0-9]{6,14}",peer):
        return None
    try:
        profile=engine.STATE/"signal"
        if not profile.is_dir() or profile.is_symlink() or profile.stat().st_uid != os.getuid() or profile.stat().st_mode & 0o077:
            return None
        with (engine.STATE/"receive.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            base=["--data-dir",str(profile),"-o","json"]
            accounts=json.loads(engine.run([*base,"listAccounts"],timeout=15))
            if not isinstance(accounts,list) or len(accounts)!=1 or not isinstance(accounts[0],dict):
                return None
            account=accounts[0].get("number") or accounts[0].get("aci")
            if not isinstance(account,str) or not account or accounts[0].get("number")==peer:
                return None
            contacts=json.loads(engine.run([*base,"listContacts","--all-recipients",peer],timeout=15))
            if not engine.contact_check(contacts,peer)["ok"]:
                return None
            # Official signal-cli 0.14.10 command, no direct database reads.
            # The CLI may refresh the recipient profile using Signal.
            return decode_avatar(engine.run([*base,"-a",account,"getAvatar","--profile",peer],timeout=25))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError):
        return None
