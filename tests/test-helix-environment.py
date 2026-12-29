#!/usr/bin/env python3
"""Offline tests for scripts/helix-environment.py (hamLife #831 first build ticket).

Never touches Helix: every input is a fixture under tests/fixtures/helix-environment, and the
actuation adapter runs against a fake command runner. No subprocess, network or sysfs access.
"""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request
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
             "coolercontrol-disconnected", "missing-everything", "gaming-cpu-limited", "gpu-busy-below-cap",
             "cpu-heavy-gpu-drawing")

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
assert fans["nct6798/fan1"]["owner"] == "CoolerControl (inferred: commissioned channel in manual duty)"
assert "role not identified" in fans["nct6798/fan1"]["identity"]  # never claims an unidentified role
assert fans["nct6798/fan5"]["owner"] == "board firmware (inferred from pwm mode)"
assert "excluded" in fans["nct6798/fan5"]["identity"]
assert fans["nct6798/fan3"]["spinning"] is False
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
steps = [i for i, x in enumerate(decisions) if x["proposal"]]
assert steps == [he.BINDING_SAMPLES - 1], [x["headline"] for x in decisions]  # only once binding is sustained
first = decisions[steps[0]]["proposal"]
assert first["from"] == 360 and first["to"] == 330 and first["shadow_only"]
assert "1 of 3" in decisions[0]["abstentions"][0] and "2 of 3" in decisions[1]["abstentions"][0]
assert decisions[steps[0] + 1]["priority_layer"] == "settling"  # thermal settling after a change
assert "deepest cap modelled without frame-time telemetry" in decisions[-1]["abstentions"][0]

# settling: a second step is only proposed after SETTLE_S, when frame-time evidence would allow it
gpu_raw = load("gpu-bound-play")
snap = snap_of(gpu_raw)
snap["frame_time_qualified"] = True
now = he.FixtureSource(gpu_raw).now()
assert he.decide(snap, "adaptive", {"last_change_at": now - 30}, now)["proposal"] is None
assert he.decide(snap, "adaptive", {"last_change_at": now - he.SETTLE_S - 1}, now)["proposal"] is None  # not sustained
sustained = {"last_change_at": now - he.SETTLE_S - 1, "binding_streak": he.BINDING_SAMPLES - 1}
assert he.decide(snap, "adaptive", sustained, now)["proposal"]["to"] == 330

# --- binding guard: a lower cap must actually bind (draw >= step + margin); sw_power_cap alone is not enough
d = decide(load("gpu-busy-below-cap"), history={"binding_streak": 10})
assert d["workload"] == "gpu-heavy" and d["proposal"] is None, d
assert "would not bind" in d["abstentions"][0], d["abstentions"]  # guard 2 caught it, not the workload guard
assert any("not taken as binding" in b for b in snap_of(load("gpu-busy-below-cap"))["workload"]["classification"]["basis"])
# workload guard isolated: CPU-heavy work while the GPU draws enough that guard 2 alone would pass
s_drawing = snap_of(load("cpu-heavy-gpu-drawing"))
assert he.val(s_drawing["gpu"]["board_power_w"]) >= 330 + he.BINDING_MARGIN_W
d = decide(load("cpu-heavy-gpu-drawing"), history={"binding_streak": 10})
assert d["workload"] == "cpu-heavy" and d["proposal"] is None and "workload cpu-heavy" in d["abstentions"][0], d

# --- CPU-limited (main-thread-bound) game: low total CPU, one saturated core, GPU 60-80%, transient sw_power_cap
limited = load("gaming-cpu-limited")
assert snap_of(limited)["workload"]["classification"]["value"] == "gaming-cpu-limited"
assert he.val(snap_of(limited)["cpu"]["utilisation_pct"]) < 50  # total CPU alone would miss it
d = decide(limited, history={"binding_streak": 10})
assert d["proposal"] is None and "gaming-cpu-limited" in d["abstentions"][0], d
trace_limited = load("trace-gaming-cpu-limited")["samples"]
assert not any(is_reduction(x) for x in he.replay(trace_limited, "adaptive"))
# without the per-core signal the engine cannot rule out a main-thread limit: low confidence, abstain
no_cores = copy.deepcopy(limited)
no_cores.pop("cpu_cores")
s_nc = snap_of(no_cores)
assert s_nc["workload"]["classification"]["confidence"] == "low"
d = he.decide(s_nc, "adaptive", {"binding_streak": 10}, he.FixtureSource(no_cores).now())
assert d["proposal"] is None and "confidence low" in d["abstentions"][0], d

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

