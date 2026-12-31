#!/usr/bin/env python3
"""Regenerate the helix-environment scenario fixtures from the redacted live idle capture.

base-live-idle.json is real Helix provider output captured read-only on 2026-12-29
(commissioning device and profile UIDs and the GPU UUID removed; revision replaced).
Every other fixture is SYNTHETIC: the base with scenario values substituted. They are
offline test inputs, never evidence of how Helix actually behaves under that load.

    python3 tests/fixtures/helix-environment/generate.py
"""
from __future__ import annotations

import copy
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
BASE = json.loads((HERE / "base-live-idle.json").read_text())
NV = ("name", "driver", "draw", "limit", "enforced", "default", "min", "max", "temp", "util", "clock", "fan",
      "pstate", "reasons")


def nvidia(**changes: object) -> str:
    fields = dict(zip(NV, [p.strip() for p in BASE["nvidia"].split(",")]))
    fields.update({k: str(v) for k, v in changes.items()})
    return ", ".join(fields[k] for k in NV)


def scenario(name: str, description: str, *, arbiter: str = "idle", cpu: float | None = None, tctl: float | None = None,
             fans: tuple[int, int] | None = None, nv: dict | None = None, cpu_age: float = 1.0, t: float = 0.0,
             busiest: float | None = None, **overrides: object) -> dict:
    raw = copy.deepcopy(BASE)
    raw["now"] = BASE["now"] + t
    raw["name"] = name
    raw["description"] = description
    raw["synthetic"] = name != "idle"
    raw["arbiter"]["status"] = arbiter
    row = raw["cpu_util"]["netdata"]["data"][0]
    row[0] = raw["now"] - cpu_age
    if cpu is not None:
        labels = raw["cpu_util"]["netdata"]["labels"]
        for i, label in enumerate(labels[1:], 1):
            row[i] = 0.0
        row[labels.index("user")] = round(cpu * 0.85, 2)
        row[labels.index("system")] = round(cpu * 0.15, 2)
    k10 = raw["hwmon"]["k10temp"][0]
    if tctl is not None:
        k10["temp1_input"] = str(int(tctl * 1000))
        k10["temp3_input"] = str(int((tctl - 4) * 1000))
    if fans is not None:
        raw["hwmon"]["nct6798"][0]["fan1_input"] = str(fans[0])
        raw["hwmon"]["nct6798"][0]["fan2_input"] = str(fans[1])
    if nv is not None:
        raw["nvidia"] = nvidia(**nv)
    if busiest is not None:
        # 16 logical CPUs: one at the busiest value, the rest spread around the total.
        base = cpu if cpu is not None else 10.0
        raw["cpu_cores"] = [round(busiest, 1)] + [round(max(0.0, min(100.0, base + (i % 5) - 2)), 1) for i in range(15)]
    raw.update(overrides)
    if arbiter is None:
        raw["arbiter"] = None
    return raw


GAME = dict(draw="352.40", temp="71", util="99", clock="2730", fan="55", pstate="P0", reasons="0x0000000000000004")
BUILD = dict(draw="31.20", temp="44", util="3", clock="1100", fan="0", pstate="P5", reasons="0x0000000000000001")


