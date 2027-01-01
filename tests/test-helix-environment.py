#!/usr/bin/env python3
"""Offline tests for scripts/helix-environment.py (hamLife #831 first build ticket).

Never touches Helix: every input is a fixture under tests/fixtures/helix-environment, and the
actuation adapter runs against a fake command runner. No subprocess, network or sysfs access.
"""
from __future__ import annotations

import ast
import os
import copy
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import redirect_stdout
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


def as_non_game(raw: dict, status: str = "idle") -> dict:
    """The same readings with the arbiter not reporting a game: a GPU-bound non-game load (local inference, render)."""
    raw = copy.deepcopy(raw)
    for sample in raw.get("samples", [raw]):
        if sample.get("arbiter"):
            sample["arbiter"]["status"] = status
    return raw


def is_reduction(decision: dict) -> bool:
    p = decision["proposal"]
    return bool(p) and p["variable"] == "gpu.power_limit_w" and p["to"] < p["from"]


SCENARIOS = ("idle", "gpu-bound-play", "cpu-heavy-build", "mixed-load", "missing-meter", "stale-sensors",
             "coolercontrol-disconnected", "missing-everything", "gaming-cpu-limited", "gpu-busy-below-cap",
             "cpu-heavy-gpu-drawing", "coolercontrol-readonly", "coolercontrol-token-unconfigured",
             "coolercontrol-token-rejected", "coolercontrol-stale")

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

# --- a GPU-bound non-game trace DOES propose a step (so the test above is not vacuous), one step, then settles
decisions = he.replay(as_non_game(load("trace-gpu-play"))["samples"], "adaptive")
steps = [i for i, x in enumerate(decisions) if x["proposal"]]
assert steps == [he.BINDING_SAMPLES - 1], [x["headline"] for x in decisions]  # only once binding is sustained
first = decisions[steps[0]]["proposal"]
assert first["from"] == 360 and first["to"] == 330 and first["shadow_only"]
assert "1 of 3" in decisions[0]["abstentions"][0] and "2 of 3" in decisions[1]["abstentions"][0]
assert decisions[steps[0] + 1]["priority_layer"] == "settling"  # thermal settling after a change
assert "deepest cap modelled without frame-time telemetry" in decisions[-1]["abstentions"][0]

# settling: a second step is only proposed after SETTLE_S, when frame-time evidence would allow it
gpu_raw = as_non_game(load("gpu-bound-play"))
snap = snap_of(gpu_raw)
snap["frame_time_qualified"] = True
now = he.FixtureSource(gpu_raw).now()
assert he.decide(snap, "adaptive", {"last_change_at": now - 30}, now)["proposal"] is None
assert he.decide(snap, "adaptive", {"last_change_at": now - he.SETTLE_S - 1}, now)["proposal"] is None  # not sustained
sustained = {"last_change_at": now - he.SETTLE_S - 1, "binding_streak": he.BINDING_SAMPLES - 1}
assert he.decide(snap, "adaptive", sustained, now)["proposal"]["to"] == 330

# --- GAMING PRIORITY: during play the governor yields. The same GPU-bound trace with the arbiter reporting a game
# never proposes a change; the step it would model is kept only as a shadow candidate, and the live policy is hold.
game = he.replay(load("trace-gpu-play")["samples"], "adaptive")
assert not any(x["proposal"] for x in game), [x["headline"] for x in game]
cands = [i for i, x in enumerate(game) if x["shadow_candidate"]]
assert cands and cands[0] == he.BINDING_SAMPLES - 1, cands
assert game[cands[0]]["shadow_candidate"] == {"variable": "gpu.power_limit_w", "from": 360.0, "to": 330,
                                              "source": "adaptive", "shadow_only": True}
assert game[cands[0]]["live"].startswith("hold: gaming priority") and game[cands[0]]["priority_layer"] == "interactive"
assert "Yielding to the game" in game[cands[0]]["headline"] and "game running" in game[cands[0]]["abstentions"][0]
assert "live policy: hold: gaming priority" in he.render_decision(game[cands[0]])
# a qualified game profile (none exists yet) is the only way past the yield
qualified = snap_of(load("gpu-bound-play"))
qualified["game_profile_qualified"] = True
assert he.decide(qualified, "adaptive", {"binding_streak": 10}, now)["proposal"]["to"] == 330
# an automatic reduction made OUTSIDE play is handed back the moment a game starts, without waiting for settling
inference_then_game = as_non_game(load("trace-gpu-play"))["samples"][:4] + load("trace-gpu-play")["samples"][4:10]
mixed = he.replay(inference_then_game, "adaptive")
assert [x["action"] for x in mixed[:5]] == ["none", "none", "step-down", "none", "yield"], [x["action"] for x in mixed]
assert mixed[4]["proposal"] == {"variable": "gpu.power_limit_w", "from": 330.0, "to": 360, "source": "yield",
                                "shadow_only": True}
assert mixed[4]["t"] - mixed[2]["t"] < he.SETTLE_S  # inside the settling window: yield does not wait
assert mixed[4]["live"].startswith("would hand back first") and mixed[4]["limiting_constraint"] == "gaming priority"
assert not any(is_reduction(x) for x in mixed[4:]), [x["headline"] for x in mixed]  # and no step-down during play
# the step-down itself is labelled withheld
assert mixed[2]["live"].startswith("withheld: Adaptive is shadow-only")
# an automatic reduction made DURING play (only possible with a qualified profile) is not "handed back" by the rule
h = {"auto_from": 360.0, "auto_cap": 330, "auto_set_while": "gaming", "last_change_at": now - 10}
s330 = snap_of(load("gpu-bound-play"))
s330["gpu"]["limit_requested_w"]["value"] = s330["gpu"]["limit_enforced_w"]["value"] = 330.0
assert he.decide(s330, "adaptive", h, now)["action"] != "yield"

# a simulated (never applied) change in live watch is forgotten as soon as the card does not show it, so a later
# external or knob limit at the same wattage is never taken for the governor's own and never "handed back"
h: dict = {}
he.update_history(h, {"proposal": {"from": 360.0, "to": 330, "source": "adaptive"}, "binding_now": True,
                      "arbiter": "idle", "requested_w": 360.0}, now - 50)
assert h["auto_cap"] == 330
he.update_history(h, {"proposal": None, "binding_now": False, "requested_w": 360.0}, now - 40)  # watch: not applied
assert "auto_cap" not in h, h
s_ext = snap_of(load("gpu-bound-play"))
s_ext["gpu"]["limit_requested_w"]["value"] = s_ext["gpu"]["limit_enforced_w"]["value"] = 330.0
s_ext["control_owner"]["gpu_power_limit"] = "unknown external setter (limit differs from default and from the knob record)"
stale = {"auto_cap": 330, "auto_from": 360.0, "auto_set_while": "idle"}
d = he.decide(s_ext, "adaptive", dict(stale), now)  # even a stale history entry cannot claim a matching external limit
assert d["action"] != "yield", d
s_knob = copy.deepcopy(s_ext)
s_knob["control_owner"]["gpu_power_limit"] = "owner knob (quiet)"
assert he.decide(s_knob, "adaptive", dict(stale), now)["action"] != "yield"

