"""One long-lived signal-cli JSON-RPC process for the desktop app (hamLife#16).

The desktop app used to start a JVM for every command: listAccounts and
receive on every poll (about every 5 s while connected), plus listContacts
and send for each message. This backend keeps one `signal-cli jsonRpc`
process for a connected session and offers the same methods as the native
host's OneShot backend, so every identity, contact and filter check in
`handle()` is unchanged.

- `--receive-mode manual`: nothing is received or acknowledged except inside
  an explicit `receive` call, exactly like the one-shot CLI. Receive keeps the
  same `timeout` (3 s) and `maxMessages` (20).
- Calls are serialised and run one at a time. Message text goes to the
  process on its stdin pipe, never in argv. stderr is discarded, and nothing
  here logs requests, replies, numbers or message text.
- The receive.lock is held for the process lifetime, so the Firefox host and
  attended diagnostics see "Another receive is in progress" instead of
  waiting on signal-cli's own profile lock. stop() releases it.
- Any timeout, crash, unreadable or oversized line kills the process. The
  failed call raises, and a send that fails this way is reported as
  uncertain; nothing is ever retried here. Respawns are bounded by a
  backoff after consecutive failures and by a hard cap per window.
"""
import collections
import fcntl
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time

MAX_LINE = 16 * 1024 * 1024       # an avatar is at most 4 MiB, about 5.6 MB as base64
BACKOFF = (0, 2, 5, 15, 60)       # seconds before a spawn after 1, 2, 3, 4, 5+ consecutive failures
MAX_SPAWNS = 6                    # hard cap on spawns per window, clean restarts included
SPAWN_WINDOW = 300
STOP_GRACE = 5                    # signal-cli exits by itself when stdin closes
KILL_GRACE = 3

_EOF = object()
_BAD = object()

class BackendError(subprocess.SubprocessError):
    """The process failed (timeout, crash or protocol error) and was stopped."""

class CommandError(subprocess.SubprocessError):
    """signal-cli answered with a JSON-RPC error; the process is still healthy."""