# CoolerControl 5.1.2 reader input. The handshake answer is REAL (one unauthenticated loopback GET /handshake on
# Helix, 2026-12-30). Every authenticated body below is SYNTHETIC, shaped like the daemon's documented GET
# responses (/status: per-device status_history, oldest first; /devices: info.channels/info.temps keyed by name;
# /modes-active: current_mode_uid; /devices/{uid}/settings: per-channel settings). No token was used to make them.
CC_NOW_ISO = "2026-12-29T08:02:20+00:00"  # BASE["now"] - 1 s
CC_HWMON_UID = "synthetic-nct6798-uid"
CC_AIO_UID = "synthetic-aio-uid"
CC_READS = {
    "/status": {"http": 200, "body": {"devices": [
        {"type": "Hwmon", "type_index": 1, "uid": CC_HWMON_UID, "status_history": [
            {"timestamp": CC_NOW_ISO, "temps": [{"name": "temp1", "temp": 31.0}],
             "channels": [{"name": "fan1", "rpm": 1229, "duty": 50.2, "freq": None, "watts": None},
                          {"name": "fan2", "rpm": 1026, "duty": 50.2, "freq": None, "watts": None}]}]},
        {"type": "Liquidctl", "type_index": 1, "uid": CC_AIO_UID, "status_history": [
            {"timestamp": CC_NOW_ISO, "temps": [{"name": "liquid", "temp": 29.4}],
             "channels": [{"name": "pump", "rpm": 2400, "duty": 60.0, "freq": None, "watts": None}]}]}]}},
    "/modes-active": {"http": 200, "body": {"current_mode_uid": "synthetic-mode-quiet", "previous_mode_uid": None}},
    "/modes": {"http": 200, "body": {"modes": [{"uid": "synthetic-mode-quiet", "name": "Quiet"}]}},
    "/devices": {"http": 200, "body": {"devices": [
        {"uid": CC_HWMON_UID, "name": "nct6798", "type": "Hwmon", "type_index": 1,
         "info": {"channels": {"fan1": {"label": "fan1"}, "fan2": {"label": "fan2"}},
                  "temps": {"temp1": {"label": "SYSTIN"}}}},
        {"uid": CC_AIO_UID, "name": "Synthetic AIO", "type": "Liquidctl", "type_index": 1,
         "info": {"channels": {"pump": {"label": "Pump"}}, "temps": {"liquid": {"label": "Liquid"}}}}]}},
    "/profiles": {"http": 200, "body": {"profiles": [{"uid": "synthetic-profile-cpu", "name": "Helix CPU curve"}]}},
    f"/devices/{CC_HWMON_UID}/settings": {"http": 200, "body": {"settings": [
        {"channel_name": "fan1", "profile_uid": "synthetic-profile-cpu", "speed_fixed": None},
        {"channel_name": "fan2", "profile_uid": "synthetic-profile-cpu", "speed_fixed": None}]}},
    f"/devices/{CC_AIO_UID}/settings": {"http": 200, "body": {"settings": [
        {"channel_name": "pump", "profile_uid": None, "speed_fixed": 60}]}},
}
CC_HANDSHAKE = {"unit": "active", "http": 200, "handshake": {"shake": True}}