# --- never fight another writer: a limit set by something other than the knob, the default or the governor
ext = snap_of(as_non_game(load("gpu-bound-play")))
ext["gpu"]["limit_requested_w"]["value"] = ext["gpu"]["limit_enforced_w"]["value"] = 300.0
ext["control_owner"]["gpu_power_limit"] = "unknown external setter (limit differs from default and from the knob record)"
d = he.decide(ext, "adaptive", {"binding_streak": 10}, now)
assert d["proposal"] is None and "never fights" in d["abstentions"][0], d
assert d["limiting_constraint"] == "another limit owner"
# ...even with a history entry at the same wattage: only replay's simulation marks a limit as the governor's own
d = he.decide(ext, "adaptive", {"binding_streak": 10, "auto_cap": 300.0, "auto_from": 360.0}, now)
assert "never fights" in d["abstentions"][0], d
own = copy.deepcopy(ext)
own["control_owner"]["gpu_power_limit"] = "governor (simulated change in replay)"
d = he.decide(own, "adaptive", {"binding_streak": 10, "auto_cap": 300.0, "auto_from": 360.0}, now)
assert "never fights" not in " ".join(d["abstentions"]), d
# owner profiles are owner choices, not automation: the rule does not apply to them
assert he.decide(ext, "quiet", None, now)["limiting_constraint"] != "another limit owner"

# --- arbiter transitions: no adaptive inference while workload ownership changes hands
for status in ("draining", "restoring", "error"):
    d = he.decide(snap_of(as_non_game(load("gpu-bound-play"), status)), "adaptive", {"binding_streak": 10}, now)
    assert d["proposal"] is None and d["limiting_constraint"] == "workload transition", (status, d)

# --- an override only holds while the knob's own change is in effect (not across a reboot or another setter)
held = snap_of(as_non_game(load("gpu-bound-play")))
held["knob"] = {"mode": "quiet", "override_until": None, "in_effect": True}
assert he.decide(held, "adaptive", {"binding_streak": 10}, now)["priority_layer"] == "owner-override"
held["knob"]["in_effect"] = False
assert he.decide(held, "adaptive", {"binding_streak": 10}, now)["priority_layer"] != "owner-override"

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

# --- CoolerControl: readings with an owner-provided read-only token, labelled as readings, never acted on
cc = snap_of(load("coolercontrol-readonly"))["cooling"]["coolercontrol"]
assert cc["readings"] == "ok" and cc["access"] == "owner-provided read-only token (GET only)", cc
assert he.val(cc["mode"]) == "Quiet"
ccf = {(f["device"], f["channel"]): f for f in cc["fans"]}
assert he.val(ccf[("nct6798", "fan1")]["rpm"]) == 1229 and he.val(ccf[("nct6798", "fan1")]["duty_pct"]) == 50.2
assert ccf[("nct6798", "fan1")]["setting"] == "profile Helix CPU curve"
assert ccf[("Synthetic AIO", "pump")]["setting"] == "fixed 60%"
cct = {t["name"]: t for t in cc["temps"]}
assert cct["liquid"]["coolant"] is True and cct["temp1"]["coolant"] is False and cct["temp1"]["label"] == "SYSTIN"
ro_raw, idle_raw = load("coolercontrol-readonly"), load("idle")
for profile in he.PROFILES:
    d_ro, d_idle = he.decide(snap_of(ro_raw), profile, None, 0), he.decide(snap_of(idle_raw), profile, None, 0)
    items = d_ro["cooling_readings"]["items"]
    assert items and all(i.startswith("reading: ") for i in items), items
    assert "never" in d_ro["cooling_readings"]["note"]
    assert d_idle["cooling_readings"]["items"] == []
    # readings never change what the engine proposes, and it still proposes only the GPU limit
    strip = lambda d: {k: v for k, v in d.items() if k not in ("cooling_readings", "reasons")}
    assert strip(d_ro) == strip(d_idle), profile
    assert d_ro["proposal"] is None or d_ro["proposal"]["variable"] == "gpu.power_limit_w"
d_ro = he.decide(snap_of(ro_raw), "adaptive", None, 0)
assert any("coolant Liquid 29.4 C" in i for i in d_ro["cooling_readings"]["items"])
assert "never acted on" in he.render_decision(d_ro)
text = he.render_snapshot(snap_of(ro_raw))
assert "CoolerControl mode Quiet (readings only; never written)" in text and "coolant" in text, text
# a hot CPU cites the fan reading, still only as a note
hot = copy.deepcopy(ro_raw)
hot["hwmon"]["k10temp"][0]["temp1_input"] = "93000"
d_hot = he.decide(snap_of(hot), "adaptive", None, 0)
assert any("noted only" in r and "1229 RPM" in r and "not acted on" in r for r in d_hot["reasons"]), d_hot["reasons"]
# no token: honest, not an issue, no readings
cc = snap_of(load("coolercontrol-token-unconfigured"))["cooling"]["coolercontrol"]
assert cc["status"] == "ok" and cc["readings"] == "unavailable" and cc["access"].startswith("none: no read-only token")
assert not any("CoolerControl" in i for i in snap_of(load("coolercontrol-token-unconfigured"))["issues"])
# rejected token: reported, no readings, no retry
s = snap_of(load("coolercontrol-token-rejected"))
assert s["cooling"]["coolercontrol"]["access"].startswith("token rejected") and s["cooling"]["coolercontrol"]["fans"] == []
assert any("CoolerControl readings: token rejected" in i for i in s["issues"])
# stale readings are marked stale, never shown as current
cc = snap_of(load("coolercontrol-stale"))["cooling"]["coolercontrol"]
assert all(f["rpm"]["status"] == "stale" for f in cc["fans"]) and cc["fans"]
assert "STALE" in he.render_snapshot(snap_of(load("coolercontrol-stale")))
assert all(i.endswith("(stale)") for i in he.cooling_readings(snap_of(load("coolercontrol-stale"))) if "RPM" in i)

# --- CoolerControl live reader against a fake opener: GET only, allowlisted loopback paths, token never leaks
FAKE_TOKEN = "cc_0123456789abcdef0123456789abcdef"
sent: list[urllib.request.Request] = []
replies = {"/handshake": {"shake": True}, **{k: v["body"] for k, v in ro_raw["coolercontrol"]["reads"].items()}}


class FakeResponse:
    def __init__(self, body: object) -> None:
        self.status, self.body = 200, json.dumps(body).encode()

    def read(self, n: int = -1) -> bytes:
        return self.body

    def __enter__(self): return self
    def __exit__(self, *a): return False


def fake_open(request, timeout=None):
    sent.append(request)
    path = request.full_url.removeprefix(he.COOLERCONTROL)
    return FakeResponse(replies.get(path, {}))


with patch.object(he.CC_OPENER, "open", fake_open), patch.object(he, "_run", lambda *a, **k: "active"), \
        patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")):
    live = he.LiveSource().coolercontrol()
assert sent and live["http"] == 200 and live["token"] == "configured"
for r in sent:
    path = r.full_url.removeprefix(he.COOLERCONTROL)
    assert r.get_method() == "GET" and r.data is None and r.host == "127.0.0.1:11987", r.full_url
    assert path in he.CC_READ_PATHS or he.CC_SETTINGS_PATH.fullmatch(path), path
    assert (r.get_header("Authorization") is None) == (path == "/handshake"), path  # handshake needs no credentials
