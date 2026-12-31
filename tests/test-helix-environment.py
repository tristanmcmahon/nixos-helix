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
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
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

print("helix-environment: all offline tests passed")
