#!/usr/bin/env python3
"""Helix CI GitHub side, shadow mode (increment 4): poll and download.

Both run in bounded units with network to GitHub only, and take their token
from the broker (helix-ci-broker.py); neither ever holds the App key, and in
shadow mode nothing is ever written to GitHub.

poll (helix-ci-poll, timer): for each enrolled repository, by numeric id,
  reads the repository, its open pull requests and its default branch head,
  with ETags. A head is queued only if every eligibility rule holds on this
  tick (review H8):
    - the repository is the enrolled id and private;
    - for a pull request: head.repo.id == base.repo.id == the enrolled id (no
      forks), the base is the default branch, and the author's numeric id is
      on the allowlist;
  and any change to visibility, id or name is logged as an alert. Queue
  entries are small JSON files the root shadow service validates again; a
  head already done (shadow/done/<recipe>-<sha>) is never re-queued.

download (helix-ci-github-fetch@<id>): fetches one commit by its id from
  the enrolled repository into a fresh bare repository (explicit refspec,
  hardened git, the token through a credential helper reading a pipe), then
  writes the same framed bundle helix-ci-pack.py makes locally. The existing
  no-network verifier (helix-ci-fetch@) then treats it as hostile, exactly
  like a submitted local input.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pack = _load("helix_ci_pack", "helix-ci-pack.py")
broker = _load("helix_ci_broker", "helix-ci-broker.py")

API = "https://api.github.com"
OID = re.compile(r"[0-9a-f]{40}")
FULL_NAME = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}")
MAX_QUEUE = 200
MAX_RESPONSE = 4 * 1024 * 1024


class Ineligible(Exception):
    pass


# ------------------------------------------------------------------ the API


class Api:
    """GET with ETags; a 304 returns the cached body. Bounded responses."""

    def __init__(self, token_source, etags=None, opener=None):
        self.token_source = token_source
        self.etags = etags if etags is not None else {}
        self.opener = opener or urllib.request.urlopen
        self.calls = self.not_modified = 0

    def get(self, path):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token_source()}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "helix-ci-poll",
        }
        cached = self.etags.get(path)
        if cached:
            headers["If-None-Match"] = cached["etag"]
        self.calls += 1
        try:
            with self.opener(urllib.request.Request(API + path, headers=headers), timeout=20) as response:
                body = json.loads(response.read(MAX_RESPONSE))
                etag = response.headers.get("ETag")
        except urllib.error.HTTPError as error:
            if error.code == 304 and cached:
                self.not_modified += 1
                return cached["body"]
            raise
        if etag:
            self.etags[path] = {"etag": etag, "body": body}
        return body


# --------------------------------------------------------------- eligibility


def check_repository(repo, enrolled_id, last=None):
    """Alerts (strings) for a changed repository; raises if it is ineligible."""
    alerts = []
    if last:
        for key in ("id", "full_name", "private", "default_branch"):
            if last.get(key) != repo.get(key):
                alerts.append(f"repository {enrolled_id}: {key} changed from {last.get(key)!r} to {repo.get(key)!r}")
    if repo.get("id") != enrolled_id:
        raise Ineligible(f"repository id is {repo.get('id')!r}, enrolled {enrolled_id}")
    if repo.get("private") is not True:
        raise Ineligible(f"repository {enrolled_id} is not private")
    if not (isinstance(repo.get("full_name"), str) and FULL_NAME.fullmatch(repo["full_name"])):
        raise Ineligible(f"repository {enrolled_id} has no well-formed name")
    if not isinstance(repo.get("default_branch"), str) or not repo["default_branch"]:
        raise Ineligible(f"repository {enrolled_id} has no default branch")
    return alerts


def eligible_pull(pull, enrolled_id, default_branch, authors):
    """The head SHA of an eligible pull request, or None."""
    try:
        head, base = pull["head"], pull["base"]
        same_repo = head["repo"] is not None and head["repo"]["id"] == base["repo"]["id"] == enrolled_id
        sha = head["sha"]
    except (KeyError, TypeError):
        return None
    if not same_repo or base.get("ref") != default_branch:
        return None
    if (pull.get("user") or {}).get("id") not in authors:
        return None
    if pull.get("state") != "open" or not (isinstance(sha, str) and OID.fullmatch(sha)):
        return None
    return sha


def poll(api, enrolment, authors, state, done_dir, queue_dir, log=print):
    """One tick. Returns the queue entries written."""
    written = []
    repos_state = state.setdefault("repositories", {})
    for item in enrolment:
        enrolled_id, recipe = item["repoId"], item["recipe"]
        try:
            repo = api.get(f"/repositories/{enrolled_id}")
            for alert in check_repository(repo, enrolled_id, repos_state.get(str(enrolled_id))):
                log(f"helix-ci-poll: ALERT {alert}")
            repos_state[str(enrolled_id)] = {k: repo.get(k) for k in ("id", "full_name", "private", "default_branch")}
            branch = repo["default_branch"]
            heads = []
            commit = api.get(f"/repositories/{enrolled_id}/commits/{urllib.request.quote(branch, safe='')}")
            if isinstance(commit.get("sha"), str) and OID.fullmatch(commit["sha"]):
                heads.append((commit["sha"], {"kind": "branch", "ref": branch}))
            pulls = api.get(f"/repositories/{enrolled_id}/pulls?state=open&per_page=100")
            for pull in pulls if isinstance(pulls, list) else []:
                sha = eligible_pull(pull, enrolled_id, branch, authors)
                if sha:
                    heads.append((sha, {"kind": "pull", "number": pull.get("number")}))
        except Ineligible as reason:
            log(f"helix-ci-poll: ALERT repository {enrolled_id} skipped: {reason}")
            continue
        except (OSError, ValueError, KeyError, urllib.error.URLError) as exc:
            log(f"helix-ci-poll: repository {enrolled_id}: {type(exc).__name__}: {exc}")
            continue
        for sha, source in heads:
            name = f"{recipe}-{sha}"
            if os.path.exists(os.path.join(done_dir, name)) or os.path.exists(os.path.join(queue_dir, name + ".json")):
                continue
            if len(os.listdir(queue_dir)) >= MAX_QUEUE:
                log("helix-ci-poll: the queue is full; not queuing more")
                return written
            entry = {"v": 1, "recipe": recipe, "repo_id": enrolled_id, "sha": sha, "source": source,
                     "queued": int(time.time())}  # fmt: skip
            temp = os.path.join(queue_dir, f".{name}.tmp")
            with open(temp, "x") as handle:
                json.dump(entry, handle)
            os.replace(temp, os.path.join(queue_dir, name + ".json"))
            written.append(entry)
    return written


# ------------------------------------------------------------------ download

CREDENTIAL_HELPER = (
    '!f() { test "$1" = get || exit 0; printf "username=x-access-token\\npassword=%s\\n" '
    '"$(head -c 4096 <&"$HELIX_CI_TOKEN_FD")"; }; f'
)


def download(full_name, sha, out_path, token, work, git_timeout=240, remote=None):
    """Fetch `sha` with its full history and write the framed bundle."""
    home = os.path.join(work, "home")
    os.mkdir(home)
    repo = os.path.join(work, "repo.git")
    pack.git(["init", "--quiet", "--bare", repo], work, home, capture=False)
    read_end, write_end = os.pipe()
    try:
        os.write(write_end, token.encode())
        os.close(write_end)
        write_end = None
        env = dict(pack.HARDENED_ENV, HOME=home, PATH=os.environ.get("PATH", "/usr/bin:/bin"),
                   HELIX_CI_TOKEN_FD=str(read_end), GIT_ASKPASS="/bin/false")  # fmt: skip
        argv = ["git", *pack.HARDENED, "-c", "protocol.https.allow=always", "-c", "credential.helper=",
                "-c", f"credential.helper={CREDENTIAL_HELPER}", "-c", "credential.useHttpPath=false",
                "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--",
                remote or f"https://github.com/{full_name}.git", f"+{sha}:refs/helix-ci/job"]  # fmt: skip
        proc = subprocess.run(argv, cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, timeout=git_timeout, pass_fds=(read_end,), check=False)  # fmt: skip
        if proc.returncode != 0:
            message = proc.stderr.decode("utf-8", "replace")[-500:].replace(token, "<token>")
            raise RuntimeError(f"git fetch failed: {message}")
    finally:
        os.close(read_end)
        if write_end is not None:
            os.close(write_end)
    if os.path.exists(os.path.join(repo, "shallow")):
        raise pack.Refused("the fetched repository is shallow")
    got = pack.git(["rev-parse", "--verify", "--end-of-options", "refs/helix-ci/job^{commit}"], repo, home).decode().strip()
    if got != sha:
        raise pack.Refused(f"the fetched ref is {got}, not {sha}")
    tree = pack.raw_tree(repo, sha, home)
    pack.precheck(repo, sha, home)
    bundle = os.path.join(work, "input.bundle")
    pack.git(["bundle", "create", "--quiet", bundle, "refs/helix-ci/job"], repo, home, capture=False, timeout=110)
    size = pack.frame(bundle, out_path, mode=0o640)
    return {"sha": sha, "tree": tree, "bytes": size}


# ---------------------------------------------------------------------- main


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("poll")
    d = sub.add_parser("download")
    d.add_argument("--spool", required=True)
    args = parser.parse_args(argv)
    with open(args.config) as handle:
        config = json.load(handle)
    tokens = {}

    def token():
        if "t" not in tokens:
            tokens["t"] = broker.request_token(config["brokerSocket"])
        return tokens["t"]

    if args.mode == "poll":
        state_path = os.path.join(config["pollState"], "state.json")
        try:
            with open(state_path) as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            state = {}
        api = Api(token, state.setdefault("etags", {}))
        written = poll(api, config["enrolment"], set(config["authors"]), state, config["doneDir"], config["queueDir"])
        temp = state_path + ".tmp"
        with open(temp, "w") as handle:
            json.dump(state, handle)
        os.replace(temp, state_path)
        print(f"helix-ci-poll: {api.calls} API calls ({api.not_modified} not modified); queued {len(written)}", flush=True)
        return 0

    # download: the request was written by root (helix-ci-submit --github).
    with open(os.path.join(args.spool, "request.json")) as handle:
        request = json.load(handle)
    sha, repo_id = request.get("sha"), request.get("repo_id")
    enrolled = {item["repoId"]: item["recipe"] for item in config["enrolment"]}
    if not (isinstance(sha, str) and OID.fullmatch(sha)) or enrolled.get(repo_id) != request.get("recipe"):
        raise SystemExit("helix-ci-github-fetch: the request is not an enrolled repository and commit")
    # Every file written is bounded by the unit (LimitFSIZE=1G).
    api = Api(token)
    repo = api.get(f"/repositories/{repo_id}")
    check_repository(repo, repo_id)
    with tempfile.TemporaryDirectory(prefix="helix-ci-github-") as work:
        facts = download(repo["full_name"], sha, os.path.join(args.spool, "download", "submitted.raw"), token(), work)
    print(f"helix-ci-github-fetch: {sha} from repository {repo_id}: {facts['bytes']} bytes", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