assert FAKE_TOKEN not in json.dumps(live)
assert he.parse_cooler(live, {"status": "ok"}, he.FixtureSource(ro_raw).now())["readings"] == "ok"
# without a token only the credential-free handshake is sent
sent.clear()
with patch.object(he.CC_OPENER, "open", fake_open), patch.object(he, "_run", lambda *a, **k: "active"), \
        patch.object(he, "load_cc_token", lambda path=None: (None, "unconfigured")):
    live = he.LiveSource().coolercontrol()
assert [r.full_url for r in sent] == [he.COOLERCONTROL + "/handshake"] and "reads" not in live


# a 401 stops after the first read; errors never carry the token
def deny_open(request, timeout=None):
    sent.append(request)
    if request.full_url.endswith("/handshake"):
        return FakeResponse({"shake": True})
    raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)


sent.clear()
with patch.object(he.CC_OPENER, "open", deny_open), patch.object(he, "_run", lambda *a, **k: "active"), \
        patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")):
    live = he.LiveSource().coolercontrol()
assert len(sent) == 2 and live["reads"] == {"/status": {"http": 401}} and FAKE_TOKEN not in json.dumps(live)
# daemon down: graceful, nothing else attempted
sent.clear()
with patch.object(he.CC_OPENER, "open", lambda r, timeout=None: (sent.append(r), (_ for _ in ()).throw(
        urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))))[1]), \
        patch.object(he, "_run", lambda *a, **k: "inactive"):
    live = he.LiveSource().coolercontrol()
assert len(sent) == 1 and "error" in live and he.parse_cooler(live, {"status": "ok"})["status"] == "disconnected"
# the request helper refuses anything outside its allowlist before sending
sent.clear()
with patch.object(he.CC_OPENER, "open", fake_open):
    for bad in ("/modes-active/synthetic-mode-quiet", "/sse", "/tokens", "/devices/x/settings/fan1/manual",
                "/login", "/devices/../tokens/settings", "/devices/../settings", "/devices/./settings", "/devices/a.b/settings",
                "/devices/a%2Fb/settings", "http://evil/status"):
        try:
            he.cc_get(bad, FAKE_TOKEN)
            raise AssertionError(f"cc_get allowed {bad}")
        except he.CoolerControlRefused:
            pass
assert sent == []
assert "method" not in he.cc_get.__code__.co_varnames[:he.cc_get.__code__.co_argcount]  # no way to pass a method
# redirects are never followed (a bearer token must not leave the loopback URL)
assert any(isinstance(h, he._NoRedirect) for h in he.CC_OPENER.handlers)
assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in he.CC_OPENER.handlers)
assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in he.CC_OPENER.handlers)

# the token goes only to an active coolercontrold that gave its exact handshake answer
for handshake, unit in (({"shake": False}, "active"), ({"shake": True, "x": 1}, "active"), ({"shake": True}, "inactive"),
                        (None, "active")):
    replies["/handshake"] = handshake
    sent.clear()
    with tempfile.TemporaryDirectory() as tmp, patch.object(he.CC_OPENER, "open", fake_open), \
            patch.object(he, "_run", lambda *a, u=unit, **k: u), \
            patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")), \
            patch.object(he, "CC_TOKEN_FILE", pathlib.Path(tmp) / "present"):
        (pathlib.Path(tmp) / "present").write_text("x")
        live = he.LiveSource().coolercontrol()
    assert [r.full_url for r in sent] == [he.COOLERCONTROL + "/handshake"], (handshake, unit)
    assert all(r.get_header("Authorization") is None for r in sent)
    assert live["token"].startswith("withheld") and "reads" not in live, live
    assert any("withheld" in i for i in he.build_snapshot(he.FixtureSource({**idle_raw, "coolercontrol": live}))["issues"])
replies["/handshake"] = {"shake": True}
# device uids that are not plain [A-Za-z0-9_-] are skipped, never sent
odd_status = {"devices": [{"uid": u, "status_history": [{"timestamp": "x", "temps": [],
                                                           "channels": [{"name": "fan1", "rpm": 1, "duty": 1}]}]}
                          for u in ("../tokens", "a b", "a.b", "a%2Fb", "x" * 129, 7, "good_uid-1")]}
sent.clear()
with patch.object(he.CC_OPENER, "open", lambda r, timeout=None: (sent.append(r), FakeResponse(
        odd_status if r.full_url.endswith("/status") else replies.get(r.full_url.removeprefix(he.COOLERCONTROL), {})))[1]), \
        patch.object(he, "_run", lambda *a, **k: "active"), \
        patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")):
    he.LiveSource().coolercontrol()
settings_sent = [r.full_url for r in sent if r.full_url.endswith("/settings")]
assert settings_sent == [he.COOLERCONTROL + "/devices/good_uid-1/settings"], settings_sent
# the budget starts at provider start: a slow systemctl leaves no time for token reads
clock = [1000.0]
sent.clear()
with patch.object(he.CC_OPENER, "open", fake_open), patch.object(he.time, "monotonic", lambda: clock[0]), \
        patch.object(he, "_run", lambda *a, **k: (clock.__setitem__(0, clock[0] + 10), "active")[1]), \
        patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")):
    live = he.LiveSource().coolercontrol()
assert all(v == {"error": "skipped: read budget spent"} for v in live["reads"].values()), live["reads"]
assert [r.full_url for r in sent] == [he.COOLERCONTROL + "/handshake"]

# --- malformed CoolerControl answers blank only the CoolerControl readings (wrong-shapes cases)
WRONG_SHAPES = [
    "not an object", ["a", "list"], {"unit": "active", "http": "200"}, {"unit": "active", "http": 200, "reads": "x"},
    {"unit": "active", "http": 200, "token": "configured", "reads": {"/status": {"http": 200, "body": "x"}}},
    {"unit": "active", "http": 200, "token": "configured", "reads": {"/status": {"http": 200, "body": {"devices": "x"}}}},
    {"unit": "active", "http": 200, "token": "configured", "reads": {"/status": {"http": 200, "body": {"devices": [
        {"uid": "u", "status_history": ["x"]}]}}}},
    {"unit": "active", "http": 200, "token": "configured", "reads": {"/status": {"http": 200, "body": {"devices": [
        {"uid": "u", "status_history": [{"timestamp": 5, "channels": [{"name": "f", "rpm": "fast", "duty": [1]}],
                                         "temps": [{"name": None, "temp": "hot"}]}]}]}},
        "/devices": {"http": 200, "body": {"devices": [{"uid": "u", "info": {"channels": ["x"], "temps": 3}}]}},
        "/modes-active": {"http": 200, "body": ["x"]}, "/modes": {"http": 200, "body": {"modes": "x"}},
        "/profiles": {"http": 200, "body": {"profiles": [None]}},
        "/devices/u/settings": {"http": 200, "body": {"settings": {"channel_name": "f"}}}}},
]
for shape in WRONG_SHAPES:
    raw = {**copy.deepcopy(idle_raw), "coolercontrol": shape}
    s = snap_of(raw)
    cc = s["cooling"]["coolercontrol"]
    assert cc["readings"] in ("ok", "unavailable") and isinstance(cc["fans"], list), shape
    assert s["gpu"]["available"] and s["workload"]["classification"]["value"] == snap_of(idle_raw)["workload"]["classification"]["value"]
    he.render_snapshot(s)
    for profile in he.PROFILES:
        d = he.decide(s, profile, None, 0)
        assert d["proposal"] == he.decide(snap_of(idle_raw), profile, None, 0)["proposal"], shape
        he.render_decision(d)
