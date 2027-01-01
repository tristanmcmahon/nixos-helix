"""Headless runtime smoke: start the game under a virtual display, no desktop.

Runs the game inside the same bubblewrap sandbox as the build (no network,
no home, read-only store), against Xvfb and Mesa software rendering, with a
disposable save path. It proves the binary starts, links, renders and stays up;
it does not prove the game is playable. That is the owner's acceptance.

Every per-game fact comes from the game definition (``manifests/<id>.toml``:
``[runtime]`` entrypoint, args and env, ``[[rom]]`` hashes, ``[smoke]``
checks). Nothing here knows a particular game. ``plan_for`` re-checks every
field it relies on, because manifest.py is outside the owner-only surface.

Two stages:

- ``executable``: a copy of the entrypoint alone runs as ``/work/game`` for
  ``seconds`` under ``timeout``; it passes when ``timeout`` had to kill it and
  it wrote one of ``saves_any``. This is the original single-binary smoke,
  unchanged for sm64ex (whose source build is owner-reviewed); its verdict
  still reads ``timeout``'s status from the shared log.
- ``tree``: a copy of the whole install tree runs from ``/work/tree``. Declared
  ``assets`` must exist first. A runtime ROM (``rom_target``) is supplied by
  the caller into ``/work/rom`` and re-verified against the definition's
  SHA-1s here. The game runs in a NESTED bubblewrap sandbox with its own PID
  namespace, its own /proc and its own mounts: it sees only the store, the
  X socket directory, its tree, save, data and ROM directories, and none of
  the harness's processes, file descriptors or files. Its stdout and stderr
  go to its own log. The harness (outside that sandbox) reads a per-run
  nonce, checks liveness, lists the client windows, kills the game's whole
  PID namespace, and writes its nonce-framed report to ``/work/.h/report``,
  a directory that is never mounted into the game's sandbox. A missing or
  ambiguous report is a FAIL. The game passes when it is still alive after
  ``seconds``, a client window (never the root window) has the declared
  title, and it wrote one of ``saves_any`` (if declared). Because the game
  cannot see any harness process, reading harness memory through
  /proc/<pid>/mem is not possible whatever the host's ptrace_scope.

However a smoke ends (pass, fail or exception), its work, output and log
directories, and with them every ROM and tree copy, are deleted after their
permissions are restored. The sandbox's own stdout is capped at LOG_CAP bytes.
Afterwards everything left under the stage is scanned for windows of the
ROM's bytes. If anything survives, the smoke raises SmokeError: a ROM copy is
never left behind silently.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import tempfile

from . import runner

SMOKE_SECONDS = 20
SCREEN = "-screen 0 1280x720x24"
TOOLS = ("xvfb-run", "xorg-server", "xauth")
WINDOW_TOOLS = ("xorg.xwininfo",)
SMOKE_ENV = {"LIBGL_ALWAYS_SOFTWARE": "1", "__GLX_VENDOR_LIBRARY_NAME": "mesa",
             "SDL_AUDIODRIVER": "dummy"}
_PLACEHOLDER = re.compile(r"\{(saves|data|tree|rom|romdir)\}")
EXECUTABLE_PLACEHOLDERS = frozenset({"saves", "data"})
# The only arguments accept may run the built binary with, outside the sandbox.
EXEC_PROBES = frozenset({("--help",), ("-h",), ("--version",)})
MAX_LOG = 1 << 20
LOG_CAP = 64 * 1024            # bytes of sandbox stdout kept (the rest is dropped)
ROM_WINDOW = 512               # leftover scan: byte windows sampled from the ROM ...
ROM_WINDOWS = 16               # ... at most this many, each with varied content
# What xwininfo -root -tree prints on an empty display, and for unnamed
# windows. A declared title must not be found in any of it.
GENERIC_XWININFO = (
    "xwininfo: Window id: 0x25b (the root window) (has no name)\n"
    "  Root window id: 0x25b (the root window) (has no name)\n"
    "  Parent window id: 0x0 (none)\n"
    "     0 children.\n     1 child:\n     2 children:\n"
    "     0x400001 (has no name): ()  1x1+-1+-1  +-1+-1\n")
# A client window line: indented id, then its quoted name.
_CLIENT_WINDOW = re.compile(r'^\s+0x[0-9a-fA-F]+ "(?P<name>.*)": \(')
# A title with line breaks (The Force Engine 1.22 sets "The Force Engine  \n1.22.420\n") makes xwininfo split the client
# line: the id and the start of the name, up to MAX_TITLE_BREAKS plain middle lines, then a line beginning with the
# closing '": ('. Only that exact shape is rejoined (the head and middle lines joined by spaces); a middle line that could
# be another window line, a quote or a marker leaves every line unjoined. A title can still contain text that xwininfo
# prints as a separate window line, as before this rejoin; that gains a game nothing, since it sets its titles anyway.
MAX_TITLE_BREAKS = 3
_CLIENT_WINDOW_HEAD = re.compile(r'^\s+0x[0-9a-fA-F]+ "[^"]*$')
_TITLE_MIDDLE = re.compile(r'[ -!#-~]*')          # printable, no double quote


def _client_window_names(body: list[str]) -> list[str]:
    names, i = [], 0
    while i < len(body):
        line = body[i]
        if _CLIENT_WINDOW_HEAD.match(line):
            for k in range(1, MAX_TITLE_BREAKS + 1):
                if i + k >= len(body):
                    break
                nxt = body[i + k]
                if nxt.startswith('": ('):
                    line, i = " ".join([line, *body[i + 1:i + k]]) + nxt, i + k
                    break
                if not _TITLE_MIDDLE.fullmatch(nxt) or re.match(r"\s*0x", nxt) or nxt.startswith("hamcomp-smoke-"):
                    break
        m = _CLIENT_WINDOW.match(line)
        if m:
            names.append(m.group("name"))
        i += 1
    return names


@dataclass(frozen=True)
class Smoke:
    status: str          # PASS / FAIL
    detail: str


class SmokeError(ValueError):
    """The game definition cannot be smoked as written, or a smoke could not clean up."""


@dataclass(frozen=True)
class Plan:
    """Everything the smoke needs, taken from one game definition."""
    game: str
    entrypoint: str
    stage: str
    seconds: int
    args: tuple[str, ...]
    env: tuple[tuple[str, str], ...]
    window: str | None
    assets: tuple[str, ...]
    saves_any: tuple[str, ...]
    rom_target: str | None
    rom_sha1: tuple[str, ...]


def _relative(path) -> bool:
    return (isinstance(path, str) and bool(path) and not path.startswith("/") and "\0" not in path
            and "\\" not in path and all(part not in ("", ".", "..") for part in path.split("/")))


def window_title_ok(title) -> bool:
    """A specific, non-trivial window title: never one the root window or xwininfo's own text matches."""
    if not isinstance(title, str) or title != title.strip() or len(title) < 3 or len(title) > 128:
        return False
    if not re.fullmatch(r"[ -~]+", title) or len(re.findall(r"[A-Za-z]", title)) < 2:
        return False
    if re.fullmatch(r"(?i)\s*0x[0-9a-f]*\s*", title):
        return False
    low = title.lower()
    return low not in GENERIC_XWININFO.lower() and "root window" not in low and "has no name" not in low