class SignalDaemon:
    def __init__(self, engine, *, popen=subprocess.Popen, clock=time.monotonic):
        self.engine = engine
        self._popen = popen
        self._clock = clock
        self._mutex = threading.RLock()
        self._proc = None
        self._reader = None
        self._queue = None
        self._lock = None
        self._home = None
        self._next_id = 0
        self._failures = 0
        self._not_before = 0.0
        self._spawns = collections.deque()
        self.spawned = 0

    # -- lifecycle -----------------------------------------------------------
    def running(self):
        return self._proc is not None and self._proc.poll() is None

    def session(self):
        return _Session(self)

    def _ensure(self):
        if self._proc is not None:
            if self._proc.poll() is None:
                return
            # It exited while idle; that counts as a failure.
            self._fail()
        now = self._clock()
        while self._spawns and now - self._spawns[0] >= SPAWN_WINDOW:
            self._spawns.popleft()
        if now < self._not_before:
            raise self.engine.Busy("Signal backend restarting; reconnect in a moment")
        if len(self._spawns) >= MAX_SPAWNS:
            raise self.engine.Busy("Signal backend restarted too often; reconnect in a few minutes")
        profile = self.engine.STATE / "signal"
        lock = (self.engine.STATE / "receive.lock").open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise self.engine.Busy() from None
        # From here on, every attempt counts towards the bound, and any
        # failure releases the lock and the temporary HOME explicitly.
        self._spawns.append(now)
        self.spawned += 1
        home = None
        try:
            home = tempfile.mkdtemp(prefix="hamyak-cli-")
            env = {"HOME": home, "XDG_DATA_HOME": home, "XDG_CONFIG_HOME": home,
                   "XDG_CACHE_HOME": home, "PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"}
            args = [self.engine.binary(), "--data-dir", str(profile), "-o", "json", "jsonRpc",
                    "--receive-mode", "manual", "--ignore-attachments", "--ignore-stories",
                    "--ignore-avatars", "--ignore-stickers"]
            proc = self._popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, close_fds=True)
        except BaseException:
            if home is not None:
                shutil.rmtree(home, ignore_errors=True)
            lock.close()
            self._failures += 1
            self._not_before = self._clock() + BACKOFF[min(self._failures, len(BACKOFF)) - 1]
            raise
        self._proc, self._lock, self._home = proc, lock, home
        self._queue = queue.Queue(maxsize=64)
        self._reader = threading.Thread(target=_read, args=(proc.stdout, self._queue),
                                        name="hamyak-signal-reader", daemon=True)
        self._reader.start()

    def _fail(self):
        self._failures += 1
        self._not_before = self._clock() + BACKOFF[min(self._failures, len(BACKOFF)) - 1]
        self._terminate(graceful=False)

    def stop(self):
        """Clean shutdown: close stdin, let signal-cli exit, then escalate."""
        with self._mutex:
            self._terminate(graceful=True)

    def _terminate(self, graceful):
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=STOP_GRACE if graceful else 0.5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=KILL_GRACE)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=2)
            self._reader = None
        if proc is not None:
            try:
                proc.stdout.close()
            except (OSError, ValueError):
                pass
        self._queue = None
        if self._lock is not None:
            self._lock.close()
            self._lock = None
        if self._home is not None:
            shutil.rmtree(self._home, ignore_errors=True)
            self._home = None

    # -- requests ------------------------------------------------------------
    def call(self, method, params, timeout):
        with self._mutex:
            if self._proc is None:
                raise BackendError("Signal backend not running")
            self._next_id += 1
            rid = self._next_id
            line = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            try:
                self._proc.stdin.write(line.encode("utf-8") + b"\n")
                self._proc.stdin.flush()
            except (OSError, ValueError):
                self._fail()
                raise BackendError("Signal backend stopped") from None
            deadline = self._clock() + timeout
            while True:
                remaining = deadline - self._clock()
                if remaining <= 0:
                    self._fail()
                    raise BackendError("Signal backend timed out")
                try:
                    reply = self._queue.get(timeout=min(remaining, 1.0))
                except queue.Empty:
                    continue
                if reply is _EOF or reply is _BAD:
                    self._fail()
                    raise BackendError("Signal backend stopped")
                if type(reply.get("id")) is not int or reply["id"] != rid:
                    continue
                if "error" in reply:
                    # A healthy process refused the command. Never surface
                    # its text: it can name numbers.
                    self._failures = 0
                    raise CommandError("Signal command failed")
                if "result" not in reply:
                    self._fail()
                    raise BackendError("Signal backend protocol error")
                self._failures = 0
                return reply["result"]

    def list_accounts(self):
        return self.call("listAccounts", {}, 45)

    def list_contacts(self, account, peer):
        return self.call("listContacts", {"account": account, "allRecipients": True,
                                          "recipient": [peer]}, 45)

    def send(self, account, peer, text):
        return self.call("send", {"account": account, "recipient": [peer], "message": text}, 60)

    def receive(self, account):
        return self.call("receive", {"account": account, "timeout": 3, "maxMessages": 20}, 45)

    def avatar(self, account, peer):
        return self.call("getAvatar", {"account": account, "profile": peer}, 25)

class _Session:
    def __init__(self, daemon):
        self.daemon = daemon

    def __enter__(self):
        self.daemon._mutex.acquire()
        try:
            self.daemon._ensure()
        except BaseException:
            self.daemon._mutex.release()
            raise
        return self.daemon

    def __exit__(self, *exc):
        self.daemon._mutex.release()
        return False

def _read(stdout, out):
    """Forward JSON-RPC responses (objects with an id) and drop notifications."""
    try:
        while True:
            line = stdout.readline(MAX_LINE + 1)
            if not line:
                break
            if len(line) > MAX_LINE or not line.endswith(b"\n"):
                _put(out, _BAD)
                return
            try:
                message = json.loads(line)
            except ValueError:
                _put(out, _BAD)
                return
            if isinstance(message, dict) and message.get("id") is not None:
                try:
                    out.put_nowait(message)
                except queue.Full:
                    return  # the waiting call times out and the process is stopped
    except (OSError, ValueError):
        pass
    _put(out, _EOF)

def _put(out, marker):
    # Never block: if the queue is full the waiting call times out and the
    # process is stopped, so the reader thread always ends.
    try:
        out.put_nowait(marker)
    except queue.Full:
        pass