assert he.cooling_readings({"cooling": {"coolercontrol": {"readings": "ok", "mode": None, "temps": "x", "fans": [1]}}}) == []

# --- runtime backstop: across every fixture, every HTTP request the tool makes is a body-less GET
seen: list = []


def record(request, timeout=None):
    seen.append(request)
    raise urllib.error.URLError("backstop: recorded, not sent")


def served(raw_cc):
    bodies = {"/handshake": {"shake": True}, **{k: v.get("body") for k, v in (raw_cc.get("reads") or {}).items()}}
    return lambda request, timeout=None: (seen.append(request), FakeResponse(
        bodies.get(request.full_url.removeprefix(he.COOLERCONTROL), {})))[1]


with patch.object(he.LOOPBACK, "open", record), patch.object(urllib.request, "urlopen", record):
    for fx in sorted(FIXTURES.glob("*.json")):
        data = json.loads(fx.read_text())
        for raw in data.get("samples", [data]):
            if "nvidia" not in raw or isinstance(raw.get("nvidia"), dict) and "_hang" in raw["nvidia"]:
                continue
            with patch.object(he.CC_OPENER, "open", record):
                snap_of(raw)  # fixtures replay recorded answers: no request may be issued at all
            cc_raw = raw.get("coolercontrol")
            if isinstance(cc_raw, dict) and cc_raw.get("reads"):
                with patch.object(he.CC_OPENER, "open", served(cc_raw)), patch.object(he, "_run", lambda *a, **k: "active"), \
                        patch.object(he, "load_cc_token", lambda path=None: (FAKE_TOKEN, "configured")):
                    he.LiveSource().coolercontrol()
assert seen, "the backstop saw the live reader's requests"
for r in seen:
    assert isinstance(r, urllib.request.Request) and r.get_method() == "GET" and r.data is None, r
    assert r.host == "127.0.0.1:11987" and (r.full_url.removeprefix(he.COOLERCONTROL) in he.CC_READ_PATHS
                                             or he.CC_SETTINGS_PATH.fullmatch(r.full_url.removeprefix(he.COOLERCONTROL)))

# --- the token file: unconfigured unless present, 0600 and owned, never echoed
with tempfile.TemporaryDirectory() as tmp:
    tok = pathlib.Path(tmp) / "cc.token"
    assert he.load_cc_token(tok) == (None, "unconfigured")
    tok.write_text(FAKE_TOKEN + "\n")
    tok.chmod(0o644)
    assert he.load_cc_token(tok) == (None, "refused: token file must be a regular file you own with mode 0600")
    tok.chmod(0o600)
    assert he.load_cc_token(tok) == (FAKE_TOKEN, "configured")
    tok.write_text("hunter2-not-a-token\n")
    value, why = he.load_cc_token(tok)
    assert value is None and "hunter2" not in why and why.startswith("refused")
    link = pathlib.Path(tmp) / "link.token"
    link.symlink_to(tok)
    assert he.load_cc_token(link)[0] is None  # O_NOFOLLOW
    assert he.load_cc_token(pathlib.Path(tmp))[0] is None  # a directory is not a token
assert he.CC_TOKEN_FILE.name == "coolercontrol-readonly.token"

# --- loopback probes bypass any environment proxy
# (ProxyHandler({}) replaces the default environment-proxy handler and registers no proxy methods at all.)
assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in he.LOOPBACK.handlers)
with patch.dict("os.environ", {"http_proxy": "http://proxy.invalid:3128"}):
    fresh = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in fresh.handlers)
    assert any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in urllib.request.build_opener().handlers)

# --- static guard, by AST: every filesystem write and every non-read-only command has an allowlisted home
# (only the knob's attended actuation adapter has any). A mutant that adds one anywhere else fails here.
# knob.json/journal.jsonl writes and the knob flock; the shadow log's append/rotate; recovery's own-leftover cleanup
ALLOWED_WRITERS: set[str] = {"_write_atomic", "knob_lock", "_append_shadow_log", "_recover_files"}
ALLOWED_ACTUATORS: set[str] = {"knob_set", "_apply_locked"}  # the explicit `knob set ... --apply` path only
WRITE_CALLS = {"write_text", "write_bytes", "write", "mkdir", "unlink", "rename", "touch", "mkstemp", "chmod", "flock",
               "symlink_to", "rmdir"}
READ_ONLY_SYSTEMCTL = {"is-active", "show"}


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


# --- static guard, by AST: CoolerControl (and every HTTP request) is GET-only, through cc_get alone.
# No write method can be named, no request can carry a body, and only cc_get may build a Request or use CC_OPENER.
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
REQUEST_FIELDS = {"method", "data", "get_method"}
NETWORK_TOOLS = {"curl", "wget", "http", "https", "httpie", "xh", "nc", "ncat", "netcat", "socat", "telnet"}
REQUEST_HOMES = {"cc_get"}


def http_violations(text: str) -> list[str]:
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
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.upper() in WRITE_METHODS:
            found.append(f"HTTP write method {node.value!r} in {home(node)}")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for mod in mods:
                if mod.split(".")[0] in ("http", "requests", "httpx", "socket", "aiohttp") or mod == "urllib3":
                    found.append(f"import {mod} in {home(node)}")
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in ("urllib", "importlib"):
            found.append(f"from {node.module} import in {home(node)}")
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "importlib" for a in node.names):
            found.append(f"import importlib in {home(node)}")
        if isinstance(node, ast.Name) and node.id == "__import__":
            found.append(f"__import__ in {home(node)}")
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                for tn in ast.walk(target):
                    if isinstance(tn, ast.Attribute) and tn.attr in REQUEST_FIELDS:
                        found.append(f"assignment to .{tn.attr} in {home(node)}")
                    if isinstance(tn, ast.Name) and tn.id in REQUEST_FIELDS and isinstance(parent.get(node), ast.ClassDef):
                        found.append(f"class attribute {tn.id} in {parent[node].name}")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in REQUEST_FIELDS \
                and isinstance(parent.get(node), ast.ClassDef):
            found.append(f"method override {node.name} in {parent[node].name}")
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and isinstance(node.elts[0], ast.Constant) \
                and str(node.elts[0].value).split("/")[-1] in NETWORK_TOOLS:
            found.append(f"network tool {node.elts[0].value} in {home(node)}")
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
        owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
        kw = {k.arg: k.value for k in node.keywords}
        if name == "Request":
            method = kw.get("method")
            if home(node) not in REQUEST_HOMES:
                found.append(f"Request built in {home(node)}")
            if not (isinstance(method, ast.Constant) and method.value == "GET"):
                found.append(f"Request without method='GET' in {home(node)}")
            if len(node.args) > 1 or "data" in kw:
                found.append(f"Request with a body in {home(node)}")
        if name == "urlopen":
            found.append(f"urlopen in {home(node)}")
        if name == "open" and isinstance(f, ast.Attribute) and owner not in ("CC_OPENER", "LOOPBACK", "os"):
            found.append(f"{ast.unparse(f)} in {home(node)}: only CC_OPENER, LOOPBACK and os may .open")
        if name == "build_opener" and home(node) != "<module>":
            found.append(f"build_opener in {home(node)}: openers are built once, at module level")
        if name == "getattr" and node.args and any(isinstance(n, ast.Name) and n.id in ("urllib", "http", "socket", "os")
                                                   for n in ast.walk(node.args[0])):
            found.append(f"getattr on a network/os module in {home(node)}")
        if owner == "os" and name and (name in ("system", "popen") or name.startswith(("exec", "spawn", "posix_spawn"))):
            found.append(f"os.{name} in {home(node)}")
        if name == "open" and owner in ("CC_OPENER", "LOOPBACK"):
            if len(node.args) > 1 or "data" in kw:
                found.append(f"{owner}.open with a body in {home(node)}")
            if owner == "CC_OPENER" and home(node) not in REQUEST_HOMES:
                found.append(f"CC_OPENER.open outside cc_get in {home(node)}")
            if owner == "LOOPBACK" and any(isinstance(n, ast.Name) and n.id == "COOLERCONTROL" for a in node.args
                                           for n in ast.walk(a)):
                found.append(f"CoolerControl reached around cc_get in {home(node)}")
    return found