def write(name: str, data: dict) -> None:
    (HERE / f"{name}.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def main() -> None:
    write("idle", scenario("idle", "The live idle capture unchanged (real, redacted)."))
    write("gpu-bound-play", scenario("gpu-bound-play", "Wrapped game; GPU at its 360 W cap, software power cap active.",
                                     arbiter="gaming", cpu=32, tctl=74, fans=(1350, 1290), nv=GAME, busiest=70))
    write("cpu-heavy-build", scenario("cpu-heavy-build", "Large compile; all cores busy, GPU idle.",
                                      cpu=96, tctl=88, fans=(1420, 1330), nv=BUILD, busiest=100))
    write("mixed-load", scenario("mixed-load", "Compile plus a GPU-heavy load at the cap.",
                                 cpu=78, tctl=86, fans=(1420, 1330), busiest=95,
                                 nv=dict(GAME, draw="348.00", util="88", reasons="0x0000000000000004")))
    write("missing-meter", scenario("missing-meter", "GPU busy but board power not reported; no wall meter.",
                                    arbiter="gaming", cpu=30, tctl=72, nv=dict(GAME, draw="[N/A]"), busiest=65))
    write("stale-sensors", scenario("stale-sensors", "GPU sample and Netdata CPU sample both two minutes old.",
                                    arbiter="gaming", cpu=30, tctl=72, nv=GAME, cpu_age=120, busiest=65,
                                    ages={"nvidia": 120.0, "hwmon": 120.0}))
    write("coolercontrol-disconnected", scenario(
        "coolercontrol-disconnected", "coolercontrold stopped; board fans left in manual duty.",
        cpu=20, tctl=70, coolercontrol={"unit": "inactive", "error": "[Errno 111] Connection refused"}))
    write("coolercontrol-readonly", scenario(
        "coolercontrol-readonly", "Idle with an owner-provided read-only CoolerControl token: fan, pump and coolant"
        " readings plus the active mode (synthetic API bodies; real handshake).",
        coolercontrol={**CC_HANDSHAKE, "token": "configured", "reads": CC_READS}))
    write("coolercontrol-token-unconfigured", scenario(
        "coolercontrol-token-unconfigured", "Daemon up, credential-free handshake only, no token configured.",
        coolercontrol={**CC_HANDSHAKE, "token": "unconfigured"}))
    write("coolercontrol-token-rejected", scenario(
        "coolercontrol-token-rejected", "Token configured but CoolerControl answers 401 (expired or deleted).",
        coolercontrol={**CC_HANDSHAKE, "token": "configured", "reads": {"/status": {"http": 401}}}))
    write("coolercontrol-stale", scenario(
        "coolercontrol-stale", "Readings present but CoolerControl's latest status entry is two minutes old.",
        coolercontrol={**CC_HANDSHAKE, "token": "configured", "reads": {
            **CC_READS, "/status": {"http": 200, "body": {"devices": [
                {**d, "status_history": [{**d["status_history"][0], "timestamp": "2026-12-29T08:00:21+00:00"}]}
                for d in CC_READS["/status"]["body"]["devices"]]}}}}))
    write("gaming-cpu-limited", scenario(
        "gaming-cpu-limited", "Main-thread-bound game: one core saturated, total CPU low, GPU 72% well below its cap,"
        " with a transient sw_power_cap event.", arbiter="gaming", cpu=22, busiest=98, tctl=73, fans=(1300, 1240),
        nv=dict(GAME, draw="215.00", util="72", reasons="0x0000000000000004")))
    write("gpu-busy-below-cap", scenario(
        "gpu-busy-below-cap", "GPU 75% busy at 200 W, well below its cap, CPU light; sw_power_cap event reported.",
        cpu=15, busiest=40, tctl=66, nv=dict(GAME, draw="200.00", util="75", reasons="0x0000000000000004")))
    write("cpu-heavy-gpu-drawing", scenario(
        "cpu-heavy-gpu-drawing", "CPU-heavy work while the GPU draws near its cap at low utilisation (guard isolation).",
        cpu=96, busiest=100, tctl=88, nv=dict(GAME, draw="345.00", util="30")))
    write("provider-hang", scenario("provider-hang", "nvidia-smi and CoolerControl never answer.",
                                    nvidia={"_hang": 30}, coolercontrol={"_hang": 30}))
    write("missing-everything", scenario("missing-everything", "No arbiter, no GPU, no Netdata, no hwmon, no report.",
                                         arbiter=None, nvidia={"_error": "nvidia-smi: not found"},
                                         cpu_util=None, hwmon=None, cpufreq=None, commissioning=None))

    # Traces for offline replay: 30-second samples.
    build = []
    for i in range(16):
        # A shader-compile-like GPU blip at i=7 and a cooler moment at i=12; still CPU-bound throughout.
        util = "41" if i == 7 else "2"
        draw = "96.0" if i == 7 else f"{28 + (i % 4) * 3:.1f}"
        build.append(scenario(f"trace-cpu-build-{i:02d}", "CPU-bound build trace", cpu=99 - (i % 5) - (20 if i == 12 else 0),
                              tctl=86 + (i % 3), fans=(1400, 1320), t=30 * i, busiest=100,
                              nv=dict(BUILD, util=util, draw=draw)))
    write("trace-cpu-build", {"name": "trace-cpu-build", "synthetic": True, "samples": build})
    play = [scenario(f"trace-gpu-play-{i:02d}", "GPU-bound play trace", arbiter="gaming", cpu=30, tctl=74,
                     fans=(1350, 1290), t=30 * i, nv=GAME, busiest=70) for i in range(24)]
    write("trace-gpu-play", {"name": "trace-gpu-play", "synthetic": True, "samples": play})
    # A CPU-limited game over time: the sw_power_cap event and GPU load come and go, draw stays well below the cap.
    limited = [scenario(f"trace-gaming-cpu-limited-{i:02d}", "CPU-limited game trace", arbiter="gaming", cpu=20 + i % 4,
                        busiest=95 + i % 5, tctl=73, t=30 * i,
                        nv=dict(GAME, draw=f"{200 + (i % 4) * 12:.2f}", util=str(65 + (i % 4) * 5),
                                reasons="0x0000000000000004" if i % 3 == 0 else "0x0000000000000000"))
               for i in range(12)]
    write("trace-gaming-cpu-limited", {"name": "trace-gaming-cpu-limited", "synthetic": True, "samples": limited})


if __name__ == "__main__":
    main()