def plan_for(manifest) -> Plan:
    """The smoke plan of a parsed manifest; SmokeError when it has none or it is unusable."""
    spec = getattr(manifest, "smoke", None)
    if spec is None:
        raise SmokeError(f"{manifest.id}: the game definition has no [smoke] checks")
    if not manifest.entrypoint:
        raise SmokeError(f"{manifest.id}: the game definition has no [runtime] entrypoint")
    if not spec.window and not spec.saves_any:
        raise SmokeError(f"{manifest.id}: [smoke] declares neither window nor saves_any")
    if spec.stage not in ("executable", "tree"):
        raise SmokeError(f"{manifest.id}: unknown smoke stage {spec.stage!r}")
    if spec.stage == "executable" and (manifest.rom_target or spec.window or spec.assets):
        raise SmokeError(f"{manifest.id}: stage 'executable' takes no runtime ROM, window or assets")
    if type(spec.seconds) is not int or not 5 <= spec.seconds <= 300:
        raise SmokeError(f"{manifest.id}: smoke seconds must be 5 to 300")
    if not all(_relative(p) for p in (manifest.entrypoint, *spec.assets, *spec.saves_any)):
        raise SmokeError(f"{manifest.id}: smoke paths must stay inside the tree")
    if manifest.rom_target is not None and (not _relative(manifest.rom_target) or "/" in manifest.rom_target):
        raise SmokeError(f"{manifest.id}: rom_target must be one path component")
    if not manifest.roms or not all(r.sha1 for r in manifest.roms):
        raise SmokeError(f"{manifest.id}: the definition names no ROM SHA-1")
    if spec.window is not None and not window_title_ok(spec.window):
        raise SmokeError(f"{manifest.id}: window {spec.window!r} is not a specific window title "
                         "(it would match the root window or xwininfo's own output)")
    if spec.exec_probe and tuple(spec.exec_probe) not in EXEC_PROBES:
        raise SmokeError(f"{manifest.id}: exec_probe must be one of {sorted(EXEC_PROBES)}")
    args = tuple(spec.args if spec.args is not None else manifest.run_args)
    if spec.stage == "executable":
        used = {name for a in args for name in _PLACEHOLDER.findall(a)}
        if used - EXECUTABLE_PLACEHOLDERS:
            raise SmokeError(f"{manifest.id}: stage 'executable' cannot fill {sorted(used - EXECUTABLE_PLACEHOLDERS)}")
    return Plan(game=manifest.id, entrypoint=manifest.entrypoint, stage=spec.stage,
                seconds=spec.seconds, args=args, env=tuple(manifest.run_env), window=spec.window,
                assets=tuple(spec.assets), saves_any=tuple(spec.saves_any),
                rom_target=manifest.rom_target,
                rom_sha1=tuple(h for r in manifest.roms for h in r.sha1))