assert http_violations(source) == [], http_violations(source)
for mutant in ('def cc_get(p):\n    urllib.request.Request(u, method="POST")\n',
               'def cc_get(p):\n    urllib.request.Request(u, data=b"{}", method="GET")\n',
               'def cc_get(p):\n    urllib.request.Request(u, b"{}", method="GET")\n',
               'def cc_get(p):\n    urllib.request.Request(u)\n',
               'def other(p):\n    urllib.request.Request(u, method="GET")\n',
               'def cc_get(p):\n    CC_OPENER.open(req, b"{}")\n',
               'def other(p):\n    CC_OPENER.open(req)\n',
               'def other(p):\n    LOOPBACK.open(f"{COOLERCONTROL}/modes-active/x")\n',
               'def other(p):\n    urllib.request.urlopen(u)\n',
               'def other(p):\n    m = "put"\n',
               'import http.client\n',
               'def cc_get(p):\n    req.get_method = lambda: "X"\n',
               'from urllib.request import Request\n', 'from urllib import request\n', 'import importlib\n',
               'def f():\n    __import__("urllib.request")\n', 'def f():\n    getattr(urllib.request, "url" + "open")(u)\n',
               'def f():\n    os.system("curl x")\n', 'def f():\n    os.popen("x")\n',
               'def f():\n    _run(["curl", "-X", "x", "http://127.0.0.1:11987/modes-active/x"], 1)\n',
               'def f():\n    subprocess.run(["/usr/bin/wget", "u"])\n', 'def f():\n    run(["nc", "127.0.0.1", "11987"])\n',
               'def f():\n    opener = urllib.request.build_opener()\n',
               'def f():\n    pathlib.Path(u).open()\n', 'def f():\n    other_opener.open(req)\n',
               'def cc_get(p):\n    req.method = "X"\n', 'def cc_get(p):\n    req.data = b"{}"\n',
               'class R(urllib.request.Request):\n    method = "X"\n',
               'class R(urllib.request.Request):\n    def get_method(self):\n        return "X"\n'):
    assert http_violations(mutant), mutant

# --- GPU operating state: extra fields parsed when present, unavailable (never guessed) when the driver lacks them
EXTRA = ", 405, 27.10, 1950, 16303, Active, Not Active, 319195, 0, 0"
ext_raw = copy.deepcopy(load("idle"))
ext_raw["nvidia"] += EXTRA
g = snap_of(ext_raw)["gpu"]
assert he.val(g["clock_memory_mhz"]) == 405 and he.val(g["memory_total_mib"]) == 16303
assert he.val(g["board_power_avg_w"]) == 27.1
assert g["operating_state"]["pstate"] == "P8" and g["operating_state"]["summary"] == "idle"
assert g["operating_state"]["limiters"] == ["reliability"]  # named by the driver, not guessed from bit 0x400
assert g["event_counters_us"] == {"sw_power_cap": 319195.0, "sw_thermal_slowdown": 0.0, "hw_thermal_slowdown": 0.0}
g = snap_of(load("idle"))["gpu"]  # base fields only (older driver fallback)
assert g["clock_memory_mhz"]["status"] == "unavailable" and g["event_counters_us"]["sw_power_cap"] is None
assert g["operating_state"]["limiters"] == [] and "GPU state  P8 (idle)" in he.render_snapshot(snap_of(load("idle")))
play = snap_of(load("gpu-bound-play"))["gpu"]["operating_state"]
assert play["summary"] == "full 3D performance" and play["limiters"] == ["sw_power_cap"], play


# the live reader falls back to the base query when the driver rejects an extra field
class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, args, timeout, check=True):
        self.calls.append(args)
        if any("clocks.mem" in a for a in args):
            raise RuntimeError("nvidia-smi exited 2: Field is not a valid field to query")
        return "base"


fake_run = FakeRun()
with patch.object(he, "_run", fake_run), patch.object(he.LiveSource, "extra_fields_ok", True):
    assert he.LiveSource().nvidia() == "base" and len(fake_run.calls) == 2
    assert he.LiveSource().nvidia() == "base" and len(fake_run.calls) == 3  # remembered: one query per sample after

# --- acoustic proxies: RPM as a share of commissioned top speed; never a control input
ac = snap_of(load("idle"))["acoustic"]
by = {f["channel"]: f for f in ac["fans"]}
assert ac["spinning"] == sum(1 for f in ac["fans"] if f["rpm"] > 0) and "proxies only" in ac["note"]
assert by["nct6798/fan1"]["share_of_commissioned_high"] is not None
assert by["nct6798/fan5"]["share_of_commissioned_high"] is None  # excluded channel: no commissioned top speed
assert not any(c.startswith("gpu/") for c in by)  # the GPU reports duty, not RPM
assert "Acoustic" in he.render_snapshot(snap_of(load("idle")))
cc_ac = snap_of(load("coolercontrol-readonly"))["acoustic"]
assert any(f["channel"].startswith("cc:") for f in cc_ac["fans"])  # CoolerControl readings with a read-only token
dup = he.acoustic_proxies([{"channel": "nct6798/fan1", "rpm": he.sig(1000, "RPM", "hwmon"), "commissioned_high_rpm": 2000}],
                          {"fans": [{"device": "nct6798", "channel": "fan1", "rpm": he.sig(1001, "RPM", "cc")},
                                    {"device": "AIO", "channel": "pump", "rpm": he.sig(2500, "RPM", "cc")}]}, {})
assert [f["channel"] for f in dup["fans"]] == ["nct6798/fan1", "cc:AIO/pump"] and dup["spinning"] == 2, dup
# fan behaviour between samples: start/stop and surges
before = {"fans": [{"channel": "a", "rpm": 0}, {"channel": "b", "rpm": 1000}, {"channel": "c", "rpm": 1000}]}
after = {"fans": [{"channel": "a", "rpm": 800}, {"channel": "b", "rpm": 1500}, {"channel": "c", "rpm": 1100}]}
ev = he.fan_behaviour(before, after)["events"]
assert [(e["channel"], e["event"]) for e in ev] == [("a", "started"), ("b", "surge")], ev
assert he.fan_behaviour(None, after) == {"events": []}
# the decision never reads the acoustic proxies: changing them cannot change a decision
for name in ("idle", "gpu-bound-play", "cpu-heavy-build"):
    s1 = snap_of(load(name))
    s2 = copy.deepcopy(s1)
    s2["acoustic"] = {"fans": [{"channel": "x", "rpm": 99999}], "spinning": 9}
    n0 = he.FixtureSource(load(name)).now()
    assert he.decide(s1, "adaptive", {"binding_streak": 10}, n0) == he.decide(s2, "adaptive", {"binding_streak": 10}, n0)

