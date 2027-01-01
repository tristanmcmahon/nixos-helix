"""Offline tests for the long-lived Signal backend (hamLife#16).

No real Signal account, profile or network. The process is a bounded fake
injected through `popen=`; subprocess.Popen itself is never patched. An
optional test runs the qualified signal-cli against an empty throwaway data
directory when HAMYAK_TEST_SIGNAL_CLI names the binary.
"""
import base64
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
import signal_daemon
from signal_daemon import BackendError, SignalDaemon
from signal_avatar import fetch_avatar

PEER = "+15550000001"
OTHER = "+15550000002"
ACCOUNT = "+15550000009"
ACI = "00000000-0000-4000-8000-000000000009"
TEXT = "fixture message text"
CONTACT = {"number": PEER, "messageExpirationTime": 0, "isBlocked": False, "unregistered": False}

def load_engine(state):
    spec = importlib.util.spec_from_file_location("hamyak_engine_" + str(id(state)), ROOT / "scripts/native-host.py")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    engine.STATE = state
    engine.binary = lambda: "/nonexistent/signal-cli"
    return engine

def envelope(number, text, timestamp):
    return {"envelope": {"sourceNumber": number, "dataMessage": {
        "message": text, "timestamp": timestamp, "expiresInSeconds": 0}}, "account": ACCOUNT}

RESULTS = {
    "listAccounts": [{"number": ACCOUNT, "aci": ACI}],
    "listContacts": [CONTACT],
    "send": {"timestamp": 1234, "results": [{"type": "SUCCESS"}]},
    "receive": [envelope(PEER, "fixture in", 1000), envelope(OTHER, "not shown", 1001)],
    "getAvatar": {"data": base64.b64encode(b"fixture-avatar").decode()},
}

def healthy(proc, request):
    proc.reply({"jsonrpc": "2.0", "id": request["id"], "result": RESULTS[request["method"]]})

class FakeStdin:
    def __init__(self, proc):
        self.proc = proc
        self.buffer = b""
        self.closed = False

    def write(self, data):
        if self.closed or self.proc.returncode is not None:
            raise BrokenPipeError()
        self.proc.stdin_bytes += data
        self.buffer += data
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            request = json.loads(line)
            self.proc.requests.append(request)
            self.proc.script(self.proc, request)

    def flush(self):
        pass

    def close(self):
        self.closed = True
        if not self.proc.hang_on_eof:
            self.proc.exit(0)

