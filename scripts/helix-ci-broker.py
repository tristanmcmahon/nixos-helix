#!/usr/bin/env python3
"""Helix CI token broker (increment 4, shadow mode).

The only Helix CI unit that holds the GitHub App's private key (systemd
LoadCredential=; review H5). It listens on a socket-activated Unix socket
whose group is the broker's peers. Each connection is identified by its
SO_PEERCRED uid alone: the request carries no permission or repository
fields, so a peer gets exactly what the static peer map gives its user and
nothing it asks for. Tokens are installation tokens restricted to the
enrolled repository ids and to that peer's read-only permissions; they live
an hour at most and are cached per peer until five minutes before expiry.

Request: one line, "token". Reply: one JSON line, {"token", "expires_at"} or
{"error"}. A token never reaches argv, the environment or the journal.

The JWT (RS256) is signed by `openssl dgst -sha256 -sign`, which reads the
key from the credential file itself; the signing input goes on its stdin.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import pwd
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
MAX_REQUEST = 64
PERMISSION_NAMES = {"contents", "metadata", "pull_requests"}
EARLY_RENEW = 300


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def jwt(app_id: int, key_path: str, now: float, openssl: str = "openssl") -> str:
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = {"iat": int(now) - 60, "exp": int(now) + 540, "iss": str(app_id)}
    body = b64url(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{body}".encode("ascii")
    proc = subprocess.run(
        [openssl, "dgst", "-sha256", "-sign", key_path],
        input=signing_input,
        capture_output=True,
        timeout=10,
        check=False,
        env={"PATH": "/nonexistent"},
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("signing the App JWT failed")
    return f"{header}.{body}.{b64url(proc.stdout)}"


def validate_config(config: dict) -> dict:
    """The peer map and enrolment, checked before the socket is served."""
    if type(config.get("app_id")) is not int or type(config.get("installation_id")) is not int:
        raise ValueError("app_id and installation_id must be integers")
    ids = config.get("repository_ids")
    if not (isinstance(ids, list) and ids and all(type(i) is int and i > 0 for i in ids)):
        raise ValueError("repository_ids must be a non-empty list of positive integers")
    peers = config.get("peers")
    if not (isinstance(peers, dict) and peers):
        raise ValueError("peers must be a non-empty map")
    for user, permissions in peers.items():
        if not (isinstance(permissions, dict) and permissions):
            raise ValueError(f"peer {user}: no permissions")
        for name, level in permissions.items():
            # Shadow mode: read only, and only these three permissions.
            if name not in PERMISSION_NAMES or level != "read":
                raise ValueError(f"peer {user}: {name}={level} is not allowed")
    return config


def peer_uid(connection: socket.socket) -> int:
    creds = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", creds)
    return uid


def parse_expiry(text: str) -> float:
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()


class Broker:
    def __init__(self, config, key_path, opener=None, clock=time.time, openssl="openssl", users=None):
        self.config = validate_config(config)
        self.key_path = key_path
        self.opener = opener or urllib.request.urlopen
        self.clock = clock
        self.openssl = openssl
        self.users = users or (lambda uid: pwd.getpwuid(uid).pw_name)
        self.cache: dict[str, tuple[str, str, float]] = {}

    def mint(self, permissions: dict) -> tuple[str, str]:
        now = self.clock()
        token = jwt(self.config["app_id"], self.key_path, now, self.openssl)
        body = json.dumps({"repository_ids": self.config["repository_ids"], "permissions": permissions}).encode()
        request = urllib.request.Request(
            f"{API}/app/installations/{self.config['installation_id']}/access_tokens",
            data=body,
            method="POST",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "helix-ci-broker",
                "Content-Type": "application/json",
            },
        )
        with self.opener(request, timeout=20) as response:
            reply = json.loads(response.read(64 * 1024))
        if not isinstance(reply, dict) or not isinstance(reply.get("permissions", {}), dict):
            raise RuntimeError("GitHub's reply is not the expected object")
        repos = reply.get("repositories")
        if repos is not None and not (isinstance(repos, list) and all(isinstance(r, dict) for r in repos)):
            raise RuntimeError("GitHub's repository list is malformed")
        granted = reply.get("permissions") or {}
        # GitHub may grant less than asked (an installation without a
        # permission), never more; anything beyond the request is refused.
        if any(granted.get(name) not in (None, level) for name, level in permissions.items()) or set(granted) - set(permissions):
            raise RuntimeError("GitHub granted permissions other than the ones requested")
        repos = reply.get("repositories")
        if repos is not None and {r.get("id") for r in repos} - set(self.config["repository_ids"]):
            raise RuntimeError("GitHub granted repositories outside the enrolment")
        if not isinstance(reply.get("token"), str) or not isinstance(reply.get("expires_at"), str):
            raise RuntimeError("GitHub returned no token")
        return reply["token"], reply["expires_at"]

    def answer(self, uid: int, request: bytes) -> dict:
        if request.strip() != b"token":
            return {"error": "the only request is 'token'"}
        try:
            user = self.users(uid)
        except KeyError:
            return {"error": "unknown peer"}
        permissions = self.config["peers"].get(user)
        if permissions is None:
            return {"error": "this peer is not in the broker's map"}
        cached = self.cache.get(user)
        if cached and cached[2] - EARLY_RENEW > self.clock():
            return {"token": cached[0], "expires_at": cached[1]}
        try:
            token, expires = self.mint(permissions)
            expiry = parse_expiry(expires)
        except (OSError, ValueError, RuntimeError, urllib.error.URLError, subprocess.SubprocessError) as exc:
            print(f"helix-ci-broker: minting for {user} failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return {"error": "minting failed (see the broker's journal)"}
        self.cache[user] = (token, expires, expiry)
        print(f"helix-ci-broker: minted a token for {user}, expires {expires}", file=sys.stderr, flush=True)
        return {"token": token, "expires_at": expires}

    def serve_one(self, connection: socket.socket) -> None:
        connection.settimeout(5)
        try:
            uid = peer_uid(connection)
            request = connection.recv(MAX_REQUEST)
            reply = self.answer(uid, request)
            connection.sendall((json.dumps(reply) + "\n").encode())
        except OSError:
            pass
        finally:
            connection.close()


def request_token(path: str, timeout: float = 30) -> str:
    """Client side, for the poller and the downloader."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(path)
        client.sendall(b"token\n")
        data = b""
        while not data.endswith(b"\n") and len(data) < 16 * 1024:
            chunk = client.recv(4096)
            if not chunk:
                break
            data += chunk
    reply = json.loads(data or b"{}")
    if "token" not in reply:
        raise RuntimeError(f"the broker refused: {reply.get('error', 'no reply')}")
    return reply["token"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--openssl", default="openssl")
    args = parser.parse_args(argv)
    with open(args.config) as handle:
        config = json.load(handle)
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    if not credentials:
        raise SystemExit("helix-ci-broker: no credentials directory (LoadCredential=app-key)")
    broker = Broker(config, os.path.join(credentials, "app-key"), openssl=args.openssl)
    if os.environ.get("LISTEN_FDS") != "1" or os.environ.get("LISTEN_PID") != str(os.getpid()):
        raise SystemExit("helix-ci-broker: expects exactly one socket from systemd")
    listener = socket.socket(fileno=3)
    while True:
        connection, _ = listener.accept()
        broker.serve_one(connection)


if __name__ == "__main__":
    main()