# --- power-capped share from the driver's cumulative counter
prev = {"monotonic_s": 100.0, "gpu": {"event_counters_us": {"sw_power_cap": 1_000_000}}}
cur = {"monotonic_s": 110.0, "gpu": {"event_counters_us": {"sw_power_cap": 6_000_000}}}
assert he.power_capped_share(prev, cur) == 0.5
assert he.power_capped_share(None, cur) is None
assert he.power_capped_share(prev, {"monotonic_s": 110.0, "gpu": {"event_counters_us": {"sw_power_cap": 5}}}) is None  # reset
assert he.power_capped_share(prev, {"monotonic_s": 110.0, "gpu": {}}) is None

# --- shadow log: compact local records, append-only, one rotation generation, and a report
game_trace = load("trace-gpu-play")["samples"][:6]
with tempfile.TemporaryDirectory() as tmp:
    log = pathlib.Path(tmp) / "env" / "shadow.jsonl"
    history: dict = {}
    previous = None
    for raw in game_trace:
        s = snap_of(raw)
        n0 = he.FixtureSource(raw).now()
        d = he.decide(s, "adaptive", history, n0)
        he.update_history(history, d, n0)
        rec = he.shadow_record(s, d, he.fan_behaviour((previous or {}).get("acoustic"), s["acoustic"]),
                               he.power_capped_share(previous, s))
        previous = s
        assert rec["writes"] == "none (shadow)" and rec["decision"]["live"]
        assert "uuid" not in json.dumps(rec).lower()  # no hardware identity in samples
        he._append_shadow_log(rec, log)
    lines = log.read_text().splitlines()
    assert len(lines) == len(game_trace)
    report = he.shadow_report(lines + ["not json", json.dumps({"schema": "other"})])
    assert report["samples"] == len(game_trace) and report["counts"]["workload"] == {"gpu-bound": len(game_trace)}
    assert report["gaming_candidates"] == len(game_trace) - (he.BINDING_SAMPLES - 1), report
    assert report["counts"]["action"] == {"none": len(game_trace)} and report["counts"]["proposal_to_w"] == {}
    assert report["gpu_temp_c_max"] is not None and "cannot establish real savings" in report["note"]
    # rotation: past the size bound the log keeps exactly one previous generation
    he._append_shadow_log({"schema": "x"}, log, max_bytes=10)
    assert (log.parent / "shadow.jsonl.1").read_text().splitlines() == lines
    assert log.read_text() == '{"schema": "x"}\n'
    he._append_shadow_log({"schema": "y"}, log, max_bytes=10)
    assert (log.parent / "shadow.jsonl.1").read_text() == '{"schema": "x"}\n'
    assert sorted(x.name for x in log.parent.iterdir()) == ["shadow.jsonl", "shadow.jsonl.1", "shadow.jsonl.lock"]
    # main(): watch --log writes the log; shadow-report reads both generations
    niced = []
    fake_time = type("T", (), {"time": staticmethod(lambda: 1.8e9), "sleep": staticmethod(lambda s: None),
                               "monotonic": staticmethod(time.monotonic)})()
    with patch.object(he, "time", fake_time), patch.object(he.os, "nice", niced.append):
        buf = io.StringIO()
        with redirect_stdout(buf):
            assert he.main(["watch", "--shadow", "--fixture", str(FIXTURES / "gpu-bound-play.json"), "--count", "2",
                            "--log", str(pathlib.Path(tmp) / "w.jsonl")]) == 0
            assert he.main(["shadow-report", "--log", str(pathlib.Path(tmp) / "w.jsonl"), "--json"]) == 0
    assert len((pathlib.Path(tmp) / "w.jsonl").read_text().splitlines()) == 2
    assert '"samples": 2' in buf.getvalue() and niced == [10]  # the watcher lowers its own priority

# --- qualification readiness: pure, read-only, and never claims unattended calibration
good_probe = {"unit": {"LoadState": "loaded", "Type": "oneshot", "RemainAfterExit": "no"}, "polkit_rule": True,
              "session": {"locked": True, "idle_s": 4000.0}, "benchmark_tool": True,
              "verified_modes": ["quiet", "restore", "stock"]}
r = he.qualification_readiness(snap_of(load("idle")), good_probe)
assert r["attended_knob"]["ready"] and r["attended_calibration"]["ready"], r
assert not r["unattended_calibration"]["ready"]
assert r["unattended_calibration"]["blocking"] == ["unattended calibration commissioned"], r  # never assumed
assert "Attended knob commissioning: READY" in he.render_readiness(r)
# each blocker is reported by name
r = he.qualification_readiness(snap_of(load("gpu-bound-play")), dict(good_probe, verified_modes=[]))
assert {"not in a game", "arbiter idle", "GPU idle", "knob commissioned"} <= set(r["attended_calibration"]["blocking"]), r
assert "not in a game" in r["attended_knob"]["blocking"]
bad_unit = dict(good_probe, unit={"LoadState": "loaded", "Type": "oneshot", "RemainAfterExit": "yes"}, polkit_rule=False)
r = he.qualification_readiness(snap_of(load("idle")), bad_unit)
assert {"actuation unit", "polkit start-only rule"} <= set(r["attended_knob"]["blocking"]), r
pending = snap_of(load("idle"))
pending["knob"] = {"pending": {"target_w": 300}, "in_effect": False}
assert "no interrupted knob action" in he.qualification_readiness(pending, good_probe)["attended_knob"]["blocking"]
blind = snap_of(load("idle"))
blind["gpu"]["utilisation_pct"] = he.unavailable("x", "N/A", "%")
blind["gpu"]["board_power_w"] = he.unavailable("x", "N/A", "W")
assert "GPU idle" in he.qualification_readiness(blind, good_probe)["attended_calibration"]["blocking"]
r = he.qualification_readiness(snap_of(load("missing-everything")), {})
assert not r["attended_knob"]["ready"] and "designated GPU" in r["attended_knob"]["blocking"]
away = he.qualification_readiness(snap_of(load("idle")), dict(good_probe, session={"locked": True, "idle_s": 60.0}))
assert "owner away" in away["unattended_calibration"]["blocking"]
# verified_modes reads only verified journal outcomes
with tempfile.TemporaryDirectory() as tmp:
    j = pathlib.Path(tmp) / "journal.jsonl"
    j.write_text("\n".join(json.dumps(e) for e in [{"mode": "quiet", "outcome": "pending"},
                                                    {"mode": "quiet", "outcome": "verified"},
                                                    {"mode": "restore", "outcome": "readback mismatch"}]) + "\nnot json\n")
    assert he.verified_modes(j) == ["quiet"]
    assert he.verified_modes(pathlib.Path(tmp) / "missing") == []

# ======================================================== background shadow logger (owner decision 2027-01-01, item 4)