def _tool_env(packages: tuple[str, ...] = TOOLS) -> dict[str, str]:
    out = subprocess.run(["nix-shell", "-p", *packages, "--run", "env -0"],
                         capture_output=True, check=True, timeout=300).stdout
    env = dict(item.split("=", 1) for item in out.decode().split("\0") if "=" in item)
    return {"PATH": env["PATH"]}


def _fill(text: str, values: dict[str, str]) -> str:
    # Single pass, as launch.build_command does: substitutions are never re-scanned.
    def one(match):
        if match.group(1) not in values:
            raise SmokeError(f"placeholder {{{match.group(1)}}} is not available to this smoke")
        return values[match.group(1)]
    return _PLACEHOLDER.sub(one, text)


def _saved(save: Path, names: tuple[str, ...]) -> bool:
    """A declared save file the game really wrote: a regular file, not a directory or symlink.

    A save directory the game made unreadable counts as no save (never an error).
    """
    for name in names:
        try:
            if stat.S_ISREG(os.lstat(save / name).st_mode):
                return True
        except OSError:
            continue
    return False


def _make_writable(root: Path) -> None:
    """Restore owner rwx on every directory and file under root (never following symlinks)."""
    if root.is_symlink() or not root.exists():
        return
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = os.path.join(directory, name)
            try:
                if not stat.S_ISLNK(os.lstat(path).st_mode):
                    os.chmod(path, 0o700)
            except OSError:
                pass


def scrub(*roots: Path) -> list[str]:
    """Delete each root after restoring permissions; return what could not be removed."""
    left = []
    for root in roots:
        _make_writable(root)
        if root.is_symlink():
            root.unlink(missing_ok=True)
        else:
            shutil.rmtree(root, ignore_errors=True)
        if root.exists() or root.is_symlink():
            survivors = [str(p) for p in root.rglob("*")] if root.is_dir() else [str(root)]
            left += survivors or [str(root)]
    return left


