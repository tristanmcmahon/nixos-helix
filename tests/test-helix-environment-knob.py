#!/usr/bin/env python3
"""Offline tests for the helix-environment knob actuation adapter (hamLife #831, increment 1).

Never touches Helix: every input is a fixture under tests/fixtures/helix-environment, and the
actuation adapter runs against a fake command runner. No subprocess, network or sysfs access.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
import sys
import tempfile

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


gpu_raw = load("gpu-bound-play")

# --- knob adapter: dry run executes nothing; --apply targets exactly the reviewed unit and verifies
def never(args):
    raise AssertionError(f"dry run executed {args}")

with tempfile.TemporaryDirectory() as tmp:
    state = pathlib.Path(tmp) / "knob.json"
    log = pathlib.Path(tmp) / "journal.jsonl"
    snap = snap_of(gpu_raw)
    r = he.knob_set(snap, "quiet", None, False, None, runner=never, state_path=state, journal_path=log)
    assert r["command"] == ["systemctl", "start", "helix-gpu-power-limit@300.service"] and not r["applied"]
    assert not state.exists() and not log.exists()

    calls: list[list[str]] = []
    limit = {"w": 360.0}

    def fake(args):
        calls.append(args)
        assert "-pl" not in args, "the adapter must never set limits itself"
        if args[0] == "nvidia-smi":
            assert args[1] == "--query-gpu=power.limit,enforced.power.limit"
            return f"{limit['w']:.2f}, {limit['w']:.2f}"
        if args[:2] == ["systemctl", "start"]:
            inst = args[2].split("@")[1].split(".")[0]
            limit["w"] = 360.0 if inst == "default" else float(inst)
            return ""
        raise AssertionError(args)

    r = he.knob_set(snap, "quiet", None, True, 3600, runner=fake, state_path=state, journal_path=log, now=1000.0)
    assert r["applied"] and r["verified"] and r["readback_w"] == [300.0, 300.0], r
    assert ["systemctl", "start", "helix-gpu-power-limit@300.service"] in calls
    k = he.load_knob(state)
    assert k["previous_w"] == 360.0 and k["mode"] == "quiet" and k["override_until"] == 4600.0
    r = he.knob_set(snap, "manual", 275, True, None, runner=fake, state_path=state, journal_path=log)
    assert r["verified"] and he.load_knob(state)["previous_w"] == 360.0  # prior owner state kept, not overwritten
    r = he.knob_set(snap, "restore", None, True, None, runner=fake, state_path=state, journal_path=log)
    assert calls[-2] == ["systemctl", "start", "helix-gpu-power-limit@360.service"] and r["verified"]
    assert he.load_knob(state)["previous_w"] is None
    r = he.knob_set(snap, "stock", None, True, None, runner=fake, state_path=state, journal_path=log)
    assert ["systemctl", "start", "helix-gpu-power-limit@default.service"] in calls and r["verified"]
    assert len(log.read_text().splitlines()) == 4

    # readback mismatch is recorded, never reported as success
    def ignoring(args):
        return "360.00, 360.00" if args[0] == "nvidia-smi" else ""
    r = he.knob_set(snap, "quiet", None, True, None, runner=ignoring, state_path=state, journal_path=log)
    assert r["applied"] and not r["verified"]
    assert json.loads(log.read_text().splitlines()[-1])["outcome"] == "readback mismatch"

    # refusals
    for mode, watts in (("adaptive", None), ("target-fps", None), ("manual", None), ("manual", 345)):
        assert "refused" in he.knob_set(snap, mode, watts, True, None, runner=never, state_path=state)["plan"], mode
    empty = pathlib.Path(tmp) / "empty.json"
    assert "refused" in he.knob_set(snap, "restore", None, True, None, runner=never, state_path=empty)["plan"]
    no_gpu = snap_of(load("missing-everything"))
    assert "refused" in he.knob_set(no_gpu, "quiet", None, True, None, runner=never, state_path=state)["plan"]

    # a different card is refused; recorded state is never reapplied to another device
    other = copy.deepcopy(snap)
    other["gpu"]["name"] = "NVIDIA GeForce RTX 4090"
    assert "not the designated" in he.knob_set(other, "quiet", None, True, None, runner=never, state_path=state)["plan"]["refused"]
    he.save_knob({"schema": he.KNOB_SCHEMA, "previous_w": 345.0, "device": "Some Other GPU"}, state)
    assert "never reapplied" in he.knob_set(snap, "restore", None, True, None, runner=never, state_path=state)["plan"]["refused"]
    he.save_knob({"schema": he.KNOB_SCHEMA, "previous_w": 400.0, "device": he.DESIGNATED_GPU}, state)
    plan = he.plan_knob(snap, "restore", None, he.load_knob(state))
    assert plan["instance"] == "default" and plan["target_w"] == 360.0, plan

    # a knob record that no longer matches the card (e.g. after reboot) is shown as not in effect
    he.save_knob({"schema": he.KNOB_SCHEMA, "mode": "quiet", "applied_w": 300.0, "requested_w": 300, "previous_w": 360.0}, state)
    raw = copy.deepcopy(gpu_raw)
    raw["knob"] = he.load_knob(state)
    s2 = snap_of(raw)
    assert s2["knob"]["in_effect"] is False and s2["control_owner"]["gpu_power_limit"] == "driver default (stock)"
    view = he.render_knob(s2, raw["knob"], he.decide(s2, "quiet", None, he.FixtureSource(raw).now()))
    assert "NOT IN EFFECT" in view, view

    # release ends the override in shared state only
    assert he.knob_release(state)["released"] and he.load_knob(state)["mode"] == "released"

print("helix-environment knob: all offline tests passed")