# --- use classes: game, locked, idle, interactive, unknown
assert he.use_class("gaming", {"locked": True}) == "game" and he.use_class("draining", {}) == "game"
assert he.use_class("idle", {"locked": True, "idle_s": 0}) == "locked"
assert he.use_class("idle", {"locked": False, "idle_s": he.INTERACTIVE_IDLE_S}) == "idle"
assert he.use_class("idle", {"locked": False, "idle_s": 10.0}) == "interactive"
assert he.use_class("idle", {"locked": None, "idle_s": None, "note": "no graphical session"}) == "idle"
assert he.use_class(None, {}) == "unknown"


# --- session state from logind (read-only loginctl), and its failure isolation
class FakeLogind:
    def __init__(self, display="2", props="LockedHint=no\nIdleHint=yes\nIdleSinceHintMonotonic=1000000", fail=False):
        self.display, self.props, self.fail, self.calls = display, props, fail, []

    def __call__(self, args, timeout, check=True):
        self.calls.append(args)
        if self.fail:
            raise RuntimeError("logind unavailable")
        assert args[0] == "loginctl" and args[1] in ("show-user", "show-session"), args  # read-only verbs only
        return self.display if args[1] == "show-user" else self.props


with patch.object(he, "_run", FakeLogind()), patch.object(he.time, "monotonic", lambda: 601.0):
    assert he.session_state("tristan") == {"locked": False, "idle_s": 600.0}
with patch.object(he, "_run", FakeLogind(display="")):
    assert he.session_state("tristan")["note"] == "no graphical session"
with patch.object(he, "_run", FakeLogind(fail=True)):
    assert he.session_state("tristan") == {}


def logged_out(args, timeout, check=True):
    raise RuntimeError("loginctl exited 1: Failed to get user: User ID 1000 is not logged in or lingering")


with patch.object(he, "_run", logged_out):  # logged-out time is idle, not unknown
    assert he.use_class("idle", he.session_state("tristan")) == "idle"

# --- records: use class, sample interval, and acoustic values labelled as RPM proxies, never dB
s = snap_of(load("gpu-bound-play"))
d = he.decide(s, "adaptive", {"binding_streak": 10}, he.FixtureSource(load("gpu-bound-play")).now())
rec = he.shadow_record(s, d, None, 0.4, {"locked": False, "idle_s": 3.0}, 30.0)
assert rec["use"] == "game" and rec["interval_s"] == 30.0 and rec["binding_now"] is True
assert rec["acoustic"] == {"kind": "proxy", "unit": "RPM", "measured_level_db": None,
                           "note": "fan RPM proxies only; no sound level is measured (no microphone), never dB"}
assert "db" not in " ".join(k.lower() for k in rec if k != "acoustic") and "dba" not in json.dumps(rec).lower()

# --- retention: size rotation keeps `keep` generations; age deletes old generations
with tempfile.TemporaryDirectory() as tmp:
    log = pathlib.Path(tmp) / "shadow.jsonl"
    for i in range(6):
        he._append_shadow_log({"i": i}, log, max_bytes=1, keep=3, now=1000.0)
    names = sorted(x.name for x in pathlib.Path(tmp).iterdir())
    assert names == ["shadow.jsonl", "shadow.jsonl.1", "shadow.jsonl.2", "shadow.jsonl.3", "shadow.jsonl.lock"], names
    assert [json.loads(g.read_text())["i"] for g in he.shadow_generations(log)] == [4, 3, 2]  # newest first
    assert json.loads(log.read_text())["i"] == 5
    old = he.shadow_generations(log)[-1]
    os.utime(old, (0, 0))
    he._append_shadow_log({"i": 6}, log, max_bytes=10**9, keep=3, max_age_s=86400, now=10**6)
    assert old not in he.shadow_generations(log) and len(he.shadow_generations(log)) == 2

# --- evaluation: "would the governor have helped, and what would it have done, during real use?"
def rec_of(use, w, to=None, candidate=False, binding=False, dt=15.0, events=0):
    change = {"from": 360.0, "to": to, "source": "adaptive"} if to else None
    return {"schema": "helix-environment.shadow/v1", "t": "x", "use": use, "interval_s": dt, "binding_now": binding,
            "gpu": {"w": w, "temp_c": 60, "power_capped_share": 0.5 if binding else 0.0}, "cpu": {"tctl_c": 70},
            "fan_events": [{"event": "surge"}] * events,
            "decision": {"action": "step-down" if change and not candidate else "none",
                         "proposal": None if candidate else change, "shadow_candidate": change if candidate else None}}


records = ([rec_of("game", 352.0, 330, candidate=True, binding=True)] * 200 + [rec_of("game", 200.0)] * 100
           + [rec_of("interactive", 40.0, events=1)] * 300 + [rec_of("locked", 30.0)] * 10)
ev = he.shadow_report([json.dumps(r) for r in records])["evaluation"]
g = ev["game"]
assert g["hours"] == 1.25 and g["would_have_acted_share"] == round(200 / 300, 3) and g["target_minutes_by_w"] == {"330": 50.0}
assert g["mean_w_above_step_upper_bound"] == 22.0 and g["binding_share"] == round(200 / 300, 3)
assert "would have acted in 67% of game time, mostly stepping to 330 W" in g["verdict"]
assert "yields during play" in g["verdict"] and "upper bound" in g["verdict"] and "no dB" in g["verdict"]
assert ev["interactive"]["verdict"].startswith("would not have acted") and ev["interactive"]["fan_events_per_hour_proxy"] == 240.0
assert ev["locked"]["verdict"].startswith("insufficient evidence")
assert abs(sum(e["share_of_time"] for e in ev.values()) - 1.0) < 0.01
assert he.shadow_report([])["evaluation"] == {}
# time-weighted throughout: 30 s game samples count twice a 15 s sample, for acting, binding and targets alike
mixed_dt = [rec_of("game", 352.0, 330, candidate=True, binding=True, dt=30.0)] * 100 + [rec_of("game", 200.0, dt=15.0)] * 200
e = he.evaluate_shadow(mixed_dt)["game"]
assert e["would_have_acted_share"] == 0.5 and e["binding_share"] == 0.5 and e["target_minutes_by_w"] == {"330": 50.0}, e

# --- the live logger loop: gaming interval, retention options, and a failed write never stops it
with tempfile.TemporaryDirectory() as tmp:
    slept: list = []
    fake_time = type("T", (), {"time": staticmethod(lambda: 1.8e9), "sleep": staticmethod(slept.append),
                               "monotonic": staticmethod(time.monotonic)})()
    with patch.object(he, "time", fake_time), patch.object(he.os, "nice", lambda n: None), redirect_stdout(io.StringIO()):
        assert he.main(["watch", "--shadow", "--fixture", str(FIXTURES / "gpu-bound-play.json"), "--count", "2",
                        "--interval", "15", "--gaming-interval", "30", "--keep", "3", "--max-age-days", "30",
                        "--log", str(pathlib.Path(tmp) / "s.jsonl")]) == 0
        assert slept == [30.0]  # the fixture holds a game: the longer interval
        lines = (pathlib.Path(tmp) / "s.jsonl").read_text().splitlines()
        assert len(lines) == 2 and json.loads(lines[0])["interval_s"] == 30.0
        assert json.loads(lines[0])["use"] == "game"

        def full_disk(*a, **k):
            raise OSError(28, "No space left on device")

        err = io.StringIO()
        with patch.object(he, "_append_shadow_log", full_disk), patch.object(he.sys, "stderr", err):
            assert he.main(["watch", "--shadow", "--fixture", str(FIXTURES / "idle.json"), "--count", "2",
                            "--log", str(pathlib.Path(tmp) / "s.jsonl")]) == 0
        assert err.getvalue().count("shadow log write failed") == 2