def headless_smoke(tree: Path, scratch: Path, *, bwrap: str, plan: Plan, supply_rom=None) -> Smoke:
    """Run the install ``tree`` as ``plan`` says; PASS only when every declared check holds.

    ``supply_rom(directory, name)`` writes the verified runtime ROM to
    ``directory/name``; it is required exactly when the plan has a rom_target.
    Raises SmokeError if its work or output could not be deleted afterwards.
    """
    if plan.stage == "executable":
        return _executable_smoke(Path(tree) / plan.entrypoint, scratch, bwrap=bwrap, plan=plan)
    return _tree_smoke(Path(tree), scratch, bwrap=bwrap, plan=plan, supply_rom=supply_rom)


def rom_windows(data: bytes) -> list[bytes]:
    """Byte windows sampled across a ROM, skipping low-variety ones (padding), for the leftover scan."""
    if len(data) <= ROM_WINDOW:
        return [data] if len(set(data)) >= 16 else []
    step = max(1, (len(data) - ROM_WINDOW) // ROM_WINDOWS)
    picks = []
    for offset in range(0, len(data) - ROM_WINDOW + 1, step):
        window = data[offset:offset + ROM_WINDOW]
        if len(set(window)) >= 32 and window not in picks:
            picks.append(window)
        if len(picks) == ROM_WINDOWS:
            break
    return picks


def rom_leaks(root: Path, windows: list[bytes]) -> list[str]:
    """Regular files under root that contain any of the ROM windows (whatever their names)."""
    if not windows:
        return []
    found = []
    overlap = max(len(w) for w in windows) - 1
    for directory, _dirs, files in os.walk(root, followlinks=False):
        for name in files:
            path = Path(directory, name)
            try:
                if not stat.S_ISREG(path.lstat().st_mode):
                    continue
                with open(path, "rb") as stream:
                    tail = b""
                    for block in iter(lambda: stream.read(1 << 20), b""):
                        buf = tail + block
                        if any(w in buf for w in windows):
                            found.append(str(path))
                            break
                        tail = buf[-overlap:] if overlap else b""
            except OSError:
                found.append(str(path))          # unreadable: cannot prove it holds no ROM
    return found


def _cleaned(*roots: Path, scratch: Path | None = None, windows: list[bytes] = ()) -> None:
    left = scrub(*roots)
    if left:
        raise SmokeError(f"the smoke could not remove its copies (a ROM copy may remain): {left[:5]}")
    leaks = rom_leaks(scratch, list(windows)) if scratch is not None else []
    if leaks:
        raise SmokeError(f"ROM bytes were left behind by the smoke: {leaks[:5]}")


def _executable_smoke(executable: Path, scratch: Path, *, bwrap: str, plan: Plan) -> Smoke:
    work = Path(tempfile.mkdtemp(prefix="smoke-", dir=scratch))
    out = Path(tempfile.mkdtemp(prefix="smoke-out-", dir=scratch))
    logs = Path(tempfile.mkdtemp(prefix="smoke-log-", dir=scratch))
    try:
        (work / "save").mkdir()
        values = {"saves": "/work/save", "data": "/work/data"}
        if any("{data}" in a for a in plan.args):
            (work / "data").mkdir()
        args = " ".join(shlex.quote(_fill(a, values)) for a in plan.args)
        env = _tool_env()
        # The executable is copied in so the smoke never touches the install tree.
        (work / "game").write_bytes(executable.read_bytes())
        os.chmod(work / "game", 0o755)
        command = f"timeout {plan.seconds} xvfb-run -a -s '{SCREEN}' /work/game"
        argv = ("sh", "-c", (f"{command} {args}" if args else command) + "; echo exit=$?")
        result = runner.run(
            bwrap, work, out, argv, env["PATH"], runner.Limits(wall_seconds=plan.seconds + 60),
            log=logs / "smoke.log", ro_binds=("/run/opengl-driver",),
            extra_env=dict(SMOKE_ENV), symlinks=_links(env["PATH"]))
        # `timeout` exits 124 when it had to kill a still-running game: that is the pass.
        text = result.tail
        survived = "exit=124" in text
        saved = _saved(work / "save", plan.saves_any)
        if survived and saved:
            return Smoke("PASS", f"ran {plan.seconds}s under Xvfb/Mesa and wrote its save files")
        return Smoke("FAIL", f"survived={survived} saved={saved}; tail: {text[-300:]!r}")
    finally:
        _cleaned(work, out, logs)


def nested_bwrap(bwrap: str) -> str | None:
    """The bubblewrap binary the harness runs inside the sandbox to isolate the game.

    It must live in the read-only Nix store, the only host path the outer
    sandbox can see; otherwise the tree smoke cannot isolate the game and fails.
    """
    path = os.path.realpath(shutil.which(bwrap) or bwrap)
    return path if path.startswith("/nix/store/") and os.access(path, os.X_OK) else None


def _tree_scripts(plan: Plan, values: dict[str, str], *, nested: str,
                  links: dict[str, str]) -> tuple[str, str]:
    """(harness, inner) shell scripts for a tree smoke; every value is shell-quoted."""
    q = shlex.quote
    env = {"HOME": values["saves"], "XDG_DATA_HOME": values["saves"]}
    env.update({k: _fill(v, values) for k, v in plan.env})
    sandbox = [q(nested), "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
               "--ro-bind", "/nix/store", "/nix/store", "--ro-bind-try", "/run/opengl-driver",
               "/run/opengl-driver", "--proc", "/proc", "--dev", "/dev", "--bind", "/tmp", "/tmp",
               "--bind", "/work/tree", "/work/tree", "--bind", "/work/save", "/work/save",
               "--bind", "/work/data", "/work/data"]
    if plan.rom_target is not None:
        sandbox += ["--ro-bind", "/work/rom", "/work/rom"]
    for dest, target in sorted(links.items()):
        sandbox += ["--symlink", q(target), q(dest)]
    sandbox += ["--chdir", "/work/tree"]
    command = " ".join(
        ["env", *(q(f"{k}={v}") for k, v in env.items()), *sandbox, "--",
         q(f"/work/tree/{plan.entrypoint}"), *(q(_fill(a, values)) for a in plan.args)])
    windows = "xwininfo -root -tree 2>/dev/null\n" if plan.window else ""
    # inner.sh runs under Xvfb, outside the game's sandbox. Only the game's own
    # log is open to it; every other descriptor is closed.
    inner = (
        f"{command} </dev/null >/out/game.log 2>&1 3>&- 4>&- 5>&- 6>&- 7>&- 8>&- 9>&- &\n"
        "pid=$!\n"
        f"sleep {plan.seconds}\n"
        "alive=0\n"
        "kill -0 \"$pid\" 2>/dev/null && alive=1\n"
        "echo \"alive=$alive\"\n"
        f"{windows}"
        "kill -9 \"$pid\" 2>/dev/null\n"          # the game's whole PID namespace dies with it
        "wait \"$pid\" 2>/dev/null\n"
        "exit 0\n")
    # harness.sh takes the nonce, collects inner.sh's report and writes it,
    # framed by the nonce, into /work/.h, which the game's sandbox never mounts.
    harness = (
        "n=$(cat /work/.h/nonce) || exit 97\n"
        "rm -f /work/.h/nonce\n"
        f"res=$(xvfb-run -a -s '{SCREEN}' sh /work/.h/inner.sh)\n"
        "printf 'hamcomp-smoke-begin %s\\n%s\\nhamcomp-smoke-end %s\\n' \"$n\" \"$res\" \"$n\""
        " > /work/.h/report\n"
        "echo hamcomp-smoke harness done\n")
    return harness, inner


def harness_report(log_text: str, nonce: str):
    """(alive, window names) from the harness's nonce-framed report; None when it is absent or ambiguous."""
    begin, end = f"hamcomp-smoke-begin {nonce}", f"hamcomp-smoke-end {nonce}"
    lines = log_text.splitlines()
    if lines.count(begin) != 1 or lines.count(end) != 1:
        return None
    first, last = lines.index(begin), lines.index(end)
    if last < first:
        return None
    body = lines[first + 1:last]
    alive = [line for line in body if re.fullmatch(r"alive=[01]", line)]
    if len(alive) != 1:
        return None
    names = _client_window_names(body)
    return alive[0] == "alive=1", names


def _tree_smoke(tree: Path, scratch: Path, *, bwrap: str, plan: Plan, supply_rom) -> Smoke:
    missing = [a for a in plan.assets
               if not (tree / a).is_file() or (tree / a).is_symlink()]
    if not (tree / plan.entrypoint).is_file():
        missing.insert(0, plan.entrypoint)
    if missing:
        return Smoke("FAIL", f"install tree lacks declared files: {missing[:5]}")
    if plan.rom_target is not None and supply_rom is None:
        return Smoke("FAIL", "the definition needs a runtime ROM and none was supplied")
    if plan.window is not None and not window_title_ok(plan.window):
        return Smoke("FAIL", f"window {plan.window!r} is not a specific window title")
    nested = nested_bwrap(bwrap)
    if nested is None:
        return Smoke("FAIL", "the game cannot be isolated: bubblewrap is not in the Nix store")
    work = Path(tempfile.mkdtemp(prefix="smoke-", dir=scratch))
    out = Path(tempfile.mkdtemp(prefix="smoke-out-", dir=scratch))
    logs = Path(tempfile.mkdtemp(prefix="smoke-log-", dir=scratch))
    windows: list[bytes] = []
    try:
        for name in ("save", "data"):
            (work / name).mkdir()
        (work / ".h").mkdir(mode=0o700)
        # A copy, so the smoke never touches the staged tree it is judging.
        shutil.copytree(tree, work / "tree", symlinks=False)
        values = {"saves": "/work/save", "data": "/work/data", "tree": "/work/tree"}
        if plan.rom_target is not None:
            (work / "rom").mkdir(mode=0o700)
            supply_rom(work / "rom", plan.rom_target)
            rom = work / "rom" / plan.rom_target
            if rom.is_symlink() or not rom.is_file():
                return Smoke("FAIL", "the runtime ROM was not supplied")
            if _sha1(rom) not in {h.lower() for h in plan.rom_sha1}:
                return Smoke("FAIL", "the supplied ROM does not match the definition's SHA-1")
            windows = rom_windows(rom.read_bytes())
            values.update(rom=f"/work/rom/{plan.rom_target}", romdir="/work/rom")
        env = _tool_env(TOOLS + (WINDOW_TOOLS if plan.window else ()))
        links = _links(env["PATH"])
        try:
            harness, inner = _tree_scripts(plan, values, nested=nested, links=links)
        except SmokeError as exc:
            return Smoke("FAIL", str(exc))
        nonce = secrets.token_hex(16)
        fd = os.open(work / ".h" / "nonce", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(nonce)
        (work / ".h" / "harness.sh").write_text(harness)
        (work / ".h" / "inner.sh").write_text(inner)
        result = runner.run(
            bwrap, work, out, ("sh", "-c", f"sh /work/.h/harness.sh 2>&1 | head -c {LOG_CAP}"),
            env["PATH"], runner.Limits(wall_seconds=plan.seconds + 60),
            log=logs / "smoke.log", ro_binds=("/run/opengl-driver",),
            extra_env=dict(SMOKE_ENV), symlinks=links)
        try:
            with open(work / ".h" / "report", "rb") as stream:
                text = stream.read(MAX_LOG).decode("utf-8", "replace")
        except OSError:
            text = ""
        report = harness_report(text, nonce)
        if report is None:
            return Smoke("FAIL", f"the harness report is missing or ambiguous; tail: {result.tail[-300:]!r}")
        alive, names = report
        seen = any(plan.window in name for name in names) if plan.window else None
        saved = _saved(work / "save", plan.saves_any) if plan.saves_any else None
        if alive and seen is not False and saved is not False:
            found = [f"window {plan.window!r} appeared"] if seen else []
            found += ["it wrote its save files"] if saved else []
            return Smoke("PASS", f"ran {plan.seconds}s under Xvfb/Mesa; " + " and ".join(found))
        return Smoke("FAIL", f"alive={alive} window={seen} saved={saved}; tail: {result.tail[-300:]!r}")
    finally:
        # The ROM copy, the tree copy, the game's output and the sandbox log never
        # outlive the smoke; then nothing under the stage may hold ROM bytes.
        _cleaned(work, out, logs, scratch=scratch, windows=windows)


def _sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _links(path_env: str) -> dict[str, str]:
    from .pipeline import interpreter_links
    return interpreter_links(path_env)