# --- unreadable RPM is unknown, not stopped; missing PSI does not blank cpufreq
odd = copy.deepcopy(load("idle"))
odd["hwmon"]["nct6798"][0]["fan1_input"] = "garbage"
f1 = {f["channel"]: f for f in snap_of(odd)["fans"]}["nct6798/fan1"]
assert f1["spinning"] is None and f1["rpm"]["status"] == "unavailable"
he.render_snapshot(snap_of(odd))
nopsi = copy.deepcopy(load("idle"))
nopsi["cpufreq"]["psi"] = None
cpu = snap_of(nopsi)["cpu"]
assert cpu["frequency_mhz"]["status"] == "ok" and cpu["pressure_some_avg10"]["status"] == "unavailable"

# --- loopback probes bypass any environment proxy
# (ProxyHandler({}) replaces the default environment-proxy handler and registers no proxy methods at all.)
assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in he.LOOPBACK.handlers)
with patch.dict("os.environ", {"http_proxy": "http://proxy.invalid:3128"}):
    fresh = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in fresh.handlers)
    assert any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in urllib.request.build_opener().handlers)

# --- static guard, by AST: every filesystem write and every non-read-only command has an allowlisted home
# (only the knob's attended actuation adapter has any). A mutant that adds one anywhere else fails here.
ALLOWED_WRITERS: set[str] = {"_write_atomic", "knob_lock"}  # knob.json/journal.jsonl writes, and the knob flock
ALLOWED_ACTUATORS: set[str] = {"knob_set", "_apply_locked"}  # the explicit `knob set ... --apply` path only
WRITE_CALLS = {"write_text", "write_bytes", "write", "mkdir", "unlink", "rename", "touch", "mkstemp", "chmod", "flock",
               "symlink_to", "rmdir"}
READ_ONLY_SYSTEMCTL = {"is-active"}


def violations(text: str, writers: set[str], actuators: set[str]) -> list[str]:
    tree = ast.parse(text)
    parent: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node

    def home(node: ast.AST) -> str:
        while node in parent:
            node = parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return "<module>"

    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            is_write = name in WRITE_CALLS
            is_write |= name == "replace" and len(node.args) == 1 and not node.keywords  # Path.replace, not str.replace
            is_write |= name == "replace" and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os"
            if name in ("open", "fdopen"):
                modes = [a for a in node.args[1:2]] + [k.value for k in node.keywords if k.arg == "mode"]
                is_write |= any(isinstance(m, ast.Constant) and set(str(m.value)) & set("wax+") for m in modes)
            if is_write and home(node) not in writers:
                found.append(f"write via {name} in {home(node)}")
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and isinstance(node.elts[0], ast.Constant):
            head = node.elts[0].value
            consts = [e.value for e in node.elts if isinstance(e, ast.Constant)]
            if head == "systemctl" and (len(consts) < 2 or consts[1] not in READ_ONLY_SYSTEMCTL) and home(node) not in actuators:
                found.append(f"systemctl {consts[1:2]} in {home(node)}")
            if head == "nvidia-smi":
                for e in node.elts[1:]:
                    text_e = e.value if isinstance(e, ast.Constant) else (
                        e.left.value if isinstance(e, ast.BinOp) and isinstance(e.left, ast.Constant) else None)
                    if not (isinstance(text_e, str) and (text_e in ("-i", "0") or text_e.startswith(("--query-gpu=", "--format=")))):
                        found.append(f"nvidia-smi argument {ast.unparse(e)} in {home(node)}")
        if isinstance(node, ast.Constant) and node.value in ("-pl", "--power-limit", "-lgc", "-ac", "-pm"):
            found.append(f"setter flag {node.value} in {home(node)}")
    return found


source = (ROOT / "scripts/helix-environment.py").read_text()
assert violations(source, ALLOWED_WRITERS, ALLOWED_ACTUATORS) == [], violations(source, ALLOWED_WRITERS, ALLOWED_ACTUATORS)
# the guard itself catches mutants
for mutant in ('def decide(x):\n    open("/sys/x", "w")\n', 'def decide(x):\n    p.write_text("1")\n',
               'def decide(x):\n    tmp.replace(path)\n', 'def f():\n    run(["systemctl", "start", "u"])\n',
               'def f():\n    run(["nvidia-smi", "-i", "0", "-pl", "300"])\n'):
    assert violations(mutant, ALLOWED_WRITERS, ALLOWED_ACTUATORS), mutant

print("helix-environment: all offline tests passed")
