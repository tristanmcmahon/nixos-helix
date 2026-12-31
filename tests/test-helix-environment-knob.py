#!/usr/bin/env python3
"""Offline tests for the helix-environment knob actuation adapter (hamLife #831, increment 1).

Never touches Helix: every input is a fixture under tests/fixtures/helix-environment, and the actuation
adapter runs against a fake GPU and fake systemctl. No real subprocess, network, sysfs or polkit access.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/helix-environment"
spec = importlib.util.spec_from_file_location("helix_environment", ROOT / "scripts/helix-environment.py")
he = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = he
spec.loader.exec_module(he)

UUID = "GPU-00000000-test-fixture-0000"  # a fake; real UUIDs never appear in state, samples or fixtures


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def snap_of(raw: dict, deadline: float = 2.0) -> dict:
    return he.build_snapshot(he.FixtureSource(raw), deadline)


def never(args):
    raise AssertionError(f"executed {args}")


class FakeGPU:
    """nvidia-smi readback and systemctl start for one card. Records every call."""

    def __init__(self, limit=360.0, uuid=UUID, count=1, takes_effect=True, start_error=None, readback_error=False,
                 start_delay=0.0, uuid_after=None):
        self.limit, self.uuid, self.count = limit, uuid, count
        self.uuid_after = uuid_after  # a different card answers after the start (GPU reset/reorder)
        self.takes_effect, self.start_error, self.readback_error = takes_effect, start_error, readback_error
        self.start_delay = start_delay
        self.started = False
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(list(args))
        assert "-pl" not in args, "the adapter must never set limits itself"
        if args == he.DEVICE_QUERY:
            if self.readback_error and self.started:
                raise RuntimeError("nvidia-smi: driver not responding")
            uuid = self.uuid_after if (self.started and self.uuid_after) else self.uuid
            return f"{self.limit:.2f}, {self.limit:.2f}, {uuid}, {self.count}"
        if args[:3] == ["systemctl", "start", "--no-ask-password"]:
            time.sleep(self.start_delay)
            self.started = True
            inst = args[3].split("@")[1].split(".")[0]
            if self.takes_effect:
                self.limit = 360.0 if inst == "default" else float(inst)
            if self.start_error:
                raise self.start_error
            return ""
        raise AssertionError(args)

    def starts(self):
        return [c for c in self.calls if c[:2] == ["systemctl", "start"]]


gpu_raw = load("gpu-bound-play")
snap = snap_of(gpu_raw)


def paths(tmp: str):
    base = pathlib.Path(tmp)
    return base / "knob.json", base / "journal.jsonl"


def outcomes(log: pathlib.Path) -> list[str]:
    return [json.loads(line)["outcome"] for line in log.read_text().splitlines()]


# --- dry run executes nothing and writes nothing; the command is exactly the reviewed unit
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    r = he.knob_set(snap, "quiet", None, False, None, runner=never, state_path=state, journal_path=log)
    assert r["command"] == ["systemctl", "start", "--no-ask-password", "helix-gpu-power-limit@300.service"], r
    assert not r["applied"] and not any(pathlib.Path(tmp).iterdir())

# --- apply, manual, restore, stock: prior state persisted, readback verified, journal pending -> outcome
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    gpu = FakeGPU()
    r = he.knob_set(snap, "quiet", None, True, 3600, runner=gpu, state_path=state, journal_path=log, now=1000.0)
    assert r["applied"] and r["verified"] and r["outcome"] == "verified" and r["readback_w"] == [300.0, 300.0], r
    assert gpu.starts() == [["systemctl", "start", "--no-ask-password", "helix-gpu-power-limit@300.service"]]
    k = he.load_knob(state)
    assert k["previous_w"] == 360.0 and k["mode"] == "quiet" and k["override_until"] == 4600.0 and "pending" not in k
    assert k["device_id"] == he.device_id(UUID) and UUID not in state.read_text() and UUID not in log.read_text()
    assert outcomes(log) == ["pending", "verified"]
    r = he.knob_set(snap, "manual", 275, True, None, runner=gpu, state_path=state, journal_path=log)
    assert r["verified"] and he.load_knob(state)["previous_w"] == 360.0  # prior owner state kept
    r = he.knob_set(snap, "restore", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert gpu.starts()[-1][-1] == "helix-gpu-power-limit@360.service" and r["verified"]
    assert he.load_knob(state)["previous_w"] is None
    r = he.knob_set(snap, "stock", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert gpu.starts()[-1][-1] == "helix-gpu-power-limit@default.service" and r["verified"]
    assert len(outcomes(log)) == 8

# --- readback mismatch is recorded, never reported as success
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(takes_effect=False), state_path=state, journal_path=log)
    assert r["applied"] and not r["verified"] and r["outcome"] == "readback mismatch"
    assert outcomes(log)[-1] == "readback mismatch"

# --- readback failure after start: unverified, no crash, prior state and pending intent survive
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(readback_error=True), state_path=state, journal_path=log)
    assert r["applied"] and not r["verified"] and r["outcome"].startswith("unverified"), r
    k = he.load_knob(state)
    assert k["previous_w"] == 360.0 and k["pending"]["target_w"] == 300 and k["applied_w"] is None
    # the next command reconciles: the card is at 300, so the knob is in effect and Restore works
    gpu = FakeGPU(limit=300.0)
    r = he.knob_set(snap, "restore", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert r["verified"] and gpu.starts()[-1][-1] == "helix-gpu-power-limit@360.service", r

# --- systemctl timeout: outcome unknown, state persisted BEFORE the start, Restore still possible
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    timeout = subprocess.TimeoutExpired(["systemctl"], he.SYSTEMCTL_TIMEOUT_S)
    gpu = FakeGPU(start_error=timeout)  # the change happened, but systemctl never answered
    r = he.knob_set(snap, "quiet", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert r["outcome"] == "unknown" and "knob status" in r["error"] and not r["applied"], r
    k = he.load_knob(state)
    assert k["previous_w"] == 360.0 and k["pending"]["target_w"] == 300
    assert outcomes(log) == ["pending", "unknown: systemctl timed out; run `helix-environment knob status`"]
    assert "OUTCOME UNKNOWN" in he.render_knob(snap, k, he.decide(snap, "quiet", None, 0))
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=300.0), state_path=state, journal_path=log)
    assert r["verified"] and r["readback_w"] == [360.0, 360.0], r
    # a timed-out start that did NOT take effect: the pending marker is dropped and nothing needs restoring
    state.unlink()
    he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(start_error=timeout, takes_effect=False),
                state_path=state, journal_path=log)
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(), state_path=state, journal_path=log)
    assert "not in effect" in r["plan"]["refused"], r  # the card is still at its previous 360 W
    assert "pending" not in he.load_knob(state)

# --- systemctl refusal (e.g. polkit): failed, pending cleared, previous kept
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    gpu = FakeGPU(start_error=RuntimeError("systemctl exited 1: Access denied"), takes_effect=False)
    r = he.knob_set(snap, "quiet", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert r["outcome"] == "failed" and not r["applied"]
    k = he.load_knob(state)
    assert "pending" not in k and k["previous_w"] == 360.0 and outcomes(log)[-1].startswith("failed")

# --- the pre-start read fails: refused, nothing written, nothing started
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)

    def broken(args):
        raise RuntimeError("nvidia-smi missing")
    r = he.knob_set(snap, "quiet", None, True, None, runner=broken, state_path=state, journal_path=log)
    assert "nothing was changed" in r["plan"]["refused"] and not state.exists() and not log.exists()

# --- re-capture: the knob's change is gone (reboot or external setter), so the current limit is the new previous
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    he.save_knob({"schema": he.KNOB_SCHEMA, "mode": "quiet", "requested_w": 300, "applied_w": 300.0,
                  "previous_w": 360.0, "device_id": he.device_id(UUID)}, state)
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=330.0), state_path=state, journal_path=log)
    assert "not in effect" in r["plan"]["refused"], r  # Restore never moves away from the owner's current state
    gpu = FakeGPU(limit=330.0)
    r = he.knob_set(snap, "manual", 275, True, None, runner=gpu, state_path=state, journal_path=log)
    assert r["verified"] and he.load_knob(state)["previous_w"] == 330.0
    r = he.knob_set(snap, "restore", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert gpu.starts()[-1][-1] == "helix-gpu-power-limit@330.service" and r["verified"]

# --- device binding: exactly one GPU, the same GPU, and no unbound records
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(count=2), state_path=state, journal_path=log)
    assert "exactly one NVIDIA GPU" in r["plan"]["refused"]
    he.save_knob({"schema": he.KNOB_SCHEMA, "applied_w": 300.0, "previous_w": 360.0,
                  "device_id": he.device_id("GPU-another-card")}, state)
    gpu = FakeGPU(limit=300.0)
    r = he.knob_set(snap, "restore", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert "different GPU" in r["plan"]["refused"] and not gpu.starts()
    he.save_knob({"schema": he.KNOB_SCHEMA, "applied_w": 300.0, "previous_w": 360.0, "device": "NVIDIA GeForce RTX 5080"}, state)
    r = he.knob_set(snap, "restore", None, True, None, runner=gpu, state_path=state, journal_path=log)
    assert "no device binding" in r["plan"]["refused"] and not gpu.starts()
    assert he.knob_forget(state)["forgotten"] and he.load_knob(state) == {"schema": he.KNOB_SCHEMA}
    other = copy.deepcopy(snap)
    other["gpu"]["name"] = "NVIDIA GeForce RTX 4090"
    assert "not the designated" in he.knob_set(other, "quiet", None, True, None, runner=never, state_path=state)["plan"]["refused"]
    he.save_knob({"schema": he.KNOB_SCHEMA, "previous_w": 400.0, "device_id": he.device_id(UUID)}, state)
    plan = he.plan_knob(snap, "restore", None, he.load_knob(state))
    assert plan["instance"] == "default" and plan["target_w"] == 360.0, plan

# --- concurrent writers: the flock serialises them; a held lock refuses rather than racing
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    with he.knob_lock(state.with_name("knob.lock")):
        r = he.knob_set(snap, "quiet", None, True, None, runner=never, state_path=state, journal_path=log, lock_wait=0.2)
    assert r["outcome"] == "busy" and not state.exists(), r
    gpu = FakeGPU(start_delay=0.1)
    results = []
    threads = [threading.Thread(target=lambda m=m: results.append(
        he.knob_set(snap, m, 275 if m == "manual" else None, True, None, runner=gpu, state_path=state, journal_path=log)))
        for m in ("quiet", "manual")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 2 and all(x.get("verified") for x in results), results
    assert len(outcomes(log)) == 4 and he.load_knob(state)["previous_w"] == 360.0  # journal and state intact
    assert not [p for p in pathlib.Path(tmp).iterdir() if p.name.startswith(".")]  # no stray temp files

# --- refusals and --expires validation
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    for mode, watts in (("adaptive", None), ("target-fps", None), ("manual", None), ("manual", 345), ("restore", None)):
        assert "refused" in he.knob_set(snap, mode, watts, True, None, runner=never, state_path=state)["plan"], mode
    for bad in (0, -60, float("inf"), float("nan")):
        assert "--expires" in he.knob_set(snap, "quiet", None, True, bad, runner=never, state_path=state)["plan"]["refused"]
    no_gpu = snap_of(load("missing-everything"))
    assert "refused" in he.knob_set(no_gpu, "quiet", None, True, None, runner=never, state_path=state)["plan"]
    he.save_knob({"schema": he.KNOB_SCHEMA, "mode": "quiet"}, state)
    assert he.knob_release(state)["released"] and he.load_knob(state)["mode"] == "released"

# --- a stale knob record shows as not in effect
raw = copy.deepcopy(gpu_raw)
raw["knob"] = {"schema": he.KNOB_SCHEMA, "mode": "quiet", "applied_w": 300.0, "requested_w": 300, "previous_w": 360.0}
s2 = snap_of(raw)
assert s2["knob"]["in_effect"] is False and s2["control_owner"]["gpu_power_limit"] == "driver default (stock)"
assert "NOT IN EFFECT" in he.render_knob(s2, raw["knob"], he.decide(s2, "quiet", None, 0))

# --- main() wiring: no implicit apply; exit codes; never touches the real system
with tempfile.TemporaryDirectory() as tmp:
    state, _ = paths(tmp)

    def run(argv, runner):
        out = io.StringIO()
        with patch.object(he, "KNOB_STATE", state), patch.object(he, "_default_runner", runner), \
                patch.object(he, "_live_source", lambda: he.FixtureSource(gpu_raw)), redirect_stdout(out):
            return he.main(argv), out.getvalue()

    code, out = run(["knob", "set", "quiet"], never)
    assert code == 0 and '"applied": false' in out and not state.exists(), out
    assert run(["knob", "set", "adaptive", "--apply"], never)[0] == 1
    assert run(["knob", "set", "quiet", "--apply", "--expires", "0"], never)[0] == 1
    assert run(["knob", "set", "quiet", "--apply"], FakeGPU(takes_effect=False))[0] == 3  # applied, not verified
    state.unlink()
    assert run(["knob", "set", "quiet", "--apply"], FakeGPU())[0] == 0
    assert run(["knob", "status", "--json"], never)[0] == 0

# --- boot binding: the limit is volatile, so a record from another boot is never in effect
# Scenario: an external 300 W, then Manual 360 W, then a reboot to the 360 W default. Without the boot id the
# record (applied 360 == current 360) would look in effect and Restore would wrongly set 300 W.
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    gpu = FakeGPU(limit=300.0)
    r = he.knob_set(snap, "manual", 360, True, None, runner=gpu, state_path=state, journal_path=log, boot_id="boot-A")
    assert r["verified"] and he.load_knob(state)["previous_w"] == 300.0 and he.load_knob(state)["boot_id"] == "boot-A"
    rebooted = FakeGPU(limit=360.0)  # reboot restored the default
    r = he.knob_set(snap, "restore", None, True, None, runner=rebooted, state_path=state, journal_path=log, boot_id="boot-B")
    assert "not in effect" in r["plan"]["refused"] and not rebooted.starts(), r
    # same boot: Restore does return to 300
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=360.0), state_path=state, journal_path=log,
                    boot_id="boot-A")
    assert r["verified"] and r["readback_w"] == [300.0, 300.0], r
    # after a reboot the next change re-captures the current limit as the previous state
    he.knob_set(snap, "manual", 360, True, None, runner=FakeGPU(limit=300.0), state_path=state, journal_path=log, boot_id="boot-A")
    r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(limit=360.0), state_path=state, journal_path=log, boot_id="boot-C")
    k = he.load_knob(state)
    assert r["verified"] and k["previous_w"] == 360.0 and k["boot_id"] == "boot-C"
    # a pending marker from another boot is never reconciled as having taken effect
    he.save_knob({"schema": he.KNOB_SCHEMA, "previous_w": 360.0, "device_id": he.device_id(UUID), "boot_id": "boot-C",
                  "pending": {"target_w": 300, "boot_id": "boot-C"}}, state)
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=300.0), state_path=state, journal_path=log, boot_id="boot-D")
    assert "not in effect" in r["plan"]["refused"], r
    # no readable boot id: refuse rather than guess
    with patch.object(he, "read_boot_id", lambda: None):
        r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(), state_path=state, journal_path=log)
    assert "boot id" in r["plan"]["refused"], r
    # the snapshot view agrees
    raw = copy.deepcopy(gpu_raw)
    raw["knob"] = {"schema": he.KNOB_SCHEMA, "mode": "manual", "applied_w": 360.0, "requested_w": 360, "boot_id": "boot-A"}
    raw["boot_id"] = "boot-B"
    s3 = snap_of(raw)
    assert s3["knob"]["in_effect"] is False and s3["control_owner"]["gpu_power_limit"] == "driver default (stock)"
    assert "NOT IN EFFECT" in he.render_knob(s3, raw["knob"], he.decide(s3, "manual", None, 0))
    raw["boot_id"] = "boot-A"
    assert snap_of(raw)["knob"]["in_effect"] is True

# --- M24: a Restore that is not verified keeps previous_w
for failing in (dict(takes_effect=False), dict(readback_error=True)):
    with tempfile.TemporaryDirectory() as tmp:
        state, log = paths(tmp)
        he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(), state_path=state, journal_path=log, boot_id="b")
        r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=300.0, **failing), state_path=state,
                        journal_path=log, boot_id="b")
        assert r["applied"] and not r["verified"], (failing, r)
        assert he.load_knob(state)["previous_w"] == 360.0, failing

# --- M14: a different card answering the readback is never verified
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    r = he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(uuid_after="GPU-other-card"), state_path=state,
                    journal_path=log, boot_id="b")
    assert r["applied"] and not r["verified"] and r["outcome"] == "readback mismatch", r

# --- unit contract: find any definition of the actuation unit anywhere in the tree, not at one guessed path
OWN = {"scripts/helix-environment.py", "tests/test-helix-environment-knob.py", "tests/test-helix-environment.py",
       "docs/environment-governor.md", "plasmoids/org.alienrobot.helixknob/README.md",
       "plasmoids/org.alienrobot.helixknob/contents/ui/main.qml"}
definitions = []
for f in ROOT.rglob("*"):
    rel = f.relative_to(ROOT).as_posix()
    if not f.is_file() or rel.startswith((".git/", "vendor/")) or rel in OWN or f.stat().st_size > 2_000_000:
        continue
    try:
        text = f.read_text()
    except (UnicodeDecodeError, OSError):
        continue
    if "helix-gpu-power-limit@" in text and f.suffix in (".nix", ".rules", ".service", ".js", ".conf", ".pkla"):
        definitions.append((rel, text))
if definitions:
    unit_text = "\n".join(t for _, t in definitions)
    # Outside tests, only the unit's own module may name it: no host override, concrete @NNN unit or drop-in.
    outside = [r for r, _ in definitions if not r.startswith("tests/")]
    assert len(outside) == 1 and re.search(r"systemd\.services\.\"helix-gpu-power-limit@\"\s*=\s*\{",
                                           dict(definitions)[outside[0]]), \
        f"only the unit's own module may name it outside tests: {outside}"
    # Service checks: only the file(s) that define the template unit itself (an attribute set), not invariants
    # that compare against it.
    svc = "\n".join(t for _, t in definitions if re.search(r"systemd\.services\.\"helix-gpu-power-limit@\"\s*=\s*\{", t))
    assert svc, "the template unit systemd.services.\"helix-gpu-power-limit@\" must be defined somewhere"
    assert not re.search(r"RemainAfterExit\s*=\s*(true|\"?yes\"?)", svc), \
        "RemainAfterExit=yes makes `systemctl start` a no-op on a still-active instance"
    assert re.search(r"Type\s*=\s*\"oneshot\"", svc), "the unit must be a oneshot"
    assert re.search(r"ExecStart\s*=\s*\"[^\"\n]*%[iI]", svc), "ExecStart must take its watts from the instance name (%i)"
    assert re.search(r"(?:nvidia-smi|nvidiaSmi)\S*\s+-i\s+0\s+-pl\b", svc), "the unit must set the limit on device 0 only"
    # The unit's range must be the knob's range (UNIT_MIN_W/UNIT_MAX_W), and nothing may override it.
    for opt, want in (("minWatts", he.UNIT_MIN_W), ("maxWatts", he.UNIT_MAX_W)):
        m = re.search(opt + r"\s*=\s*lib\.mkOption\s*\{[^}]*?default\s*=\s*(\d+)\s*;", svc, re.S)
        assert m and int(m.group(1)) == want, f"{opt} default must equal the knob's {want} W"
    # Every assignment of minWatts/maxWatts outside tests/vendor must be the option declaration itself, so no
    # mkForce, mkMerge, nested set or comment-dodging override can widen the range the owner may set.
    for f in ROOT.rglob("*.nix"):
        rel = f.relative_to(ROOT).as_posix()
        if rel.startswith((".git/", "vendor/", "tests/")):
            continue
        for m in re.finditer(r"\b(minWatts|maxWatts)\s*=(?!=)\s*(\S+)", f.read_text(errors="replace")):
            assert m.group(2) == "lib.mkOption", f"{rel} sets {m.group(1)} = {m.group(2)}: the power-limit range is fixed"
    # The script's own refusal must be live code, directly before the only nvidia-smi -pl call.
    flat = " ".join(svc.split())
    assert ('[0-9][0-9][0-9]) ;; *) echo "helix-gpu-power-limit: \'$arg\' is not a three-digit number of watts or '
            '\'default\'" >&2 exit 2 ;; esac if ! { [ "$want" -ge ${toString cfg.minWatts} ] && [ "$want" -le '
            '${toString cfg.maxWatts} ]; }; then echo "helix-gpu-power-limit: $want W is outside ${toString cfg.minWatts}-'
            '${toString cfg.maxWatts} W" >&2 exit 2 fi ${nvidiaSmi} -i 0 -pl "$want"') in flat, \
        "the unit's script must itself refuse watts outside minWatts..maxWatts, right before nvidia-smi -pl"
    # ...and the unit runs only that script: one -pl call in the whole definition, no other Exec* hook.
    assert len(re.findall(r"\s(?:-pl\b|--power-limit\b)", svc)) == 1, "exactly one nvidia-smi -pl / --power-limit call"
    sc = re.search(r"serviceConfig = \{(.*?)\};", flat)
    assert sc and 'ExecStart = "${setLimit}/bin/helix-gpu-power-limit-set %i";' in sc.group(1), \
        "ExecStart must be the range-checking script"
    assert not re.search(r"\bExec(StartPre|StartPost|Stop|StopPost|Reload|Condition)\b", sc.group(1)), \
        "no other Exec* commands"
    # Polkit: exactly one rule names the unit, and it is exactly the reviewed rule (whitespace-insensitive), so a
    # broader grant (another verb, YES outside the checks, no user or action check, unanchored match) fails.
    # Any intentional change to the rule must be re-reviewed and updated here.
    rules = [" ".join(m.group(0).split()) for m in re.finditer(r"polkit\.addRule\(.*?\n\s*\}\);", unit_text, re.S)
             if "helix-gpu-power-limit@" in m.group(0)]
    POLKIT_RULE = ('polkit.addRule(function(action, subject) { if (action.id == "org.freedesktop.systemd1.manage-units"'
                   ' && subject.user == "${helix.user}") { var unit = action.lookup("unit"); var verb ='
                   ' action.lookup("verb"); if (unit && /^helix-gpu-power-limit@(default|[0-9]{3})\\.service$/'
                   '.test(unit) && verb == "start") { return polkit.Result.YES; } } });')
    # Out of scope by design: an unrelated addRule that grants a user everything without naming this unit is a
    # tree-wide polkit policy question, not part of this contract.
    assert rules == [POLKIT_RULE], "the polkit rule for the unit differs from the reviewed start-only rule"
    assert he.ACTUATION_CONTRACT == {"status": "verified", "type": "oneshot", "remain_after_exit": False,
                                     "verb": "start"}
    print("helix-environment knob: actuation unit found in", ", ".join(r for r, _ in definitions), "- contract checked")
else:
    raise AssertionError("the actuation unit helix-gpu-power-limit@ (#282) is no longer in the tree, but"
                         " ACTUATION_CONTRACT says verified")

# --- the KDE prototype can never apply, and does not poll a full snapshot every 5 s while collapsed
qml = (ROOT / "plasmoids/org.alienrobot.helixknob/contents/ui/main.qml").read_text()
assert "--apply" not in qml
# M20: the preview builds exactly this command, and it is the only `knob set` in the code (comments excluded)
code = "\n".join(line.split("//", 1)[0] for line in qml.splitlines())
assert '"helix-environment knob set " + mode + " --json"' in code
assert code.count("knob set") == 1, code.count("knob set")
assert re.search(r"interval:\s*root\.expanded\s*\?\s*5000\s*:\s*60000", qml), "poll fast only while expanded"
# it shows the governor's live policy and points at `knob recover` (never runs it) when an action is pending
assert "root.status.decision.live" in code and "root.knob.pending" in code
assert "knob recover" in qml and len(re.findall(r"\bconnectSource\(", code)) == 2  # status and the dry-run preview only

# --- the knob is in the Helix panel (shipped and placed), and that still enables nothing
plasmoids_nix = (ROOT / "desktop/plasmoids.nix").read_text()
assert re.search(r"for id in [^;]*\borg\.alienrobot\.helixknob\b[^;]*; do", plasmoids_nix), "plasmoids.nix ships the knob"
for forbidden in ("helix-gpu-power-limit", "polkit", "systemd", "wantedBy", "--apply"):
    assert forbidden not in plasmoids_nix, forbidden
assert "org.alienrobot.helixknob" in (ROOT / "scripts/checks/desktop.sh").read_text()
assert "org.alienrobot.helixknob" in (ROOT / "scripts/plasmoids-adopt-system.sh").read_text()
panel_src = (ROOT / "scripts/panel-consolidate.py").read_text()
assert 'KNOB = "org.alienrobot.helixknob"' in panel_src and "--apply" not in panel_src
assert "helix-gpu-power-limit" not in panel_src
# Activation stays attended: nothing in the tree may START the unit or apply a limit on its own. Forbidden anywhere
# outside tests: a systemctl start/enable/restart of the unit, a unit or timer that wants or schedules it. The one
# owner-run path is the knob's own `--apply` adapter (scripts/helix-environment.py), so it is exempt. The unit's
# module may declare its mkEnableOption; turning the option on is allowed only in configuration.nix (#282's
# owner-approved enable, which installs the unit and polkit rule but starts nothing).
STARTERS = re.compile(
    r"systemctl\b[^\n]*\b(start|enable|restart|try-restart|reload-or-restart|reenable)\b[^\n]*helix-gpu-power-limit"
    r"|(wantedBy|wants|requiredBy|requires|bindsTo|partOf|upholds)\b[^\n]*helix-gpu-power-limit"
    r"|helix-gpu-power-limit[^\n]*\b(wantedBy|requiredBy|startAt|OnCalendar|OnBootSec|OnActiveSec|OnUnitActiveSec)\b"
    r"|systemd\.timers[^\n]*helix-gpu-power-limit", re.I)
ENABLES = re.compile(r"gpuPowerLimit(\.enable\s*=|\s*=\s*\{[^}]*\benable\s*=)\s*[^;]*\btrue\b", re.I | re.S)
START_EXEMPT = {"scripts/helix-environment.py"}
for f in ROOT.rglob("*"):
    rel = f.relative_to(ROOT).as_posix()
    if not f.is_file() or rel.startswith((".git/", "vendor/", "tests/")) or f.suffix not in (
            ".nix", ".sh", ".py", ".qml", ".js", ".service", ".timer", ".rules", ".conf"):
        continue
    text = f.read_text(errors="replace")
    if rel not in START_EXEMPT:
        hit = STARTERS.search(text)
        assert not hit, f"{rel} starts or schedules the actuation unit: {hit.group(0)[:120]}"
    if f.suffix == ".nix":
        for m in ENABLES.finditer(text):
            assert rel == "configuration.nix" and " ".join(m.group(0).split()) == "gpuPowerLimit.enable = true", \
                f"{rel} turns helix.gpuPowerLimit on: only configuration.nix may, with the plain option line"
    if rel == "services/gpu-power-limit.nix":  # #282's unit module: a template started only by the owner via polkit
        assert not re.search(r"\b(wantedBy|startAt|timers)\b", text), "the unit module must not start or schedule the unit"
# the scope check catches what it should, and lets the reviewed lines through
for bad in ('systemctl start helix-gpu-power-limit@300.service', 'wantedBy = [ "helix-gpu-power-limit@300.service" ];',
            'systemd.timers.x.unitConfig.Unit = "helix-gpu-power-limit@300.service";',
            'SYSTEMCTL Enable helix-gpu-power-limit@default'):
    assert STARTERS.search(bad), bad
for fine in ('enable = lib.mkEnableOption "owner-settable NVIDIA power limit (helix-gpu-power-limit@<watts>.service)";',
             'polkit.addRule(function(action, subject) { if (/^helix-gpu-power-limit@/.test(unit) && verb == "start")'):
    assert not STARTERS.search(fine), fine
assert ENABLES.search("helix.gpuPowerLimit.enable = lib.mkForce true;") and ENABLES.search("gpuPowerLimit = { enable = true; };")

# --- RECOVERY after an interrupted operation: `knob recover` is state only and resolves the pending marker
BOOT = "boot-a"


class Interrupted(FakeGPU):
    """systemctl start takes effect, then the knob process is interrupted before its readback (Ctrl-C or kill)."""

    def __call__(self, args):
        out = super().__call__(args)
        if args[:2] == ["systemctl", "start"]:
            raise KeyboardInterrupt
        return out


def read_only(gpu: FakeGPU):
    def runner(args):
        assert args == he.DEVICE_QUERY, f"recover may only read the GPU, ran {args}"
        return gpu(args)
    return runner


def interrupted_quiet(tmp: str, takes_effect: bool = True):
    state, log = paths(tmp)
    gpu = Interrupted(takes_effect=takes_effect)
    try:
        he.knob_set(snap, "quiet", None, True, 3600, runner=gpu, state_path=state, journal_path=log, now=1000.0,
                    boot_id=BOOT)
        raise AssertionError("expected the interruption to propagate")
    except KeyboardInterrupt:
        pass
    knob = he.load_knob(state)
    assert knob["pending"]["target_w"] == 300 and knob["previous_w"] == 360.0, knob  # persisted before acting
    assert knob["pending"]["override_until"] == 4600.0
    return state, log, gpu


# the start took effect: recover records it as applied, with the override the owner asked for
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    r = he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    knob = he.load_knob(state)
    assert r["recovered"] and "took effect (300 W)" in r["actions"][0], r
    assert "pending" not in knob and knob["applied_w"] == 300.0 and knob["mode"] == "quiet", knob
    assert knob["override_until"] == 4600.0 and knob["previous_w"] == 360.0
    assert he.knob_in_effect(knob, 300.0, BOOT)
    assert outcomes(log)[-1].startswith("reconciled: the interrupted quiet action took effect"), outcomes(log)
    assert any("knob set restore --apply" in a for a in r["advice"]), r
    assert len(gpu.starts()) == 1  # recover started nothing
    # and Restore then works from the recovered record
    r = he.knob_set(snap, "restore", None, True, None, runner=FakeGPU(limit=300.0), state_path=state, journal_path=log,
                    now=1020.0, boot_id=BOOT)
    assert r["outcome"] == "verified" and r["readback_w"] == [360.0, 360.0], r

# the start did not take effect: the marker is dropped and nothing claims the knob is in effect
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp, takes_effect=False)
    # within the grace period the systemd job may still land: kept, not declared failed
    r = he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    assert not r["recovered"] and "may still be running" in r["error"] and "pending" in he.load_knob(state), r
    r = he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1000.0 + he.PENDING_GRACE_S + 1,
                        boot_id=BOOT)
    knob = he.load_knob(state)
    assert "did not take effect" in r["actions"][0] and "pending" not in knob and knob.get("applied_w") is None, r

# an unreadable limit on readback keeps the marker
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)

    def na(args):
        assert args == he.DEVICE_QUERY
        return f"[N/A], [N/A], {UUID}, 1"

    r = he.knob_recover(runner=na, state_path=state, journal_path=log, now=5000.0, boot_id=BOOT)
    assert not r["recovered"] and "unreadable" in r["error"] and "pending" in he.load_knob(state), r

# released after the interruption: the action that took effect stays released (no re-armed override)
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    he.knob_release(state_path=state)
    he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    knob = he.load_knob(state)
    assert knob["mode"] == "released" and knob["override_until"] == 0 and knob["applied_w"] == 300.0, knob

# released BEFORE a new interrupted action: the new action's override is kept
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(), state_path=state, journal_path=log, now=500.0,
                boot_id=BOOT)
    with patch.object(he.time, "time", lambda: 600.0):
        he.knob_release(state_path=state)
    gpu = Interrupted(limit=300.0)
    try:
        he.knob_set(snap, "manual", 275, True, 3600, runner=gpu, state_path=state, journal_path=log, now=1000.0,
                    boot_id=BOOT)
    except KeyboardInterrupt:
        pass
    he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    knob = he.load_knob(state)
    assert knob["mode"] == "manual" and knob["override_until"] == 4600.0 and knob["applied_w"] == 275.0, knob

# an older marker without an expiry is treated as expired, never as an override that lasts forever
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    knob = he.load_knob(state)
    del knob["pending"]["override_until"]
    he.save_knob(knob, state)
    he.knob_recover(runner=read_only(gpu), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    assert he.load_knob(state)["override_until"] == 0

# a pending action from an earlier boot: the reboot reset the limit; dropped, never treated as applied
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    rebooted = FakeGPU(limit=300.0)  # even if the watts happen to match after the reboot
    r = he.knob_recover(runner=read_only(rebooted), state_path=state, journal_path=log, now=9000.0, boot_id="boot-b")
    knob = he.load_knob(state)
    assert "earlier boot" in r["actions"][0] and "pending" not in knob and knob.get("applied_w") is None, r

# a record whose change a reboot undid: advice only, nothing to undo
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    he.knob_set(snap, "quiet", None, True, None, runner=FakeGPU(), state_path=state, journal_path=log, now=1000.0,
                boot_id=BOOT)
    before = state.read_text()
    r = he.knob_recover(runner=read_only(FakeGPU(limit=360.0)), state_path=state, journal_path=log, now=9000.0,
                        boot_id="boot-b")
    assert r["actions"] == ["nothing to reconcile"] and "no longer in effect" in r["advice"][0], r
    assert state.read_text() == before  # nothing rewritten

# an expired override is reported, and the limit is left alone
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    he.knob_set(snap, "quiet", None, True, 60, runner=FakeGPU(), state_path=state, journal_path=log, now=1000.0,
                boot_id=BOOT)
    r = he.knob_recover(runner=read_only(FakeGPU(limit=300.0)), state_path=state, journal_path=log, now=2000.0,
                        boot_id=BOOT)
    assert any("override expired" in a for a in r["advice"]), r

# a record bound to another card is never reconciled against this one
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    other = FakeGPU(limit=300.0, uuid="GPU-11111111-other-card-1111")
    r = he.knob_recover(runner=read_only(other), state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    assert not r["recovered"] and "different GPU" in r["advice"][0] and "pending" in he.load_knob(state), r

# a failed readback reconciles nothing
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)

    def broken(args):
        raise RuntimeError("nvidia-smi: driver not responding")

    r = he.knob_recover(runner=broken, state_path=state, journal_path=log, now=1010.0, boot_id=BOOT)
    assert not r["recovered"] and "nothing was reconciled" in r["error"] and "pending" in he.load_knob(state), r

# interrupted-write leftovers: our own temporary files go; an unreadable record is moved aside, never deleted
with tempfile.TemporaryDirectory() as tmp:
    state, log = paths(tmp)
    (pathlib.Path(tmp) / ".knob.json.abc123").write_text("{half")
    (pathlib.Path(tmp) / ".journal.jsonl.def456").write_text("x")
    (pathlib.Path(tmp) / "someone-elses.txt").write_text("keep")
    state.write_text('{"schema": "helix-environment.knob/v1", "previous_w": 3')  # truncated
    r = he.knob_recover(runner=never, state_path=state, journal_path=log, now=1234.0, boot_id=BOOT)
    names = sorted(x.name for x in pathlib.Path(tmp).iterdir())
    assert names == ["knob.json.unreadable-1234", "knob.lock", "someone-elses.txt"], names
    assert len([a for a in r["actions"] if "temporary file" in a]) == 2 and "moved aside" in r["actions"][-1], r

# never touched: no state directory means nothing is created, not even the lock
with tempfile.TemporaryDirectory() as tmp:
    missing = pathlib.Path(tmp) / "absent" / "knob.json"
    r = he.knob_recover(runner=never, state_path=missing, now=1.0, boot_id=BOOT)
    assert r["recovered"] and r["writes"] == "none" and not (pathlib.Path(tmp) / "absent").exists(), r

# main() wiring: `knob recover` exits 0 when recovered, 1 when not, and starts nothing
with tempfile.TemporaryDirectory() as tmp:
    state, log, gpu = interrupted_quiet(tmp)
    with patch.object(he, "KNOB_STATE", state), patch.object(he, "_default_runner", read_only(gpu)), \
            patch.object(he, "read_boot_id", lambda: BOOT):
        out = io.StringIO()
        with redirect_stdout(out):
            assert he.main(["knob", "recover"]) == 0
        assert json.loads(out.getvalue())["recovered"]
    with patch.object(he, "KNOB_STATE", state), patch.object(he, "_default_runner", read_only(FakeGPU(uuid="GPU-x"))), \
            patch.object(he, "read_boot_id", lambda: BOOT):
        with redirect_stdout(io.StringIO()):
            assert he.main(["knob", "recover"]) == 1

print("helix-environment knob: all offline tests passed")
