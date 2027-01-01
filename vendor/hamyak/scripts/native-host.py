"""Attended direct-text hamYak native host. No arbitrary commands."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

MAX = 32768
MAX_REPLY = 900_000
STATE = Path(__file__).resolve().parent.parent

def read_exact(n):
    data = sys.stdin.buffer.read(n)
    if len(data) != n:
        raise EOFError("truncated native message")
    return data

def binary():
    return Path(__file__).with_name("signal-cli.path").read_text().strip()

def run(args, timeout=45, text=None):
    with tempfile.TemporaryDirectory(prefix="hamyak-cli-") as home:
        env = {"HOME": home, "XDG_DATA_HOME": home, "XDG_CONFIG_HOME": home,
               "XDG_CACHE_HOME": home, "PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"}
        return subprocess.run([binary(), *args], env=env, capture_output=True,
                              text=True, input=text, timeout=timeout, check=True).stdout

class Busy(subprocess.SubprocessError):
    """The shared Signal profile is in use, or the backend refused to start."""

class OneShot:
    """One signal-cli process per command, serialised by receive.lock.

    The Firefox native host uses this. The desktop app uses a long-lived
    backend with the same methods (desktop/signal_daemon.py)."""
    def __init__(self, profile):
        self.base = ["--data-dir", str(profile), "-o", "json"]

    @contextlib.contextmanager
    def session(self):
        with (STATE / "receive.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Busy() from None
            yield self

    def list_accounts(self):
        return json.loads(run([*self.base, "listAccounts"]))

    def list_contacts(self, account, peer):
        # The same unscoped lookup as the attended diagnostic.
        return json.loads(run([*self.base, "listContacts", "--all-recipients", peer]))

    def send(self, account, peer, text):
        # Text goes via stdin, not argv.
        return json.loads(run([*self.base, "-a", account, "send", "--message-from-stdin", peer],
                              timeout=60, text=text))

    def receive(self, account):
        output = run([*self.base, "-a", account, "receive", "--timeout", "3",
                      "--max-messages", "20", "--ignore-attachments", "--ignore-stories",
                      "--ignore-avatars", "--ignore-stickers"])
        return [json.loads(line) for line in output.splitlines() if line.strip()]

    def avatar(self, account, peer):
        return json.loads(run([*self.base, "-a", account, "getAvatar", "--profile", peer], timeout=25))

def selected_messages(output, peer):
    return selected_items([json.loads(line) for line in output.splitlines() if line.strip()], peer)

def selected_items(items, peer):
    messages, skipped = [], 0
    if not isinstance(items, list):
        raise ValueError("unexpected receive format")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("unexpected receive format")
        envelope = item.get("envelope") or {}
        data = envelope.get("dataMessage") or {}
        outgoing = False
        sent = (envelope.get("syncMessage") or {}).get("sentMessage") or {}
        if sent.get("destinationNumber") == peer and not sent.get("editMessage"):
            data = sent
            outgoing = True
        if item.get("exception") or (not outgoing and envelope.get("sourceNumber") != peer):
            skipped += 1
            continue
        # Never display expiring/view-once, groups, attachment-only or control messages.
        # Edits, deletes, receipts and synced outgoing messages are not handled in this probe.
        if (data.get("groupInfo") is not None or data.get("expiresInSeconds") != 0
                or data.get("viewOnce") or data.get("isExpirationUpdate")
                or data.get("isEndSession") or data.get("remoteDelete")
                or not isinstance(data.get("message"), str) or not data["message"]
                or not isinstance(data.get("timestamp"), int)):
            skipped += 1
            continue
        row = {"timestamp": data["timestamp"], "text": data["message"]}
        if outgoing:
            row["outgoing"] = True
        messages.append(row)
    return messages, skipped

def contact_check(contacts, peer):
    if not isinstance(contacts, list) or any(not isinstance(row, dict) for row in contacts):
        return {"ok": False, "error": "Contact lookup returned unexpected format"}
    matches = [row for row in contacts if row.get("number") == peer]
    if len(matches) != 1:
        return {"ok": False, "error": "Contact lookup: " + str(len(matches)) +
                " exact number matches; check saved contact"}
    row = matches[0]
    if row.get("isBlocked") is not False:
        return {"ok": False, "error": "Contact is blocked or block status unknown"}
    if row.get("unregistered") is not False:
        return {"ok": False, "error": "Contact registration status not confirmed"}
    if type(row.get("messageExpirationTime")) is not int or row["messageExpirationTime"] != 0:
        return {"ok": False, "error": "Disappearing messages enabled or expiry unknown"}
    return {"ok": True, "name": row.get("name") or peer}

def allowed_contact(contacts, peer):
    return contact_check(contacts, peer)["ok"]

def send_result(result):
    if (isinstance(result, dict) and type(result.get("timestamp")) is int
            and result["timestamp"] > 0 and isinstance(result.get("results"), list)
            and result["results"] and all(isinstance(row, dict)
                 and row.get("type") == "SUCCESS" and not row.get("groupId")
                 for row in result["results"])):
        return {"ok": True, "timestamp": result["timestamp"]}
    return {"ok": False, "uncertain": True, "error": "Send not confirmed; check Signal before retrying"}

def handle(request, *, account_context=False, expected_account=None, backend=None):
    if request == {"op": "status"}:
        version = re.search(r"\b\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?\b", run(["--version"], 15))
        return {"ok": True, "version": version.group()} if version else {"ok": False, "error": "version unavailable"}
    if not isinstance(request, dict):
        return {"ok": False, "error": "unsupported operation"}
    op = request.get("op")
    if not ((op in ("receive", "check-contact") and set(request) == {"op", "peer"}) or
            (op == "send" and set(request) == {"op", "peer", "text"})):
        return {"ok": False, "error": "unsupported operation"}
    if op == "send" and (not isinstance(request["text"], str) or not request["text"].strip()
                         or len(request["text"].encode("utf-8")) > 8000):
        return {"ok": False, "error": "Message must contain 1–8000 UTF-8 bytes"}
    peer = request["peer"]
    if not isinstance(peer, str) or not re.fullmatch(r"\+[1-9][0-9]{6,14}", peer):
        return {"ok": False, "error": "Enter the peer's international number"}
    profile = STATE / "signal"
    if not profile.is_dir() or profile.is_symlink() or profile.stat().st_uid != os.getuid() or profile.stat().st_mode & 0o077:
        return {"ok": False, "error": "Private linked profile unavailable"}
    os.umask(0o077)
    if backend is None:
        backend = OneShot(profile)
    try:
        with backend.session() as cli:
            return _handle(cli, op, request, peer, account_context, expected_account)
    except Busy as ex:
        return {"ok": False, "error": str(ex) or "Another receive is in progress"}

def _handle(cli, op, request, peer, account_context, expected_account):
    accounts = cli.list_accounts()
    if not isinstance(accounts, list) or len(accounts) != 1:
        return {"ok": False, "error": "Expected exactly one linked account"}
    account = accounts[0].get("number") or accounts[0].get("aci")
    if not isinstance(account, str) or not account:
        return {"ok": False, "error": "Linked account identity unavailable"}
    identity = accounts[0].get("aci") or accounts[0].get("number")
    if not isinstance(identity,str) or not identity or len(identity)>128:
        return {"ok":False,"error":"Linked account identity unavailable"}
    if expected_account is not None and identity != expected_account:
        return {"ok":False,"error":"Linked account changed; reconnect before continuing"}
    def contextual(reply):
        return dict(reply,account=identity) if account_context and reply.get("ok") else reply
    if accounts[0].get("number") == peer:
        return {"ok": False, "error": "Enter the other person's number, not your own"}
    if op in ("send", "check-contact"):
        # Exactly one account was established above. Look the peer up,
        # then match the number exactly.
        try:
            contacts = cli.list_contacts(account, peer)
            checked = contact_check(contacts, peer)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return {"ok": False, "error": "Contact lookup failed; no message sent"}
        if op == "check-contact" or not checked["ok"]:
            return contextual(checked)
        # Text goes via a pipe, never argv. No trust overrides or automatic retry.
        try:
            result = cli.send(account, peer, request["text"])
            return contextual(send_result(result))
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return {"ok": False, "uncertain": True, "error": "Send not confirmed; check Signal before retrying"}
    messages, skipped = selected_items(cli.receive(account), peer)
    return contextual({"ok": True, "messages": messages, "skipped": skipped})

def main():
    while True:
        header = sys.stdin.buffer.read(4)
        if not header or len(header) != 4:
            return
        n = struct.unpack("=I", header)[0]
        if not 0 < n <= MAX:
            return
        try:
            reply = handle(json.loads(read_exact(n)))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, EOFError):
            reply = {"ok": False, "uncertain": True, "error": "Local operation failed; check Signal before retrying a send"}
        body = json.dumps(reply).encode()
        if len(body) > MAX_REPLY:
            body = b'{"ok":false,"error":"Response too large; queued events may have been consumed"}'
        sys.stdout.buffer.write(struct.pack("=I", len(body)) + body)
        sys.stdout.buffer.flush()

if __name__ == "__main__":
    main()
