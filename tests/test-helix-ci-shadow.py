#!/usr/bin/env python3
"""Helix CI shadow mode (increment 4): broker, poller, download and queue.

Offline: GitHub is a fake opener, the remote is a local repository, and
nothing here mints a real token or touches the network.
"""

from __future__ import annotations

import base64
import glob
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


broker = load("helix_ci_broker", "scripts/helix-ci-broker.py")
github = load("helix_ci_github", "scripts/helix-ci-github.py")
shadow = load("helix_ci_shadow", "scripts/helix-ci-shadow.py")

REPO, OTHER, AUTHOR = 1495388375, 1495421279, 868634
SHA = "a" * 40
CONFIG = {
    "app_id": 6354178,
    "installation_id": 196324673,
    "repository_ids": [REPO, OTHER],
    "peers": {
        "helix-ci-poll": {"metadata": "read", "pull_requests": "read"},
        "helix-ci-github": {"contents": "read", "metadata": "read"},
    },
}
OPENSSL = sorted(glob.glob("/nix/store/*-openssl-*-bin/bin/openssl"))


class Response(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(json.dumps(body).encode())
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ------------------------------------------------------------------ broker


class BrokerConfigTest(unittest.TestCase):
    def test_the_production_map_is_valid(self):
        broker.validate_config(json.loads(json.dumps(CONFIG)))

    def test_anything_but_read_is_refused(self):
        for permissions in ({"contents": "write"}, {"checks": "read"}, {"checks": "write"}, {"administration": "read"}, {}):
            bad = json.loads(json.dumps(CONFIG))
            bad["peers"]["helix-ci-poll"] = permissions
            with self.subTest(permissions=permissions), self.assertRaises(ValueError):
                broker.validate_config(bad)

    def test_enrolment_must_be_explicit_ids(self):
        for ids in ([], ["1"], [0], None, [True]):
            bad = dict(CONFIG, repository_ids=ids)
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                broker.validate_config(bad)


class BrokerTest(unittest.TestCase):
    def setUp(self):
        self.now = [1_800_000_000.0]
        self.requests = []
        self.granted = None
        self.repos = None

        def opener(request, timeout):
            body = json.loads(request.data)
            self.requests.append((request.full_url, body, dict(request.headers)))
            reply = {"token": f"ghs_{len(self.requests)}", "expires_at": "2027-01-15T09:20:00Z",
                     "permissions": self.granted if self.granted is not None else body["permissions"]}  # fmt: skip
            if self.repos is not None:
                reply["repositories"] = [{"id": i} for i in self.repos]
            return Response(reply)

        self.users = {1001: "helix-ci-poll", 1002: "helix-ci-github", 1003: "helix-ci"}
        self.broker = broker.Broker(json.loads(json.dumps(CONFIG)), "/nonexistent", opener=opener,
                                    clock=lambda: self.now[0], users=lambda uid: self.users[uid])  # fmt: skip
        patcher = mock.patch.object(broker, "jwt", lambda app_id, key, now, openssl: "jwt")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_peer_gets_exactly_its_own_permissions_for_the_enrolled_ids(self):
        reply = self.broker.answer(1002, b"token\n")
        self.assertEqual(reply["token"], "ghs_1")
        url, body, headers = self.requests[0]
        self.assertTrue(url.endswith("/app/installations/196324673/access_tokens"))
        self.assertEqual(body, {"repository_ids": [REPO, OTHER], "permissions": {"contents": "read", "metadata": "read"}})
        self.assertEqual(headers["Authorization"], "Bearer jwt")

    def test_requests_carry_nothing_a_peer_can_choose(self):
        for request in (b'{"permissions": {"contents": "write"}}', b"token contents:write", b"", b"TOKEN"):
            with self.subTest(request=request):
                self.assertIn("error", self.broker.answer(1001, request))
        self.assertEqual(self.requests, [])

    def test_a_user_outside_the_map_gets_nothing(self):
        self.assertIn("error", self.broker.answer(1003, b"token"))
        self.assertIn("error", self.broker.answer(4242, b"token"))
        self.assertEqual(self.requests, [])

    def test_tokens_are_cached_per_peer_until_near_expiry(self):
        self.now[0] = broker.parse_expiry("2027-01-15T09:20:00Z") - 3600
        first = self.broker.answer(1001, b"token")
        self.assertEqual(self.broker.answer(1001, b"token"), first)
        self.assertEqual(len(self.requests), 1)
        self.assertNotEqual(self.broker.answer(1002, b"token")["token"], first["token"])  # never shared across peers
        self.now[0] = broker.parse_expiry("2027-01-15T09:20:00Z") - broker.EARLY_RENEW + 1
        self.broker.answer(1001, b"token")
        self.assertEqual(len(self.requests), 3)

    def test_a_wider_grant_than_asked_is_refused(self):
        self.granted = {"contents": "write", "metadata": "read"}
        self.assertIn("error", self.broker.answer(1002, b"token"))
        self.granted = {"contents": "read", "metadata": "read", "checks": "write"}
        self.assertIn("error", self.broker.answer(1002, b"token"))

    def test_repositories_outside_the_enrolment_are_refused(self):
        self.repos = [REPO, 999]
        self.assertIn("error", self.broker.answer(1002, b"token"))

    def test_the_socket_round_trip_names_the_peer_by_uid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broker.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(path)
            server.listen(1)
            self.users[os.getuid()] = "helix-ci-poll"
            import threading

            thread = threading.Thread(target=lambda: self.broker.serve_one(server.accept()[0]))
            thread.start()
            try:
                self.assertEqual(broker.request_token(path, timeout=5), "ghs_1")
            finally:
                thread.join(5)
                server.close()


@unittest.skipUnless(OPENSSL, "no openssl in /nix/store here")
class JwtTest(unittest.TestCase):
    def test_rs256_signature_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            key, pub = os.path.join(tmp, "k.pem"), os.path.join(tmp, "k.pub")
            subprocess.run([OPENSSL[-1], "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", key],
                           check=True, capture_output=True)  # fmt: skip
            subprocess.run([OPENSSL[-1], "pkey", "-in", key, "-pubout", "-out", pub], check=True, capture_output=True)
            token = broker.jwt(6354178, key, 1_800_000_000, OPENSSL[-1])
            header, body, signature = token.split(".")
            claims = json.loads(base64.urlsafe_b64decode(body + "=="))
            self.assertEqual(claims, {"iat": 1_799_999_940, "exp": 1_800_000_540, "iss": "6354178"})
            sig = os.path.join(tmp, "sig")
            Path(sig).write_bytes(base64.urlsafe_b64decode(signature + "=="))
            check = subprocess.run([OPENSSL[-1], "dgst", "-sha256", "-verify", pub, "-signature", sig],
                                   input=f"{header}.{body}".encode(), capture_output=True)  # fmt: skip
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertNotIn(key, token)


# ------------------------------------------------------------------- poller


def repository(**overrides):
    repo = {"id": REPO, "full_name": "owner/repo", "private": True, "default_branch": "main"}
    repo.update(overrides)
    return repo


def pull(number=1, sha=SHA, author=AUTHOR, head_repo=REPO, base_repo=REPO, base_ref="main", state="open"):
    return {"number": number, "state": state, "user": {"id": author},
            "head": {"sha": sha, "repo": {"id": head_repo} if head_repo else None},
            "base": {"ref": base_ref, "repo": {"id": base_repo}}}  # fmt: skip


class FakeApi:
    def __init__(self, responses):
        self.responses = responses
        self.calls = self.not_modified = 0

    def get(self, path):
        self.calls += 1
        value = self.responses[path]
        if isinstance(value, Exception):
            raise value
        return value


class PollTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = Path(tmp.name) / "queue"
        self.done = Path(tmp.name) / "done"
        self.queue.mkdir()
        self.done.mkdir()
        self.log = []
        self.main = "b" * 40

    def run_poll(self, pulls, repo=None, state=None):
        api = FakeApi({
            f"/repositories/{REPO}": repo or repository(),
            f"/repositories/{REPO}/commits/main": {"sha": self.main},
            f"/repositories/{REPO}/pulls?state=open&per_page=100&page=1": pulls,
        })  # fmt: skip
        state = state if state is not None else {}
        written = github.poll(api, [{"repoId": REPO, "recipe": "suite-a"}], {AUTHOR}, state, str(self.done),
                              str(self.queue), log=self.log.append)  # fmt: skip
        return written, state

    def test_eligible_heads_are_queued_with_their_source(self):
        written, _ = self.run_poll([pull(7)])
        self.assertEqual({(e["sha"], e["source"]["kind"]) for e in written}, {(self.main, "branch"), (SHA, "pull")})
        self.assertTrue((self.queue / f"suite-a-{SHA}.json").exists())
        entry = json.loads((self.queue / f"suite-a-{SHA}.json").read_text())
        self.assertEqual((entry["repo_id"], entry["recipe"], entry["source"]["number"]), (REPO, "suite-a", 7))

    def test_forks_foreign_authors_other_bases_and_closed_are_never_queued(self):
        for bad in (pull(head_repo=999), pull(head_repo=None), pull(base_repo=999), pull(author=1),
                    pull(base_ref="develop"), pull(state="closed"), pull(sha="z" * 40), {"number": 3}):  # fmt: skip
            with self.subTest(bad=bad):
                self.assertIsNone(github.eligible_pull(bad, REPO, "main", {AUTHOR}))

    def test_a_public_or_renumbered_repository_is_skipped_with_an_alert(self):
        for repo in (repository(private=False), repository(id=999), repository(full_name="../x")):
            with self.subTest(repo=repo):
                written, _ = self.run_poll([pull()], repo=repo)
                self.assertEqual(written, [])
                self.assertTrue(any("ALERT" in line for line in self.log))

    def test_a_change_of_name_or_visibility_is_an_alert(self):
        _, state = self.run_poll([])
        self.log.clear()
        self.run_poll([], repo=repository(full_name="owner/renamed"), state=state)
        self.assertTrue(any("full_name changed" in line for line in self.log), self.log)

    def test_done_and_already_queued_heads_are_not_queued_again(self):
        (self.done / f"suite-a-{SHA}").touch()
        written, _ = self.run_poll([pull()])
        self.assertEqual([e["sha"] for e in written], [self.main])
        written, _ = self.run_poll([pull()])
        self.assertEqual(written, [])

    def test_the_queue_is_bounded(self):
        for i in range(github.MAX_QUEUE):
            (self.queue / f"x-{i}.json").touch()
        written, _ = self.run_poll([pull()])
        self.assertEqual(written, [])
        self.assertTrue(any("queue is full" in line for line in self.log))

    def test_an_api_failure_queues_nothing_for_that_repository(self):
        api = FakeApi({f"/repositories/{REPO}": urllib.error.URLError("down")})
        self.assertEqual(github.poll(api, [{"repoId": REPO, "recipe": "suite-a"}], {AUTHOR}, {}, str(self.done),
                                     str(self.queue), log=self.log.append), [])  # fmt: skip

    def test_etags_return_the_cached_body_on_304(self):
        calls = []

        def opener(request, timeout):
            calls.append(request.headers.get("If-none-match"))
            if len(calls) == 2:
                raise urllib.error.HTTPError(request.full_url, 304, "Not Modified", {}, None)
            return Response({"id": REPO}, {"ETag": 'W/"1"'})

        api = github.Api(lambda: "t", opener=opener)
        self.assertEqual(api.get("/x"), {"id": REPO})
        self.assertEqual(api.get("/x"), {"id": REPO})
        self.assertEqual(calls, [None, 'W/"1"'])
        self.assertEqual((api.calls, api.not_modified), (2, 1))


    def test_cached_bodies_keep_only_what_eligibility_reads_and_stay_small(self):
        # review of #265: state.json cached whole PR objects (10-25 KB each) and would exceed LimitFSIZE=1M at 40-100 open PRs
        def fat(n):
            p = pull(n, sha="%040x" % n)
            p.update(body="x" * 20000, title="t" * 300, labels=[{"name": "l"}] * 20, _links={"self": {"href": "h" * 200}})
            p["head"]["repo"].update(description="d" * 2000, owner={"login": "o", "id": AUTHOR, "avatar_url": "a" * 200})
            return p
        pulls = [fat(n) for n in range(1, 101)]
        replies = iter([pulls, None])

        def opener(request, timeout):
            body = next(replies)
            if body is None:
                raise urllib.error.HTTPError(request.full_url, 304, "Not Modified", {}, None)
            return Response(body, {"ETag": 'W/"p"'})
        api = github.Api(lambda: "t", opener=opener)
        fresh = api.get("/pulls")
        cached = api.get("/pulls")
        self.assertEqual(fresh, cached)                                    # fresh and cached replies are the same reduced objects
        size = len(json.dumps({"etags": api.etags}))
        self.assertLess(size, 100 * 1024, size)                            # 100 PRs: well under the poller's 1 MiB file limit
        want = {github.eligible_pull(p, REPO, "main", {AUTHOR}) for p in pulls}
        self.assertEqual({github.eligible_pull(p, REPO, "main", {AUTHOR}) for p in cached}, want)   # eligibility unchanged
        self.assertNotIn("body", cached[0])


# ----------------------------------------------------------------- download


class DownloadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        src = self.tmp / "src"
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", HOME=str(self.tmp))
        run = lambda *a: subprocess.run(["git", *a], cwd=src, env=env, check=True, capture_output=True, text=True).stdout
        src.mkdir()
        run("init", "-q", "-b", "main")
        (src / "a.txt").write_text("one\n")
        run("add", "a.txt")
        run("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "one")
        (src / "a.txt").write_text("two\n")
        run("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-am", "two")
        self.sha = run("rev-parse", "HEAD").strip()
        self.remote = str(src)

    def test_a_commit_off_the_default_branch_and_not_a_pull_head_is_refused(self):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", HOME=str(self.tmp))
        git = lambda *a: subprocess.run(["git", *a], cwd=self.remote, env=env, check=True, capture_output=True, text=True).stdout
        git("switch", "-q", "-c", "side")
        (Path(self.remote) / "b.txt").write_text("side\n")
        git("add", "b.txt")
        git("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "side")
        side = git("rev-parse", "HEAD").strip()
        git("switch", "-q", "main")
        for n, heads in enumerate(((), {"f" * 40})):
            work = self.tmp / f"w{n}"
            work.mkdir()
            with self.assertRaises(github.pack.Refused):
                github.download("owner/repo", side, str(self.tmp / f"o{n}.raw"), "t", str(work), remote=self.remote, pull_heads=heads)
        work = self.tmp / "w-ok"
        work.mkdir()
        facts = github.download("owner/repo", side, str(self.tmp / "ok.raw"), "t", str(work), remote=self.remote, pull_heads={side})
        self.assertEqual(facts["sha"], side)
        work = self.tmp / "w-old"
        work.mkdir()
        old = git("rev-parse", "main~1").strip()  # an older default-branch commit is reachable: eligible
        self.assertEqual(github.download("owner/repo", old, str(self.tmp / "old.raw"), "t", str(work), remote=self.remote)["sha"], old)

    def test_a_commit_becomes_the_same_framed_bundle_as_a_local_pack(self):
        work = self.tmp / "work"
        work.mkdir()
        out = self.tmp / "submitted.raw"
        facts = github.download("owner/repo", self.sha, str(out), "ghs_secret", str(work), remote=self.remote)
        self.assertEqual(facts["sha"], self.sha)
        data = out.read_bytes()
        self.assertEqual(data[:8], b"HXCIBNDL")
        self.assertEqual(len(data) % 4096, 0)
        self.assertEqual(oct(out.stat().st_mode & 0o777), "0o640")

    def test_an_unknown_commit_is_refused_and_the_token_never_leaks(self):
        work = self.tmp / "work"
        work.mkdir()
        with self.assertRaises(RuntimeError) as caught:
            github.download("owner/repo", "c" * 40, str(self.tmp / "o.raw"), "ghs_secret", str(work), remote=self.remote)
        self.assertNotIn("ghs_secret", str(caught.exception))
        self.assertFalse((self.tmp / "o.raw").exists())

    def test_the_credential_helper_reads_the_pipe_never_argv(self):
        self.assertIn("HELIX_CI_TOKEN_FD", github.CREDENTIAL_HELPER)
        helper = github.CREDENTIAL_HELPER[1:]
        read_end, write_end = os.pipe()
        os.write(write_end, b"ghs_pipe")
        os.close(write_end)
        try:
            # git runs a "!" helper as `sh -c '<helper> get'`, the request on stdin.
            run = lambda request: subprocess.run(["sh", "-c", helper + " get"], env={"PATH": os.environ["PATH"],
                                                 "HELIX_CI_TOKEN_FD": str(read_end)}, pass_fds=(read_end,),
                                                 input=request, capture_output=True, text=True)  # fmt: skip
            for other in ("protocol=https\nhost=evil.example\n\n", "protocol=http\nhost=github.com\n\n",
                          "protocol=https\nhost=github.com.evil.example\n\n", ""):  # fmt: skip
                self.assertEqual(run(other).stdout, "", other)  # nothing for any other host
            out = run("protocol=https\nhost=github.com\npath=owner/repo.git\n\n")
        finally:
            os.close(read_end)
        self.assertEqual(out.stdout, "username=x-access-token\npassword=ghs_pipe\n")
        quiet = subprocess.run(["sh", "-c", helper + " store"], env={"PATH": os.environ["PATH"]}, capture_output=True, text=True)
        self.assertEqual((quiet.returncode, quiet.stdout), (0, ""))


# -------------------------------------------------------------------- queue


class ShadowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.queue = self.tmp / "queue"
        self.queue.mkdir()
        self.config = {"queueDir": str(self.queue), "shadowDir": str(self.tmp / "shadow"), "submit": "/bin/submit",
                       "submitTimeoutSec": 60}  # fmt: skip
        self.recipes = {"suite-a": {"repoId": REPO}, "unit-b": {"repoId": OTHER}}
        self.runs = []
        self.reply = {"id": "f" * 32, "conclusion": "success"}
        self.now = 1000

    def queue_entry(self, recipe="suite-a", sha=SHA, queued=10, **overrides):
        entry = {"v": 1, "recipe": recipe, "repo_id": self.recipes[recipe]["repoId"], "sha": sha, "queued": queued,
                 "source": {"kind": "pull", "number": 1}}  # fmt: skip
        entry.update(overrides)
        (self.queue / f"{recipe}-{sha}.json").write_text(json.dumps(entry))

    def tick(self):
        def run(argv, **kwargs):
            self.runs.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.reply), "")

        return shadow.tick(self.config, self.recipes, run=run, clock=lambda: self.now)

    def test_the_oldest_valid_entry_runs_through_submit_github(self):
        self.queue_entry(sha="b" * 40, queued=20)
        self.queue_entry(sha=SHA, queued=10)
        line = self.tick()
        self.assertEqual(self.runs, [["/bin/submit", "job", "--recipe", "suite-a", "--sha", SHA, "--github", "--repo-id", str(REPO)]])
        self.assertEqual((line["sha"], line["conclusion"], line["final"]), (SHA, "success", True))
        self.assertTrue((self.tmp / "shadow" / "done" / f"suite-a-{SHA}").exists())
        self.assertFalse((self.queue / f"suite-a-{SHA}.json").exists())
        self.assertEqual(len((self.tmp / "shadow" / "index.jsonl").read_text().splitlines()), 1)

    def test_entries_that_disagree_with_their_name_or_enrolment_are_removed_unrun(self):
        self.queue_entry(sha=SHA, repo_id=OTHER)  # suite-a is not enrolled for OTHER
        (self.queue / f"unit-b-{'c' * 40}.json").write_text(json.dumps({"recipe": "unit-b", "sha": "d" * 40, "repo_id": OTHER, "queued": 1}))
        (self.queue / "garbage.json").write_text("{")
        (self.queue / f"nope-{SHA}.json").write_text(json.dumps({"recipe": "nope", "sha": SHA, "repo_id": REPO, "queued": 1}))
        os.symlink("/etc/passwd", self.queue / f"unit-b-{'e' * 40}.json")
        self.assertIsNone(self.tick())
        self.assertEqual(self.runs, [])
        self.assertEqual(os.listdir(self.queue), [])

    def test_a_linked_queue_directory_is_never_followed(self):
        # Review of #265, B1: a queue replaced by a link to another directory
        # must not be listed or have anything unlinked through it.
        victim = self.tmp / "victim"
        victim.mkdir()
        (victim / "precious").write_text("x")
        shutil.rmtree(self.queue)
        os.symlink(victim, self.queue)
        self.assertIsNone(self.tick())
        self.assertEqual(os.listdir(victim), ["precious"])

    def test_a_hardlinked_entry_is_refused(self):
        self.queue_entry()
        os.link(self.queue / f"suite-a-{SHA}.json", self.tmp / "other-link")
        self.assertIsNone(self.tick())
        self.assertEqual(self.runs, [])

    def test_make_dirs_never_follows_a_link(self):
        config = {"githubState": str(self.tmp / "github"), "queueDir": str(self.tmp / "github" / "queue"),
                  "pollStateDir": str(self.tmp / "github" / "state"), "pollUser": "root"}  # fmt: skip
        target = self.tmp / "etc"
        target.mkdir()
        os.symlink(target, self.tmp / "github")
        with mock.patch.object(shadow.os, "fchown"), self.assertRaises((SystemExit, OSError)):
            shadow.make_dirs(config)
        os.unlink(self.tmp / "github")
        (self.tmp / "github").mkdir()
        os.symlink(target, self.tmp / "github" / "queue")
        with mock.patch.object(shadow.os, "fchown"), mock.patch.object(shadow.os, "fchmod") as fchmod:
            with self.assertRaises(OSError):
                shadow.make_dirs(config)
        self.assertEqual(len([c for c in fchmod.call_args_list]), 1)  # github/ only, never the link's target

    def test_an_oversized_entry_is_refused(self):
        self.queue_entry(source={"pad": "x" * shadow.MAX_ENTRY})
        self.assertIsNone(self.tick())
        self.assertEqual(self.runs, [])

    def test_a_neutral_result_is_retried_with_spacing_then_given_up(self):
        self.reply = {"id": "f" * 32, "conclusion": "neutral", "reason": "admission refused"}
        self.queue_entry()
        lines = []
        for _ in range(shadow.ATTEMPTS):
            lines.append(self.tick())
            self.assertIsNone(self.tick(), "a retry waits out its spacing")
            self.now += shadow.BACKOFF_SEC * shadow.ATTEMPTS
        self.assertEqual([line["final"] for line in lines], [False] * (shadow.ATTEMPTS - 1) + [True])
        self.assertIsNone(self.tick())
        self.assertEqual(len(self.runs), shadow.ATTEMPTS)

    def test_a_done_head_is_dropped_from_the_queue(self):
        (self.tmp / "shadow" / "done").mkdir(parents=True)
        (self.tmp / "shadow" / "done" / f"suite-a-{SHA}").touch()
        self.queue_entry()
        self.assertIsNone(self.tick())
        self.assertEqual(self.runs, [])

    def test_unparsable_submit_output_is_neutral_not_a_verdict(self):
        self.queue_entry()

        def run(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "garbage", "")

        line = shadow.tick(self.config, self.recipes, run=run, clock=lambda: 1)
        self.assertEqual((line["conclusion"], line["final"]), ("neutral", False))


# ------------------------------------------------------------------- submit


class SubmitArgumentsTest(unittest.TestCase):
    def test_github_mode_needs_an_enrolled_repository(self):
        source = (ROOT / "scripts" / "helix-ci-submit.py").read_text()
        self.assertIn('recipes[args.recipe].get("repoId") != args.repo_id', source)
        self.assertIn("O_NOFOLLOW", source)
        self.assertIn('f"helix-ci-github-fetch@{job_id}.service"', source)


if __name__ == "__main__":
    unittest.main()
