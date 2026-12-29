#!/usr/bin/env python3
"""Offline tests for scripts/helix-environment.py (hamLife #831 first build ticket).

Never touches Helix: every input is a fixture under tests/fixtures/helix-environment, and the
actuation adapter runs against a fake command runner. No subprocess, network or sysfs access.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import threading
import time
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/helix-environment"
spec = importlib.util.spec_from_file_location("helix_environment", ROOT / "scripts/helix-environment.py")
he = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = he
spec.loader.exec_module(he)


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def snap_of(raw: dict, deadline: float = 2.0) -> dict:
    return he.build_snapshot(he.FixtureSource(raw), deadline)


def decide(raw: dict, profile: str = "adaptive", history: dict | None = None) -> dict:
    return he.decide(snap_of(raw), profile, history, he.FixtureSource(raw).now())


def is_reduction(decision: dict) -> bool:
    p = decision["proposal"]
    return bool(p) and p["variable"] == "gpu.power_limit_w" and p["to"] < p["from"]


SCENARIOS = ("idle", "gpu-bound-play", "cpu-heavy-build", "mixed-load", "missing-meter", "stale-sensors",
             "coolercontrol-disconnected", "missing-everything")

# --- every scenario yields a versioned, serialisable snapshot and a renderable decision
for name in SCENARIOS:
    raw = load(name)
    snap = snap_of(raw)
    assert snap["schema"] == "helix-environment.snapshot/v1", name
    assert snap["origin"] == "fixture" and snap["fixture"] == name, name
    json.dumps(snap)
    for profile in he.PROFILES:
        d = he.decide(snap, profile, None, he.FixtureSource(raw).now())
        assert d["schema"] == "helix-environment.decision/v1" and d["writes"] == "none (shadow)", (name, profile)
        assert d["proposal"] is None or set(d["proposal"]) >= {"variable", "from", "to"}, d
        if d["proposal"]:
            assert d["proposal"]["variable"] == "gpu.power_limit_w"  # one variable only
            assert d["proposal"]["to"] in he.CAPS or profile in ("stock", "restore"), d
        he.render_decision(d)
    text = he.render_snapshot(snap)
    assert "wall UNAVAILABLE" in text, text  # wall power is never inferred
    assert snap["power"]["wall_w"]["value"] is None
    assert snap["power"]["cpu_package_w"]["status"] == "unavailable"

# --- idle: honest, no change
d = decide(load("idle"))
assert d["proposal"] is None and d["headline"] == "Helix idle. GPU below its cap. Leaving GPU alone.", d["headline"]
idle = snap_of(load("idle"))
assert idle["control_owner"]["gpu_power_limit"] == "driver default (stock)"
fans = {f["channel"]: f for f in idle["fans"]}
assert fans["nct6798/fan1"]["owner"] == "CoolerControl (commissioned profile)"
assert "role not identified" in fans["nct6798/fan1"]["identity"]  # never claims an unidentified role
assert fans["nct6798/fan5"]["owner"] == "board firmware" and "excluded" in fans["nct6798/fan5"]["identity"]
assert fans["gpu/onboard"]["rpm"]["status"] == "unsupported"
assert idle["power"]["coverage"] == "GPU board only"

# --- the #831 example explanation
d = decide(load("cpu-heavy-build"))
assert d["headline"] == "CPU build warming the case. GPU below its cap. Leaving GPU alone.", d["headline"]
assert d["proposal"] is None and d["workload"] == "cpu-heavy"

# --- ACCEPTANCE: a CPU-bound trace never recommends an (ineffective) GPU cap reduction
trace = load("trace-cpu-build")["samples"]
assert len(trace) >= 12
for profile in ("adaptive",):
    decisions = he.replay(trace, profile)
    assert len(decisions) == len(trace)
    assert not any(is_reduction(x) for x in decisions), [x["headline"] for x in decisions]
    assert all("Leaving GPU alone" in x["headline"] for x in decisions)
# ...including when every sample is evaluated cold (no settling history to hide behind).
for raw in trace:
    assert not is_reduction(decide(raw)), raw["name"]

# --- a GPU-bound trace DOES propose a step (so the test above is not vacuous), one step, then settles
decisions = he.replay(load("trace-gpu-play")["samples"], "adaptive")
steps = [x for x in decisions if x["proposal"]]
assert len(steps) == 1, [x["headline"] for x in decisions]
assert steps[0]["proposal"]["from"] == 360 and steps[0]["proposal"]["to"] == 330 and steps[0]["proposal"]["shadow_only"]
assert decisions[1]["priority_layer"] == "settling"  # thermal settling after a change
assert "deepest cap modelled without frame-time telemetry" in decisions[-1]["abstentions"][0]

# settling: a second step is only proposed after SETTLE_S, when frame-time evidence would allow it
gpu_raw = load("gpu-bound-play")
snap = snap_of(gpu_raw)
snap["frame_time_qualified"] = True
now = he.FixtureSource(gpu_raw).now()
assert he.decide(snap, "adaptive", {"last_change_at": now - 30}, now)["proposal"] is None
assert he.decide(snap, "adaptive", {"last_change_at": now - he.SETTLE_S - 1}, now)["proposal"]["to"] == 330

# --- ACCEPTANCE: bounded execution with unavailable providers
release = threading.Event()
started = time.monotonic()
snap = he.build_snapshot(he.FixtureSource(load("provider-hang"), release), deadline=1.0)
elapsed = time.monotonic() - started
release.set()
assert elapsed < 1.5, elapsed
assert snap["providers"]["nvidia"]["status"] == "timeout"
assert snap["providers"]["coolercontrol"]["status"] == "timeout"
assert snap["providers"]["arbiter"]["status"] == "ok"  # the others still answered
assert snap["gpu"]["temperature_c"]["status"] == "unavailable"
d = he.decide(snap, "quiet", None, time.time())
assert d["proposal"] is None and d["priority_layer"] == "protection"

# A live provider whose command hangs is cut off by its own subprocess timeout.
def hung(*args, **kwargs):
    raise subprocess.TimeoutExpired(args[0], kwargs.get("timeout"))

with patch.object(he.subprocess, "run", side_effect=hung):
    raw, meta = he.gather(type("S", (), {name: (lambda self, n=name: he._run(["true"], 0.1)) for name in he.PROVIDERS})(), 2.0)
assert all(m["status"] == "timeout" for m in meta.values()), meta

# --- missing meter: no power, no guess, no GPU decision
snap = snap_of(load("missing-meter"))
assert snap["power"]["measured"] == [] and snap["power"]["coverage"] == "none"
d = decide(load("missing-meter"))
assert d["proposal"] is None and "GPU board power unavailable" in d["abstentions"][0]

# --- stale sensors: stale safety signal inhibits optional GPU control under every automatic profile
for profile in ("adaptive", "balanced", "quiet"):
    d = decide(load("stale-sensors"), profile)
    assert d["proposal"] is None and d["priority_layer"] == "protection", d
snap = snap_of(load("stale-sensors"))
assert snap["cpu"]["utilisation_pct"]["status"] == "stale"
assert "STALE" in he.render_snapshot(snap)

# --- disconnected CoolerControl
snap = snap_of(load("coolercontrol-disconnected"))
assert snap["cooling"]["coolercontrol"]["status"] == "disconnected"
assert any(f["owner"].startswith("unknown: manual duty") for f in snap["fans"])
assert any("CoolerControl" in i for i in snap["issues"])

# --- nothing available: unknown everywhere, no crash
snap = snap_of(load("missing-everything"))
assert snap["workload"]["classification"]["value"] == "unknown"
assert snap["workload"]["arbiter"]["status"] == "unavailable"
assert snap["control_owner"]["gpu_power_limit"] == "unknown (limit unreadable)"
assert any("commissioning report missing" in i for i in snap["issues"])

# --- thermal protection beats every profile
hot = copy.deepcopy(gpu_raw)
fields = hot["nvidia"].split(",")
fields[8] = " 86"
hot["nvidia"] = ",".join(fields)
for profile in ("adaptive", "balanced", "quiet"):
    d = decide(hot, profile)
    assert d["proposal"] is None and d["priority_layer"] == "protection", d

# --- caps clamp to the card's reported range and the unit's bounds
def with_range(lo: str, hi: str) -> dict:
    raw = copy.deepcopy(gpu_raw)
    f = raw["nvidia"].split(",")
    f[6], f[7] = f" {lo}", f" {hi}"
    raw["nvidia"] = ",".join(f)
    return raw

assert he.allowed_caps(snap_of(with_range("300.00", "450.00"))["gpu"]) == [360, 330, 300]
assert he.allowed_caps(snap_of(with_range("200.00", "300.00"))["gpu"]) == [300, 275, 250]
assert decide(with_range("200.00", "300.00"), "balanced")["proposal"]["to"] == 300
assert decide(with_range("380.00", "450.00"))["priority_layer"] == "protection"  # no overlap: refuse

# --- owner override wins; automation never retakes it silently; expiry ends it
now = he.FixtureSource(gpu_raw).now()
snap = snap_of(gpu_raw)
snap["knob"] = {"mode": "manual", "requested_w": 360, "applied_w": 360, "override_until": None, "previous_w": 360}
d = he.decide(snap, "adaptive", None, now)
assert d["priority_layer"] == "owner-override" and d["proposal"] is None
snap["knob"]["override_until"] = now + 600
assert he.decide(snap, "adaptive", None, now)["priority_layer"] == "owner-override"
snap["knob"]["override_until"] = now - 1
assert he.decide(snap, "adaptive", None, now)["priority_layer"] == "noise-energy"
at300 = copy.deepcopy(gpu_raw)
f300 = at300["nvidia"].split(",")
f300[3] = f300[4] = " 300.00"
at300["nvidia"] = ",".join(f300)
snap = snap_of(at300)
assert snap["control_owner"]["gpu_power_limit"].startswith("unknown external setter")  # no knob record
snap["knob"] = {"mode": "quiet", "requested_w": 300, "applied_w": 300, "previous_w": 360, "override_until": None}
d = he.decide(snap, "restore", None, now)
assert d["proposal"]["to"] == 360 and d["priority_layer"] == "owner-override"
d = he.decide(snap, "stock", None, now)
assert d["proposal"]["to"] == 360 and d["proposal"]["source"] == "stock"
snap["knob"] = None
assert he.decide(snap_of(gpu_raw), "stock", None, now)["proposal"] is None  # already at the default

# --- static guard: no setter or hardware write path in the read-only tool
source = (ROOT / "scripts/helix-environment.py").read_text()
assert '"-pl"' not in source and "'-pl'" not in source and "--power-limit" not in source
for needle in ('open("/sys', "write_text(", ".write("):
    for line in source.splitlines():
        if needle in line:
            assert "tmp" in line or "STATE" in line or "path" in line.lower(), line

print("helix-environment: all offline tests passed")