# --- NO ACTUATION PATH IS REACHABLE FROM THE LOGGER: static call graph from the watch loop and every live provider
tree = ast.parse(source)
functions: dict[str, list[ast.AST]] = {}
for node in ast.walk(tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        functions.setdefault(node.name, []).append(node)  # every definition of a name, not just the first


def called(node: ast.AST) -> set[str]:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            out.add(f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else "")
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in functions:
            out.add(n.value)  # getattr(source, "name") style dispatch
    return out


main_fn = functions["main"][0]
watch_branch = next(n for n in ast.walk(main_fn) if isinstance(n, ast.If) and "watch" in ast.unparse(n.test)
                    and "args.command" in ast.unparse(n.test))
live_source = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "LiveSource")
roots = called(ast.Module(body=watch_branch.body, type_ignores=[])) | {m.name for m in live_source.body
                                                                      if isinstance(m, ast.FunctionDef)}
roots |= {"source_for"} | set(he.PROVIDERS)
seen_fns: set[str] = set()
todo = list(roots)
while todo:
    name = todo.pop()
    if name in seen_fns or name not in functions:
        continue
    seen_fns.add(name)
    for body in functions[name]:
        todo.extend(called(body))
FORBIDDEN = {"knob_set", "_apply_locked", "knob_release", "knob_forget", "knob_recover", "save_knob", "journal",
             "_write_atomic", "knob_lock", "_default_runner", "_recover_files"}
assert {"build_snapshot", "decide", "shadow_record", "_append_shadow_log", "session_state"} <= seen_fns, seen_fns
assert not (seen_fns & FORBIDDEN), seen_fns & FORBIDDEN
# only _run may start a process: no direct subprocess/os.system/exec/spawn elsewhere on the logger's path
for name in seen_fns - {"_run"}:
    for body in functions[name]:
        for n in ast.walk(body):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
                base, attr = n.func.value.id, n.func.attr
                assert base != "subprocess", (name, attr)
                assert not (base == "os" and (attr == "system" or attr.startswith(("exec", "spawn", "posix_spawn")))), (name, attr)
# no reachable body names the actuation unit, a setter flag, or a non-read-only systemctl verb inline
READ_ONLY_VERBS = {"is-active", "show"}
for name in seen_fns:
    for body in functions[name]:
        for n in ast.walk(body):
            assert not (isinstance(n, ast.Name) and n.id == "ACTUATION_UNIT"), name
            assert not (isinstance(n, ast.Constant) and n.value in ("-pl", "--power-limit", "-lgc", "-ac", "-pm")), name
            if isinstance(n, (ast.List, ast.Tuple)) and n.elts and isinstance(n.elts[0], ast.Constant):
                consts = [e.value for e in n.elts if isinstance(e, ast.Constant)]
                if consts[0] == "systemctl":
                    assert len(consts) > 1 and consts[1] in READ_ONLY_VERBS, (name, consts)
                if consts[0] == "loginctl":
                    assert len(consts) > 1 and consts[1] in ("show-user", "show-session"), (name, consts)
# and the watch branch never mentions the actuation unit or a setter
assert "ACTUATION_UNIT" not in ast.unparse(watch_branch) and "--apply" not in ast.unparse(watch_branch)
# runtime backstop: the logger loop runs with every actuation and knob-writing function booby-trapped
traps = {n: (lambda *a, _n=n, **k: (_ for _ in ()).throw(AssertionError(f"logger reached {_n}"))) for n in FORBIDDEN
         if hasattr(he, n)}
with tempfile.TemporaryDirectory() as tmp, patch.multiple(he, **traps), patch.object(he.os, "nice", lambda n: None), \
        patch.object(he, "time", type("T", (), {"time": staticmethod(lambda: 1.8e9), "sleep": staticmethod(lambda s: None),
                                                 "monotonic": staticmethod(time.monotonic)})()), \
        redirect_stdout(io.StringIO()):
    for fx in ("gpu-bound-play", "idle", "coolercontrol-readonly"):
        assert he.main(["watch", "--shadow", "--fixture", str(FIXTURES / f"{fx}.json"), "--count", "3",
                        "--log", str(pathlib.Path(tmp) / "t.jsonl")]) == 0

# runtime pass through the LIVE provider path: every command is checked against a read-only allowlist
ran: list = []


def read_only_run(args, timeout, check=True):
    ran.append(list(args))
    if args[0] == "nvidia-smi":
        assert all(a.startswith(("--query-gpu=", "--format=")) for a in args[1:]), args
        return load("idle")["nvidia"]
    if args[0] == "systemctl":
        assert args[1] in READ_ONLY_VERBS, args
        return "active"
    if args[0] == "loginctl":
        assert args[1] in ("show-user", "show-session"), args
        return "2" if args[1] == "show-user" else "LockedHint=yes\nIdleHint=yes\nIdleSinceHintMonotonic=1"
    raise AssertionError(f"logger ran {args}")


def no_network(*a, **k):
    raise OSError("no network in tests")


with tempfile.TemporaryDirectory() as tmp, patch.multiple(he, **traps), patch.object(he, "_run", read_only_run), \
        patch.object(he, "cc_get", no_network), patch.object(he.LOOPBACK, "open", no_network), \
        patch.object(he, "ARBITER_ROOT", pathlib.Path(tmp)), patch.object(he.os, "nice", lambda n: None), \
        patch.object(he, "time", type("T", (), {"time": staticmethod(time.time), "sleep": staticmethod(lambda s: None),
                                                 "monotonic": staticmethod(time.monotonic)})()), \
        redirect_stdout(io.StringIO()):
    (pathlib.Path(tmp) / "status").write_text("idle\n")
    assert he.main(["watch", "--shadow", "--count", "2", "--session-user", "nobody-test",
                    "--log", str(pathlib.Path(tmp) / "live.jsonl")]) == 0
    live = [json.loads(x) for x in (pathlib.Path(tmp) / "live.jsonl").read_text().splitlines()]
    assert len(live) == 2 and live[0]["use"] == "locked" and live[0]["gpu"]["w"] is not None
    assert live[1]["interval_s"] <= 2 * 10.0  # real elapsed time, capped at twice the planned interval
assert any(a[0] == "nvidia-smi" for a in ran) and any(a[0] == "loginctl" for a in ran)

# Netdata can answer null for a dimension; that row is not a reading and must not crash the logger (1 Jan 2027).
_nul = {"netdata": {"labels": ["time", "user", "system", "iowait"], "data": [[1000.0, 10.0, None, 1.0]]},
        "proc_stat": [[0, 0, 0, 90, 0, 0, 0, 0], [10, 0, 0, 180, 0, 0, 0, 0]]}
_u = he.parse_cpu_util(_nul, 1001.0)
assert _u["value"] == 10.0 and "/proc/stat" in _u["source"], _u
_u = he.parse_cpu_util({"netdata": _nul["netdata"]}, 1001.0)
assert _u["value"] is None, _u

print("helix-environment: all offline tests passed")