class FakeProc:
    """A signal-cli stand-in: a real pipe for stdout, a scripted stdin."""
    def __init__(self, script, args, kwargs):
        self.args, self.kwargs, self.script = args, kwargs, script
        read, write = os.pipe()
        self.stdout = os.fdopen(read, "rb")
        self._out = os.fdopen(write, "wb")
        self.stdin = FakeStdin(self)
        self.stdin_bytes = b""
        self.requests = []
        self.returncode = None
        self.hang_on_eof = False
        self.ignore_terminate = False
        self.terminated = self.killed = False
        self._write_lock = threading.Lock()

    def reply(self, message):
        self.raw(json.dumps(message).encode() + b"\n")

    def raw(self, data):
        with self._write_lock:
            if not self._out.closed:
                self._out.write(data)
                self._out.flush()

    def exit(self, code):
        if self.returncode is None:
            self.returncode = code
            with self._write_lock:
                self._out.close()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("signal-cli", timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        if not self.ignore_terminate:
            self.exit(-15)

    def kill(self):
        self.killed = True
        self.exit(-9)

class FakePopen:
    """Bounded: refuses to create more than `limit` processes."""
    def __init__(self, script=healthy, limit=40, setup=None):
        self.script, self.limit, self.setup = script, limit, setup
        self.procs = []

    def __call__(self, args, **kwargs):
        if len(self.procs) >= self.limit:
            raise AssertionError("fake spawn limit exceeded")
        proc = FakeProc(self.script, args, kwargs)
        if self.setup:
            self.setup(proc)
        self.procs.append(proc)
        return proc

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        (self.state / "signal").mkdir(mode=0o700)
        self.engine = load_engine(self.state)
        self.daemons = []
        self.homes_before = set(Path(tempfile.gettempdir()).glob("hamyak-cli-*"))

    def tearDown(self):
        for daemon in self.daemons:
            daemon.stop()
        self.tmp.cleanup()

    def daemon(self, popen, clock=None):
        daemon = SignalDaemon(self.engine, popen=popen, **({"clock": clock} if clock else {}))
        self.daemons.append(daemon)
        return daemon

    def handle(self, daemon, op="receive", expected=ACI, **extra):
        return self.engine.handle({"op": op, "peer": PEER, **extra}, account_context=True,
                                  expected_account=expected, backend=daemon)

    def assert_lock_free(self):
        with (self.state / "receive.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def assert_no_new_homes(self):
        self.assertEqual(set(Path(tempfile.gettempdir()).glob("hamyak-cli-*")), self.homes_before)

class SpawnCount(Base):
    def test_one_shot_backend_starts_a_jvm_per_command(self):
        # Documents the defect: every receive poll was two JVM launches.
        calls = []
        def fake_run(args, timeout=45, text=None):
            calls.append(next(a for a in args if a in RESULTS or a == "receive"))
            name = calls[-1]
            if name == "receive":
                return "\n".join(json.dumps(row) for row in RESULTS["receive"])
            return json.dumps(RESULTS[name])
        self.engine.run = fake_run
        for _ in range(10):
            self.assertTrue(self.engine.handle({"op": "receive", "peer": PEER})["ok"])
        self.assertEqual(len(calls), 20)
        self.assertEqual(calls[:2], ["listAccounts", "receive"])

    def test_connected_session_uses_one_process(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        check = self.handle(daemon, "check-contact", expected=None)
        self.assertEqual(check, {"ok": True, "name": PEER, "account": ACI})
        for _ in range(100):
            reply = self.handle(daemon)
            self.assertEqual(reply["messages"], [{"timestamp": 1000, "text": "fixture in"}])
            self.assertEqual(reply["skipped"], 1)
            self.assertEqual(reply["account"], ACI)
        self.assertEqual(self.handle(daemon, "send", text=TEXT),
                         {"ok": True, "timestamp": 1234, "account": ACI})
        self.assertEqual(fetch_avatar(self.engine, PEER, daemon), b"fixture-avatar")
        self.assertEqual(daemon.spawned, 1)
        self.assertEqual(len(popen.procs), 1)
        methods = [r["method"] for r in popen.procs[0].requests]
        # Identity is still checked on every operation, now inside the process.
        self.assertEqual(methods.count("listAccounts"), 103)
        self.assertEqual(methods.count("receive"), 100)
        self.assertEqual(methods.count("send"), 1)

    def test_receive_and_send_requests(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        self.handle(daemon)
        self.handle(daemon, "send", text=TEXT)
        proc = popen.procs[0]
        self.assertIn("--receive-mode", proc.args)
        self.assertEqual(proc.args[proc.args.index("--receive-mode") + 1], "manual")
        for flag in ("--ignore-attachments", "--ignore-stories", "--ignore-avatars", "--ignore-stickers"):
            self.assertIn(flag, proc.args)
        receive = next(r for r in proc.requests if r["method"] == "receive")
        self.assertEqual(receive["params"], {"account": ACCOUNT, "timeout": 3, "maxMessages": 20})
        send = next(r for r in proc.requests if r["method"] == "send")
        self.assertEqual(send["params"], {"account": ACCOUNT, "recipient": [PEER], "message": TEXT})
        contacts = next(r for r in proc.requests if r["method"] == "listContacts")
        self.assertEqual(contacts["params"], {"account": ACCOUNT, "allRecipients": True, "recipient": [PEER]})

    def test_text_only_on_the_pipe(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        self.handle(daemon, "send", text=TEXT)
        proc = popen.procs[0]
        self.assertNotIn(TEXT, json.dumps(proc.args))
        self.assertNotIn(TEXT, json.dumps(proc.kwargs["env"]))
        self.assertIn(TEXT.encode(), proc.stdin_bytes)
        self.assertIs(proc.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(set(proc.kwargs["env"]), {"HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
                                                   "XDG_CACHE_HOME", "PATH", "LANG"})

    def test_identity_checks_unchanged(self):
        daemon = self.daemon(FakePopen())
        self.assertEqual(self.handle(daemon, expected="someone-else")["error"],
                         "Linked account changed; reconnect before continuing")
        two = dict(RESULTS, listAccounts=[{"number": ACCOUNT}, {"number": OTHER}])
        daemon2 = self.daemon(FakePopen(lambda p, r: p.reply({"jsonrpc": "2.0", "id": r["id"], "result": two[r["method"]]})))
        daemon.stop()
        self.assertEqual(self.handle(daemon2)["error"], "Expected exactly one linked account")

class CrashRecovery(Base):
    def test_crash_during_receive(self):
        state = {"crash": True}
        def script(proc, request):
            if request["method"] == "receive" and state["crash"]:
                proc.exit(1)
            else:
                healthy(proc, request)
        popen = FakePopen(script)
        daemon = self.daemon(popen)
        with self.assertRaises(BackendError):
            self.handle(daemon)
        self.assertFalse(daemon.running())
        self.assert_lock_free()
        self.assert_no_new_homes()
        state["crash"] = False
        self.assertTrue(self.handle(daemon)["ok"])  # first failure: no delay
        self.assertEqual(daemon.spawned, 2)

    def test_crash_during_send_is_uncertain_and_never_retried(self):
        state = {"crash": True}
        def script(proc, request):
            if request["method"] == "send" and state["crash"]:
                proc.exit(1)
            else:
                healthy(proc, request)
        popen = FakePopen(script)
        daemon = self.daemon(popen)
        reply = self.handle(daemon, "send", text=TEXT)
        self.assertEqual(reply, {"ok": False, "uncertain": True,
                                 "error": "Send not confirmed; check Signal before retrying"})
        state["crash"] = False
        self.assertTrue(self.handle(daemon)["ok"])
        sends = [r for p in popen.procs for r in p.requests if r["method"] == "send"]
        self.assertEqual(len(sends), 1)

    def test_timeout_kills_and_reports_uncertain(self):
        def script(proc, request):
            if request["method"] != "send":
                healthy(proc, request)
        popen = FakePopen(script)
        daemon = self.daemon(popen)
        daemon.send = lambda account, peer, text: daemon.call(
            "send", {"account": account, "recipient": [peer], "message": text}, 0.2)
        reply = self.handle(daemon, "send", text=TEXT)
        self.assertTrue(reply["uncertain"])
        self.assertFalse(daemon.running())
        self.assertIsNotNone(popen.procs[0].returncode)
        self.assert_lock_free()

    def test_idle_exit_is_detected(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        self.assertTrue(self.handle(daemon)["ok"])
        popen.procs[0].exit(1)
        self.assertTrue(self.handle(daemon)["ok"])
        self.assertEqual(daemon.spawned, 2)

    def test_command_error_keeps_process(self):
        def script(proc, request):
            if request["method"] == "listContacts":
                proc.reply({"jsonrpc": "2.0", "id": request["id"],
                            "error": {"code": -1, "message": "names " + PEER}})
            else:
                healthy(proc, request)
        popen = FakePopen(script)
        daemon = self.daemon(popen)
        reply = self.handle(daemon, "send", text=TEXT)
        self.assertEqual(reply, {"ok": False, "error": "Contact lookup failed; no message sent"})
        self.assertNotIn("send", [r["method"] for r in popen.procs[0].requests])
        self.assertTrue(daemon.running())
        self.assertEqual(daemon.spawned, 1)

    def test_notifications_and_stale_ids_ignored(self):
        def script(proc, request):
            proc.reply({"jsonrpc": "2.0", "method": "receive", "params": {"envelope": {}}})
            proc.reply({"jsonrpc": "2.0", "id": request["id"] + 1000, "result": "stale"})
            # Only an integer id equal to the request's matches.
            proc.reply({"jsonrpc": "2.0", "id": str(request["id"]), "result": "wrong type"})
            proc.reply({"jsonrpc": "2.0", "id": float(request["id"]), "result": "wrong type"})
            healthy(proc, request)
        daemon = self.daemon(FakePopen(script))
        self.assertTrue(self.handle(daemon)["ok"])

    def test_garbage_and_oversized_lines_stop_the_process(self):
        # A valid reply padded past the limit: truncating it would still parse.
        oversized = lambda r: (json.dumps({"jsonrpc": "2.0", "id": r["id"], "result": []})
                               + " " * 64 + "\n").encode()
        for name, payload in (("garbage", lambda r: b"not json\n"), ("oversized", oversized)):
            with self.subTest(name):
                old = signal_daemon.MAX_LINE
                signal_daemon.MAX_LINE = 64 if name == "oversized" else old
                try:
                    daemon = self.daemon(FakePopen(lambda p, r, payload=payload: p.raw(payload(r))))
                    with self.assertRaises(BackendError):
                        self.handle(daemon)
                    self.assertFalse(daemon.running())
                finally:
                    signal_daemon.MAX_LINE = old
                self.assert_lock_free()

    def test_busy_profile_never_spawns(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        with (self.state / "receive.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.handle(daemon), {"ok": False, "error": "Another receive is in progress"})
        self.assertEqual(popen.procs, [])

    def test_holds_profile_lock_while_running(self):
        daemon = self.daemon(FakePopen())
        self.handle(daemon)
        with (self.state / "receive.lock").open("a") as lock:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # The one-shot path (Firefox host) reports busy rather than waiting.
        self.assertEqual(self.engine.handle({"op": "receive", "peer": PEER})["error"],
                         "Another receive is in progress")

    def test_binary_failure_leaks_nothing_and_is_bounded(self):
        clock = Clock()
        popen = FakePopen()
        def missing():
            raise FileNotFoundError("signal-cli.path")
        self.engine.binary = missing
        daemon = self.daemon(popen, clock)
        # Binary failures count as failures: the backoff applies at once.
        for _ in range(2):
            with self.assertRaises(OSError):
                self.handle(daemon)
        self.assertEqual(self.handle(daemon)["error"], "Signal backend restarting; reconnect in a moment")
        clock.now += 60
        refused = 0
        for _ in range(100):
            try:
                reply = self.handle(daemon)
                self.assertIn("Signal backend", reply["error"])
                refused += 1
            except OSError:
                pass
            self.assert_lock_free()
            self.assert_no_new_homes()
            clock.now += 1
        self.assertEqual(popen.procs, [])
        self.assertLessEqual(daemon.spawned, 8)  # every attempt counts towards the bound
        self.assertGreater(refused, 80)

    def test_spawn_failure_is_bounded(self):
        clock = Clock()
        def broken(args, **kwargs):
            raise FileNotFoundError("signal-cli")
        daemon = self.daemon(broken, clock)
        for _ in range(100):
            try:
                self.handle(daemon)
            except OSError:
                pass
            clock.now += 1
        self.assertLessEqual(daemon.spawned, 8)
        self.assert_lock_free()

class SafetyGates(Base):
    """Checks in handle() and fetch_avatar(), over both backends."""
    def run_gate(self, overrides, action, check):
        results = dict(RESULTS, **overrides)
        with self.subTest(backend="one-shot"):
            calls = []
            def fake_run(args, timeout=45, text=None):
                name = next(a for a in args if a in results)
                calls.append(name)
                if name == "receive":
                    return "\n".join(json.dumps(row) for row in results["receive"])
                return json.dumps(results[name])
            self.engine.run = fake_run
            check(action(None), calls)
        with self.subTest(backend="daemon"):
            popen = FakePopen(lambda proc, r: proc.reply({"jsonrpc": "2.0", "id": r["id"],
                                                          "result": results[r["method"]]}))
            daemon = self.daemon(popen)
            result = action(daemon)
            daemon.stop()
            check(result, [r["method"] for proc in popen.procs for r in proc.requests])

    def test_own_number_refused(self):
        own = {"listAccounts": [{"number": PEER, "aci": ACI}]}
        for op, extra in (("receive", {}), ("send", {"text": TEXT}), ("check-contact", {})):
            def check(reply, calls):
                self.assertEqual(reply, {"ok": False, "error": "Enter the other person's number, not your own"})
                self.assertEqual(calls, ["listAccounts"])
            self.run_gate(own, lambda b, op=op, extra=extra: self.engine.handle(
                {"op": op, "peer": PEER, **extra}, account_context=True,
                expected_account=None, backend=b), check)

    def test_contact_gate_before_send(self):
        for change, error in (({"isBlocked": True}, "Contact is blocked or block status unknown"),
                              ({"unregistered": None}, "Contact registration status not confirmed"),
                              ({"messageExpirationTime": 60}, "Disappearing messages enabled or expiry unknown"),
                              ({"number": OTHER}, "Contact lookup: 0 exact number matches; check saved contact")):
            def check(reply, calls, error=error):
                self.assertEqual(reply, {"ok": False, "error": error})
                self.assertEqual(calls, ["listAccounts", "listContacts"])
                self.assertNotIn("send", calls)
            self.run_gate({"listContacts": [dict(CONTACT, **change)]},
                          lambda b: self.engine.handle({"op": "send", "peer": PEER, "text": TEXT},
                                                       account_context=True, expected_account=ACI,
                                                       backend=b), check)

    def test_avatar_requires_contact_check(self):
        def check(data, calls):
            self.assertIsNone(data)
            self.assertEqual(calls, ["listAccounts", "listContacts"])
        self.run_gate({"listContacts": [dict(CONTACT, isBlocked=True)]},
                      lambda b: fetch_avatar(self.engine, PEER, b), check)
        def allowed(data, calls):
            self.assertEqual(data, b"fixture-avatar")
            self.assertEqual(calls, ["listAccounts", "listContacts", "getAvatar"])
        self.run_gate({}, lambda b: fetch_avatar(self.engine, PEER, b), allowed)

class RespawnBound(Base):
    def test_crash_loop_is_bounded(self):
        clock = Clock()
        popen = FakePopen(lambda proc, request: proc.exit(1), limit=200)
        daemon = self.daemon(popen, clock)
        refused = 0
        spawn_times = []
        for _ in range(3600):  # one simulated hour, one attempt per second
            before = daemon.spawned
            try:
                reply = self.handle(daemon)
                self.assertFalse(reply["ok"])
                self.assertIn("Signal backend", reply["error"])
                refused += 1
            except BackendError:
                pass
            if daemon.spawned != before:
                spawn_times.append(clock.now)
            clock.now += 1
        # Backoff reaches 60 s, so roughly one spawn a minute at most.
        self.assertLessEqual(len(spawn_times), 3600 // 60 + len(signal_daemon.BACKOFF))
        for i, start in enumerate(spawn_times):
            in_window = [t for t in spawn_times[i:] if t - start < signal_daemon.SPAWN_WINDOW]
            self.assertLessEqual(len(in_window), signal_daemon.MAX_SPAWNS)
        self.assertGreater(refused, 3000)
        self.assertFalse(daemon.running())

    def test_hard_cap_on_restarts(self):
        clock = Clock()
        popen = FakePopen()
        daemon = self.daemon(popen, clock)
        for _ in range(signal_daemon.MAX_SPAWNS):
            self.assertTrue(self.handle(daemon)["ok"])
            daemon.stop()
        reply = self.handle(daemon)
        self.assertEqual(reply["error"], "Signal backend restarted too often; reconnect in a few minutes")
        self.assertEqual(len(popen.procs), signal_daemon.MAX_SPAWNS)
        clock.now += signal_daemon.SPAWN_WINDOW
        self.assertTrue(self.handle(daemon)["ok"])

    def test_success_resets_backoff(self):
        clock = Clock()
        state = {"crash": 0}
        def script(proc, request):
            if state["crash"]:
                state["crash"] -= 1
                proc.exit(1)
            else:
                healthy(proc, request)
        daemon = self.daemon(FakePopen(script), clock)
        state["crash"] = 2
        for _ in range(2):
            with self.assertRaises(BackendError):
                self.handle(daemon)
        self.assertIn("restarting", self.handle(daemon)["error"])
        clock.now += signal_daemon.BACKOFF[1]
        self.assertTrue(self.handle(daemon)["ok"])
        daemon.stop()
        state["crash"] = 1
        with self.assertRaises(BackendError):
            self.handle(daemon)
        self.assertTrue(self.handle(daemon)["ok"])  # counter was reset: no delay

class Shutdown(Base):
    def test_clean_stop(self):
        popen = FakePopen()
        daemon = self.daemon(popen)
        self.handle(daemon)
        proc = popen.procs[0]
        daemon.stop()
        self.assertTrue(proc.stdin.closed)
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(proc.terminated or proc.killed)
        self.assertTrue(proc.stdout.closed)
        self.assertFalse(daemon.running())
        self.assertFalse(any(t.name == "hamyak-signal-reader" for t in threading.enumerate()))
        self.assert_lock_free()
        self.assert_no_new_homes()
        daemon.stop()  # idempotent
        self.assertEqual(daemon.spawned, 1)

    def test_stop_escalates_when_eof_is_ignored(self):
        for stubborn in (False, True):
            with self.subTest(stubborn=stubborn):
                def setup(proc, stubborn=stubborn):
                    proc.hang_on_eof = True
                    proc.ignore_terminate = stubborn
                popen = FakePopen(setup=setup)
                daemon = self.daemon(popen)
                self.handle(daemon)
                daemon.stop()
                proc = popen.procs[0]
                self.assertTrue(proc.terminated)
                self.assertEqual(proc.killed, stubborn)
                self.assertIsNotNone(proc.returncode)
                self.assert_lock_free()

    def test_stop_before_start(self):
        daemon = self.daemon(FakePopen())
        daemon.stop()
        self.assertEqual(daemon.spawned, 0)

    def test_call_without_process(self):
        with self.assertRaises(BackendError):
            self.daemon(FakePopen()).call("listAccounts", {}, 1)

    def test_avatar_rejects_invalid_peer_without_spawning(self):
        popen = FakePopen()
        self.assertIsNone(fetch_avatar(self.engine, "not a recipient", self.daemon(popen)))
        self.assertEqual(popen.procs, [])

@unittest.skipUnless(os.environ.get("HAMYAK_TEST_SIGNAL_CLI"), "set HAMYAK_TEST_SIGNAL_CLI to run the real binary")
class RealBinary(Base):
    """The qualified signal-cli with an empty throwaway data directory: no account."""
    def test_one_process_answers_repeated_calls(self):
        self.engine.binary = lambda: os.environ["HAMYAK_TEST_SIGNAL_CLI"]
        daemon = self.daemon(subprocess.Popen)
        for _ in range(20):
            with daemon.session() as cli:
                self.assertEqual(cli.list_accounts(), [])
        with daemon.session() as cli:
            with self.assertRaises(signal_daemon.CommandError):
                cli.receive(ACCOUNT)
            self.assertEqual(cli.list_accounts(), [])
        self.assertEqual(daemon.spawned, 1)
        daemon.stop()
        self.assertFalse(daemon.running())
        self.assert_lock_free()
        self.assert_no_new_homes()

if __name__ == "__main__":
    unittest.main()
