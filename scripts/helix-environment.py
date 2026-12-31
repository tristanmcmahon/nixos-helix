#!/usr/bin/env python3
"""Read-only Helix workstation power and cooling snapshot, with a shadow policy engine.

hamLife #831, first build ticket. This is an on-demand foreground tool, not a
daemon: every command takes one bounded sample of signals Helix already exposes
and exits (``watch`` repeats that in the foreground until interrupted). It never
writes to hardware. The only path that can change anything is ``knob ... --apply``,
which delegates to the separately reviewed ``helix-gpu-power-limit@<N>.service``
root unit (not part of this change) and is never run by automation.

Sources, all read-only and each bounded by its own timeout plus an overall
deadline, so a hung provider can only make its own section ``unavailable``:

* workload: the resource arbiter's ``/run/helix-resources/status`` (docs/resource-arbitration.md);
* CPU: utilisation from the existing loopback Netdata child (``system.cpu``),
  falling back to a short ``/proc/stat`` delta; k10temp Tctl/Tccd; cpufreq; PSI;
* GPU: one ``nvidia-smi --query-gpu`` call (load, temperature, board power,
  requested/enforced/default/min/max limits, clock, fan duty, throttle reasons);
* fans: nct6798 hwmon RPM and pwm mode, identified only by the existing fan
  commissioning report (scripts/helix-fan-commission.py);
* CoolerControl: reachability via its credential-free ``GET /handshake``; fan RPM/duty,
  temperatures and the active mode only when the owner has provided a READ-ONLY access
  token file (see ``load_cc_token``). Requests are GET-only, to a fixed allowlist of
  loopback paths, through ``cc_get``; the tool never writes to CoolerControl;
* power: what is measured is listed with its source and coverage. Wall power and
  CPU package power are reported unavailable, never inferred from the GPU reading.

A value that cannot be read is ``unavailable``; a reading older than its freshness
bound is ``stale``; a conclusion that cannot be drawn safely is ``unknown``.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as _dt
import fcntl
import hashlib
import json
import math
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

SNAPSHOT_SCHEMA = "helix-environment.snapshot/v1"
DECISION_SCHEMA = "helix-environment.decision/v1"
KNOB_SCHEMA = "helix-environment.knob/v1"

ARBITER_ROOT = pathlib.Path("/run/helix-resources")
STATE_DIR = pathlib.Path(os.environ.get("XDG_STATE_HOME", pathlib.Path.home() / ".local/state")) / "helix"
COMMISSIONING_REPORT = STATE_DIR / "fan-commissioning.json"
KNOB_STATE = STATE_DIR / "environment/knob.json"
KNOB_JOURNAL = STATE_DIR / "environment/journal.jsonl"
JOURNAL_LIMIT = 500
REVISION_FILE = pathlib.Path("/run/current-system/etc/helix/configuration-revision")
# The GPU power limit is volatile, so a knob record only describes the boot it was made in.
BOOT_ID_FILE = pathlib.Path("/proc/sys/kernel/random/boot_id")


def read_boot_id() -> str | None:
    try:
        return BOOT_ID_FILE.read_text().strip() or None
    except OSError:
        return None


def knob_in_effect(knob: dict[str, Any], requested: float | None, boot_id: str | None) -> bool:
    """The knob's own change still holds: same boot (the limit is volatile) and the same limit on the card.

    A record from another boot, or one whose boot cannot be confirmed, is never in effect.
    """
    if knob.get("applied_w") is None or requested is None or knob.get("applied_w") != requested:
        return False
    return knob.get("boot_id") is not None and boot_id is not None and knob.get("boot_id") == boot_id
NETDATA = "http://127.0.0.1:19999"
COOLERCONTROL = "http://127.0.0.1:11987"
# Optional, owner-provided CoolerControl access token, created in the CoolerControl UI with Write Access OFF
# (read-only). Absent means unconfigured: only the credential-free handshake is used. Must be a regular file
# owned by the user with mode 0600; its contents are never logged, printed or stored in a snapshot.
CC_TOKEN_FILE = pathlib.Path(os.environ.get("HELIX_COOLERCONTROL_TOKEN_FILE") or (
    pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "helix/coolercontrol-readonly.token"))
# The only CoolerControl requests this tool can make: GET, to these loopback paths (plus one device's settings).
CC_READ_PATHS = ("/handshake", "/status", "/devices", "/modes-active", "/modes", "/profiles")
CC_UID = re.compile(r"[A-Za-z0-9_-]{1,128}")
CC_SETTINGS_PATH = re.compile(r"/devices/[A-Za-z0-9_-]{1,128}/settings")
CC_HANDSHAKE_BODY = {"shake": True}  # what coolercontrold answers; anything else gets no token
CC_HTTP_TIMEOUT_S = 1.0    # per read, and never more than what is left of the budget
CC_BUDGET_S = 2.5          # every CoolerControl read, from provider start; later reads are skipped, not waited for
CC_MAX_BODY = 8 * 1024 * 1024
CC_MAX_DEVICES = 8
HWMON = pathlib.Path("/sys/class/hwmon")

# Approved discrete caps (#831, increment 1). Clamped to what the card reports and to
# the actuation unit's own bounds (helix.gpuPowerLimit.minWatts/maxWatts, defaults 250/360).
CAPS = (360, 330, 300, 275, 250)
UNIT_MIN_W, UNIT_MAX_W = 250, 360
ACTUATION_UNIT = "helix-gpu-power-limit@{}.service"
# The one designated card the actuation unit targets (nvidia-smi -i 0). The knob refuses anything else.
DESIGNATED_GPU = "NVIDIA GeForce RTX 5080"

# Provisional, UNCALIBRATED profile caps. Balanced and Quiet must be nominated by the
# measured calibration (increment 2: >=97% and >=90% of baseline FPS); until then
# these placeholders are labelled as such everywhere they appear.
PROFILE_CAPS = {"balanced": 330, "quiet": 300}
PROFILES = ("stock", "restore", "manual", "balanced", "quiet", "target-fps", "adaptive")

PROVIDER_TIMEOUT_S = 3.0
DEADLINE_S = 5.0
NETDATA_STALE_S = 15.0
SAMPLE_STALE_S = 15.0
SETTLE_S = 120.0  # thermal settling: no second proposal within this long of a (simulated) change
GPU_TEMP_PROTECT_C = 83.0
# A lower cap only matters if board power is above it. Adaptive needs draw at least this far above the
# proposed step, in this many consecutive samples, before it models a step (a transient sw_power_cap
# event alone is not evidence that a cap binds).
BINDING_MARGIN_W = 10.0
BINDING_SAMPLES = 3
# A single saturated core with the GPU below 90% suggests a main-thread-bound game even when total CPU is low.
CORE_BUSY_PCT = 90.0
CPU_TEMP_HOT_C = 90.0

# NVML clocks event (throttle) reason bits.
THROTTLE_BITS = {
    0x1: "gpu_idle", 0x2: "applications_clocks", 0x4: "sw_power_cap", 0x8: "hw_slowdown",
    0x10: "sync_boost", 0x20: "sw_thermal", 0x40: "hw_thermal", 0x80: "hw_power_brake",
    0x100: "display_clocks",
}
NVIDIA_FIELDS = (
    "name", "driver_version", "power.draw", "power.limit", "enforced.power.limit",
    "power.default_limit", "power.min_limit", "power.max_limit", "temperature.gpu",
    "utilization.gpu", "clocks.gr", "fan.speed", "pstate", "clocks_throttle_reasons.active",
)


# ---------------------------------------------------------------- signals

def sig(value: Any, unit: str | None, source: str, status: str = "ok", age_s: float | None = None,
        note: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"value": value, "unit": unit, "source": source, "status": status}
    if age_s is not None:
        out["age_s"] = round(age_s, 1)
    if note:
        out["note"] = note
    return out


def unavailable(source: str, note: str, unit: str | None = None, status: str = "unavailable") -> dict[str, Any]:
    return sig(None, unit, source, status, note=note)


def ok(s: dict[str, Any] | None) -> bool:
    return bool(s) and s.get("status") == "ok" and s.get("value") is not None


def val(s: dict[str, Any] | None) -> Any:
    return s.get("value") if ok(s) else None


# ---------------------------------------------------------------- sources

# Loopback probes (Netdata, CoolerControl) never go through an environment proxy.
LOOPBACK = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: a bearer token must not leave the fixed loopback URL."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


CC_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


class CoolerControlRefused(ValueError):
    """A request outside the GET-only allowlist; raised before anything is sent."""


def cc_get(path: str, token: str | None = None, timeout: float = CC_HTTP_TIMEOUT_S) -> tuple[int, Any]:
    """The ONLY way this tool talks to CoolerControl: a GET to an allowlisted loopback path.

    There is deliberately no method or body parameter. Raises urllib.error.HTTPError for a
    non-2xx answer (including 3xx, which is never followed) and OSError when unreachable.
    """
    if path not in CC_READ_PATHS and not CC_SETTINGS_PATH.fullmatch(path):
        raise CoolerControlRefused(f"path not in the read allowlist: {path[:80]}")
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(COOLERCONTROL + path, headers=headers, method="GET")
    if request.get_method() != "GET" or request.data is not None or request.host != "127.0.0.1:11987":
        raise CoolerControlRefused("only a body-less GET to 127.0.0.1:11987 is allowed")
    with CC_OPENER.open(request, timeout=timeout) as response:
        body = response.read(CC_MAX_BODY + 1)
        if len(body) > CC_MAX_BODY:
            raise ValueError(f"{path} answer larger than {CC_MAX_BODY} bytes")
        return response.status, json.loads(body) if body else None


def load_cc_token(path: pathlib.Path | None = None) -> tuple[str | None, str]:
    """Read the owner's read-only token file, or explain why not. Never returns or logs file contents on error."""
    path = path or CC_TOKEN_FILE
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return None, "unconfigured"
    except OSError as error:
        return None, f"refused: token file unreadable ({type(error).__name__})"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            return None, "refused: token file must be a regular file you own with mode 0600"
        text = os.read(fd, 256).decode("ascii", errors="replace").strip()
    finally:
        os.close(fd)
    if not re.fullmatch(r"cc_[A-Za-z0-9-]{16,64}", text):
        return None, "refused: token file does not hold a CoolerControl access token (cc_...)"
    return text, "configured"


def _cc_slim_status(body: Any) -> Any:
    """Keep only each device's latest status entry (GET /status returns recent history, oldest first)."""
    if not isinstance(body, dict) or not isinstance(body.get("devices"), list):
        return body
    devices = []
    for d in body["devices"]:
        if isinstance(d, dict):
            history = d.get("status_history") if isinstance(d.get("status_history"), list) else []
            devices.append({**{k: v for k, v in d.items() if k != "status_history"}, "status_history": history[-1:]})
    return {"devices": devices}


class LiveSource:
    """Raw, read-only access to Helix. Every method may raise; the caller bounds it."""

    def __init__(self, timeout: float = PROVIDER_TIMEOUT_S) -> None:
        self.timeout = timeout

    def now(self) -> float:
        return time.time()

    def arbiter(self) -> dict[str, Any]:
        path = ARBITER_ROOT / "status"
        text = path.read_text().strip()
        return {"status": text, "mtime": path.stat().st_mtime,
                "daemon": _run(["systemctl", "is-active", "helix-resource-arbiter.service"], self.timeout, check=False)}

    def nvidia(self) -> str:
        return _run(["nvidia-smi", "--query-gpu=" + ",".join(NVIDIA_FIELDS), "--format=csv,noheader,nounits"],
                    self.timeout)

    def cpu_util(self) -> dict[str, Any]:
        url = f"{NETDATA}/api/v1/data?chart=system.cpu&after=-10&points=1&group=average&format=json"
        try:
            with LOOPBACK.open(url, timeout=min(self.timeout, 1.5)) as response:
                data = json.load(response)
            return {"netdata": data}
        except (OSError, ValueError) as error:
            first = _proc_stat()
            time.sleep(0.25)
            return {"netdata_error": str(error), "proc_stat": [first, _proc_stat()]}

    def hwmon(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for entry in sorted(HWMON.glob("hwmon*")):
            try:
                name = (entry / "name").read_text().strip()
            except OSError:
                continue
            values: dict[str, Any] = {}
            for f in entry.iterdir():
                if f.name.endswith(("_input", "_label", "_enable")) or (f.name.startswith("pwm") and f.name[3:].isdigit()):
                    try:
                        values[f.name] = f.read_text().strip()
                    except OSError:
                        pass
            out.setdefault(name, []).append(values)
        return out

    def cpufreq(self) -> dict[str, Any]:
        freqs = []
        for f in pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq"):
            try:
                freqs.append(int(f.read_text()))
            except (OSError, ValueError):
                pass
        try:
            psi: str | None = pathlib.Path("/proc/pressure/cpu").read_text()
        except OSError:
            psi = None  # a kernel without PSI must not blank the frequency reading
        return {"khz": freqs, "psi": psi}

    def cpu_cores(self) -> list[float]:
        """Busy percent per core over a 0.25 s /proc/stat delta (Netdata's total hides one saturated core)."""
        first = _proc_stat_cores()
        time.sleep(0.25)
        second = _proc_stat_cores()
        out = []
        for a, b in zip(first, second):
            total = sum(b[:8]) - sum(a[:8])
            idle = (b[3] + b[4]) - (a[3] + a[4])
            out.append(round(100.0 * (total - idle) / total, 1) if total > 0 else 0.0)
        return out

    def coolercontrol(self) -> dict[str, Any]:
        end = time.monotonic() + min(CC_BUDGET_S, self.timeout)  # the budget covers every read, from provider start
        unit = _run(["systemctl", "is-active", "coolercontrold.service"], self.timeout, check=False)
        out: dict[str, Any] = {"unit": unit}
        try:
            out["http"], out["handshake"] = cc_get("/handshake", timeout=max(0.1, min(1.5, end - time.monotonic())))
        except urllib.error.HTTPError as error:
            out["http"] = error.code
        except (OSError, ValueError) as error:
            out["error"] = str(getattr(error, "reason", error))[:160]
            return out
        # A credential goes only to a running coolercontrold that answered its own handshake. While the daemon is
        # down, another local process could listen on 11987; the unit check and the exact answer narrow that window
        # (the listener's owner cannot be verified without root).
        if not 200 <= out["http"] < 300:
            return out
        if unit != "active" or out.get("handshake") != CC_HANDSHAKE_BODY:
            if os.path.lexists(CC_TOKEN_FILE):  # existence only; the file is not opened
                out["token"] = "withheld: coolercontrold not active or its handshake not recognised"
            return out
        token, out["token"] = load_cc_token()
        if token is None:
            return out
        reads: dict[str, Any] = {}

        def read(path: str) -> dict[str, Any]:
            if time.monotonic() >= end:
                return {"error": "skipped: read budget spent"}
            try:
                code, body = cc_get(path, token, timeout=max(0.1, min(CC_HTTP_TIMEOUT_S, end - time.monotonic())))
                return {"http": code, "body": _cc_slim_status(body) if path == "/status" else body}
            except urllib.error.HTTPError as error:
                return {"http": error.code}
            except (OSError, ValueError) as error:  # the token is never part of these messages
                return {"error": type(error).__name__}

        for path in ("/status", "/modes-active", "/modes", "/devices", "/profiles"):
            reads[path] = read(path)
            if reads[path].get("http") in (401, 403):
                break  # token rejected or expired: stop, never retry with anything else
        status = (reads.get("/status") or {}).get("body") or {}
        fan_devices = [d.get("uid") for d in status.get("devices", []) if isinstance(d, dict) and d.get("uid")
                       and any(c.get("rpm") is not None or c.get("duty") is not None
                               for e in d.get("status_history", []) for c in e.get("channels", []) if isinstance(c, dict))]
        for uid in [u for u in fan_devices if isinstance(u, str) and CC_UID.fullmatch(u)][:CC_MAX_DEVICES]:
            reads[f"/devices/{uid}/settings"] = read(f"/devices/{uid}/settings")
        out["reads"] = reads
        return out

    def commissioning(self) -> dict[str, Any] | None:
        try:
            return json.loads(COMMISSIONING_REPORT.read_text())
        except FileNotFoundError:
            return None

    def revision(self) -> str | None:
        try:
            return REVISION_FILE.read_text().strip()[:12]
        except OSError:
            return None

    def knob(self) -> dict[str, Any] | None:
        return load_knob()

    def boot_id(self) -> str | None:
        return read_boot_id()


def _run(args: list[str], timeout: float, check: bool = True) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f"{args[0]} exited {result.returncode}: {result.stderr.strip()[:200]}")
    return result.stdout.strip()


def _proc_stat() -> list[int]:
    with open("/proc/stat") as handle:
        return [int(x) for x in handle.readline().split()[1:]]


def _proc_stat_cores() -> list[list[int]]:
    with open("/proc/stat") as handle:
        return [[int(x) for x in line.split()[1:]] for line in handle
                if line.startswith("cpu") and line[3:4].isdigit()]


class FixtureSource:
    """Replays raw provider readings from a fixture; ``None`` or an error marker means unavailable.

    A fixture key holding {"_error": "..."} raises; {"_hang": seconds} blocks, which is
    how the tests prove that a hung provider cannot stall a snapshot past its deadline.
    """

    def __init__(self, raw: dict[str, Any], hang_release: threading.Event | None = None) -> None:
        self.raw = raw
        self.release = hang_release or threading.Event()

    def _get(self, key: str) -> Any:
        value = copy.deepcopy(self.raw.get(key))
        if isinstance(value, dict) and "_hang" in value:
            self.release.wait(value["_hang"])
            raise TimeoutError(f"{key} hung")
        if isinstance(value, dict) and "_error" in value:
            raise RuntimeError(value["_error"])
        return value

    def now(self) -> float:
        return float(self.raw.get("now", 1_800_000_000))

    def arbiter(self): return self._get("arbiter")
    def nvidia(self): return self._get("nvidia")
    def cpu_util(self): return self._get("cpu_util")
    def hwmon(self): return self._get("hwmon")
    def cpufreq(self): return self._get("cpufreq")
    def cpu_cores(self): return self._get("cpu_cores")
    def coolercontrol(self): return self._get("coolercontrol")
    def commissioning(self): return self._get("commissioning")
    def revision(self): return self._get("revision")
    def knob(self): return self._get("knob")
    def boot_id(self): return self._get("boot_id")


PROVIDERS = ("arbiter", "nvidia", "cpu_util", "cpu_cores", "hwmon", "cpufreq", "coolercontrol", "commissioning",
             "revision", "knob", "boot_id")


def gather(source: Any, deadline: float = DEADLINE_S) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run every provider concurrently in daemon threads; never wait past ``deadline``.

    Daemon threads (not an executor) so that a provider still blocked at the deadline
    cannot delay process exit either.
    """
    results: dict[str, Any] = {}
    meta: dict[str, Any] = {}
    lock = threading.Lock()

    def worker(name: str) -> None:
        started = time.monotonic()
        try:
            value = getattr(source, name)()
            entry = {"status": "ok", "elapsed_s": round(time.monotonic() - started, 3)}
        except subprocess.TimeoutExpired:
            value, entry = None, {"status": "timeout", "elapsed_s": round(time.monotonic() - started, 3)}
        except FileNotFoundError as error:
            value, entry = None, {"status": "unavailable", "error": str(error)[:160]}
        except Exception as error:  # noqa: BLE001 - a provider failure must only blank its own section
            value, entry = None, {"status": "error", "error": f"{type(error).__name__}: {str(error)[:160]}"}
        with lock:
            results[name], meta[name] = value, entry

    threads = {name: threading.Thread(target=worker, args=(name,), daemon=True) for name in PROVIDERS}
    end = time.monotonic() + deadline
    for thread in threads.values():
        thread.start()
    for name, thread in threads.items():
        thread.join(max(0.0, end - time.monotonic()))
    with lock:
        for name in PROVIDERS:
            if name not in meta:
                meta[name] = {"status": "timeout", "elapsed_s": deadline, "error": "exceeded snapshot deadline"}
                results[name] = None
        return dict(results), dict(meta)


# ---------------------------------------------------------------- parsing

def _num(text: str | None) -> float | None:
    if text is None:
        return None
    text = str(text).strip()
    if not text or text.startswith("[") or text.upper() in ("N/A", "NOT SUPPORTED"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_nvidia(text: str | None, age_s: float | None = None) -> dict[str, Any]:
    src = "nvidia-smi --query-gpu"
    if not text:
        note = "nvidia-smi unavailable"
        return {"available": False, "note": note, **{k: unavailable(src, note) for k in (
            "utilisation_pct", "temperature_c", "board_power_w", "limit_requested_w", "limit_enforced_w",
            "limit_default_w", "limit_min_w", "limit_max_w", "clock_graphics_mhz", "fan_duty_pct")}}
    parts = [p.strip() for p in text.splitlines()[0].split(",")]
    raw = dict(zip(NVIDIA_FIELDS, parts))
    stale = age_s is not None and age_s > SAMPLE_STALE_S

    def field(key: str, unit: str, note: str | None = None) -> dict[str, Any]:
        number = _num(raw.get(key))
        if number is None:
            return unavailable(f"{src} {key}", f"{key} not reported ({raw.get(key, 'missing')})", unit)
        return sig(number, unit, f"{src} {key}", "stale" if stale else "ok", age_s, note)

    reasons_raw = raw.get("clocks_throttle_reasons.active", "")
    reasons: list[str] | None
    try:
        bits = int(reasons_raw, 16)
        reasons = [name for bit, name in THROTTLE_BITS.items() if bits & bit]
        unknown = bits & ~sum(THROTTLE_BITS)
        if unknown:
            reasons.append(f"unrecognised_0x{unknown:x}")
    except ValueError:
        reasons = None
    return {
        "available": True,
        "name": raw.get("name"),
        "driver": raw.get("driver_version"),
        "pstate": raw.get("pstate"),
        "utilisation_pct": field("utilization.gpu", "%"),
        "temperature_c": field("temperature.gpu", "C"),
        "board_power_w": field("power.draw", "W", "GPU board only, +/-5 W per NVIDIA"),
        "limit_requested_w": field("power.limit", "W"),
        "limit_enforced_w": field("enforced.power.limit", "W"),
        "limit_default_w": field("power.default_limit", "W"),
        "limit_min_w": field("power.min_limit", "W"),
        "limit_max_w": field("power.max_limit", "W"),
        "clock_graphics_mhz": field("clocks.gr", "MHz"),
        "fan_duty_pct": field("fan.speed", "%", "duty request, not RPM; GPU onboard fan control"),
        "throttle_reasons": reasons,
    }


def parse_cpu_util(raw: dict[str, Any] | None, now: float) -> dict[str, Any]:
    if not raw:
        return unavailable("netdata system.cpu | /proc/stat", "no CPU utilisation source answered", "%")
    data = raw.get("netdata")
    if data:
        labels, row = data["labels"], data["data"][0]
        busy = sum(v for k, v in zip(labels[1:], row[1:]) if k != "iowait" and not k.startswith("guest"))
        age = max(0.0, now - row[0])
        status = "stale" if age > NETDATA_STALE_S else "ok"
        return sig(round(busy, 1), "%", "netdata system.cpu (10 s average)", status, age)
    stats = raw.get("proc_stat")
    if stats and len(stats) == 2:
        a, b = stats
        idle = (b[3] + b[4]) - (a[3] + a[4])
        total = sum(b[:8]) - sum(a[:8])
        if total > 0:
            return sig(round(100.0 * (total - idle) / total, 1), "%", "/proc/stat 0.25 s delta (Netdata unavailable)")
    return unavailable("netdata system.cpu | /proc/stat", "CPU utilisation could not be computed", "%")


def _hw(hwmon: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    if not hwmon or not hwmon.get(name):
        return None
    return hwmon[name][0]


def parse_cpu(hwmon: dict[str, Any] | None, cpufreq: dict[str, Any] | None, util: dict[str, Any],
              age_s: float | None, cores: list[float] | None = None) -> dict[str, Any]:
    k10 = _hw(hwmon, "k10temp")
    stale = age_s is not None and age_s > SAMPLE_STALE_S
    temps: dict[str, Any] = {}
    for label_wanted, key in (("Tctl", "temperature_c"), ("Tccd1", "ccd_temperature_c")):
        temps[key] = unavailable("hwmon k10temp", f"{label_wanted} not exposed", "C")
        if k10:
            for k, v in k10.items():
                if k.endswith("_label") and v == label_wanted:
                    raw = k10.get(k.replace("_label", "_input"))
                    if _num(raw) is not None:
                        temps[key] = sig(_num(raw) / 1000.0, "C", f"hwmon k10temp {label_wanted}",
                                         "stale" if stale else "ok", age_s)
    freq = unavailable("cpufreq scaling_cur_freq", "cpufreq unavailable", "MHz")
    psi = unavailable("/proc/pressure/cpu", "PSI unavailable", "%")
    if cpufreq:
        khz = cpufreq.get("khz") or []
        if khz:
            freq = sig(round(sum(khz) / len(khz) / 1000.0), "MHz", "cpufreq scaling_cur_freq (mean of cores)")
        for line in (cpufreq.get("psi") or "").splitlines():
            if line.startswith("some"):
                psi = sig(float(line.split("avg10=")[1].split()[0]), "%", "/proc/pressure/cpu some avg10")
    return {
        "utilisation_pct": util,
        "busiest_core_pct": sig(max(cores), "%", "/proc/stat per-core 0.25 s delta (busiest core)") if cores
        else unavailable("/proc/stat per-core", "per-core load unavailable", "%"),
        **temps,
        "frequency_mhz": freq,
        "pressure_some_avg10": psi,
        "package_power_w": unavailable("powercap intel-rapl:0 energy_uj",
                                       "root-only on this kernel and not collected by Netdata; not estimated", "W"),
    }


def parse_fans(hwmon: dict[str, Any] | None, report: dict[str, Any] | None, gpu: dict[str, Any],
               cooler: dict[str, Any]) -> list[dict[str, Any]]:
    fans: list[dict[str, Any]] = []
    commissioned = {r.get("channel"): r for r in (report or {}).get("results", [])}
    skipped = {s.split("·")[-1].split(":")[0].strip(): s for s in (report or {}).get("skipped", []) if isinstance(s, str)}
    applied = bool((report or {}).get("applied"))
    nct = _hw(hwmon, "nct6798")
    if nct:
        for index in range(1, 8):
            rpm_raw = nct.get(f"fan{index}_input")
            if rpm_raw is None:
                continue
            channel = f"fan{index}"
            rpm = _num(rpm_raw)
            enable = nct.get(f"pwm{index}_enable")
            duty = _num(nct.get(f"pwm{index}"))
            mode = {"0": "full speed (no control)", "1": "manual (software-written duty)", "2": "thermal cruise",
                    "5": "firmware Smart Fan IV"}.get(str(enable), f"pwm_enable={enable}" if enable else "unknown")
            if channel in commissioned:
                identity = "commissioned motherboard fan; CPU/case role not identified"
            elif channel in skipped:
                identity = "excluded by commissioning: " + skipped[channel].split(":", 1)[1].strip()
            else:
                identity = "not in commissioning report"
            if str(enable) == "1" and channel in commissioned and applied:
                owner = "CoolerControl (inferred: commissioned channel in manual duty)" if cooler.get("unit") == "active" \
                    else "unknown: manual duty but coolercontrold not active"
            elif str(enable) == "1":
                owner = "unknown software writer (inferred from manual duty)"
            elif str(enable) == "5":
                owner = "board firmware (inferred from pwm mode)"
            else:
                owner = "unknown"
            fans.append({
                "channel": f"nct6798/{channel}",
                "rpm": sig(rpm, "RPM", f"hwmon nct6798 {channel}_input") if rpm is not None
                else unavailable(f"hwmon nct6798 {channel}_input", "unreadable", "RPM"),
                "spinning": None if rpm is None else rpm > 0,
                "duty_pct": round(duty * 100 / 255) if duty is not None else None,
                "mode": mode,
                "owner": owner,
                "identity": identity,
                "commissioned_high_rpm": commissioned.get(channel, {}).get("high_rpm"),
            })
    else:
        fans.append({"channel": "nct6798/*", "rpm": unavailable("hwmon nct6798", "motherboard fan controller not visible", "RPM"),
                     "spinning": None, "duty_pct": None, "mode": "unknown", "owner": "unknown", "identity": "unknown"})
    fans.append({
        "channel": "gpu/onboard",
        "rpm": unavailable("nvidia-smi", "the driver reports fan duty, not RPM", "RPM", status="unsupported"),
        "spinning": None if not ok(gpu.get("fan_duty_pct")) else val(gpu["fan_duty_pct"]) > 0,
        "duty_pct": val(gpu.get("fan_duty_pct")),
        "mode": "GPU firmware fan curve",
        "owner": "GPU firmware (left intact)",
        "identity": "GPU onboard fans",
    })
    return fans


COOLANT_WORDS = ("liquid", "coolant", "water")
CC_READINGS_NOTE = "CoolerControl readings only: the governor never writes to CoolerControl or acts on cooling"


def _cc_body(reads: dict[str, Any], path: str) -> Any:
    entry = reads.get(path) or {}
    return entry.get("body") if isinstance(entry.get("http"), int) and 200 <= entry["http"] < 300 else None


def _cc_age(timestamp: Any, now: float) -> float | None:
    try:
        return max(0.0, now - _dt.datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


def parse_cooler(raw: dict[str, Any] | None, meta: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """CoolerControl reachability and readings. A malformed answer blanks only the readings, never the snapshot."""
    try:
        return _parse_cooler(raw, meta, now)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as error:
        unit = raw.get("unit", "unknown") if isinstance(raw, dict) else "unknown"
        return {"mode": unavailable("CoolerControl GET /modes-active", "malformed answer"), "fans": [], "temps": [],
                "readings": "unavailable", "note": CC_READINGS_NOTE, "unit": unit if isinstance(unit, str) else "unknown",
                "api": f"malformed CoolerControl answer ({type(error).__name__})", "status": "degraded",
                "access": "unknown: answer could not be read"}


def _parse_cooler(raw: Any, meta: dict[str, Any], now: float | None) -> dict[str, Any]:
    base = {"mode": unavailable("CoolerControl GET /modes-active", "no readings"), "fans": [], "temps": [],
            "readings": "unavailable", "note": CC_READINGS_NOTE}
    if raw is None:
        return {**base, "unit": "unknown", "api": f"unavailable ({meta.get('status')})", "status": "unavailable",
                "access": "none"}
    if not isinstance(raw, dict):
        raise TypeError("provider answer is not an object")
    unit = raw.get("unit") or "unknown"
    if "http" not in raw:
        return {**base, "unit": unit, "api": f"unreachable: {raw.get('error', 'no answer')}", "status": "disconnected",
                "access": "none"}
    code = raw["http"]
    api = "reachable; authentication required (no credentials used, read-only probe)" if code in (401, 403) \
        else "reachable (credential-free handshake)" if 200 <= code < 300 else f"reachable (HTTP {code})"
    status = "ok" if unit == "active" else "degraded"
    token = raw.get("token", "unconfigured")
    reads = raw.get("reads") or {}
    if not isinstance(reads, dict) or not isinstance(code, int):
        raise TypeError("reads or handshake status malformed")
    if token == "unconfigured":
        access = "none: no read-only token configured; readings need one (credential-free handshake only)"
    elif token != "configured":
        access = f"none: {token}"
    elif any((r or {}).get("http") in (401, 403) for r in reads.values()):
        access = "token rejected by CoolerControl (expired, deleted or wrong); readings unavailable"
    else:
        access = "owner-provided read-only token (GET only)"
    out = {**base, "unit": unit, "api": api, "status": status, "access": access}
    now = time.time() if now is None else now

    names = {}
    labels: dict[tuple[str, str], str] = {}
    for d in (_cc_body(reads, "/devices") or {}).get("devices", []) or []:
        if not isinstance(d, dict):
            continue
        names[d.get("uid")] = d.get("name") or d.get("uid")
        info = d.get("info") or {}
        for kind in ("channels", "temps"):
            for key, spec in (info.get(kind) or {}).items():
                if isinstance(spec, dict) and spec.get("label"):
                    labels[(d.get("uid"), key)] = str(spec["label"])
    profiles = {p.get("uid"): p.get("name") for p in (_cc_body(reads, "/profiles") or {}).get("profiles", []) or []
                if isinstance(p, dict)}
    settings: dict[tuple[str, str], str] = {}
    for path, entry in reads.items():
        if path.startswith("/devices/") and path.endswith("/settings"):
            uid = path[len("/devices/"):-len("/settings")]
            for s in (_cc_body(reads, path) or {}).get("settings", []) or []:
                if not isinstance(s, dict) or not s.get("channel_name"):
                    continue
                if s.get("profile_uid"):
                    setting = f"profile {profiles.get(s['profile_uid']) or 'unnamed'}"
                elif s.get("speed_fixed") is not None:
                    setting = f"fixed {s['speed_fixed']}%"
                else:
                    setting = "device default"
                settings[(uid, s["channel_name"])] = setting

    status_body = _cc_body(reads, "/status")
    if isinstance(status_body, dict):
        for d in status_body.get("devices", []) or []:
            if not isinstance(d, dict) or not d.get("status_history"):
                continue
            uid, latest = d.get("uid"), d["status_history"][-1]
            age = _cc_age(latest.get("timestamp"), now)
            fresh = "ok" if age is not None and age <= SAMPLE_STALE_S else "stale"
            device = names.get(uid) or uid or "unknown"
            src = f"CoolerControl GET /status ({device})"
            for c in latest.get("channels", []) or []:
                if not isinstance(c, dict) or (c.get("rpm") is None and c.get("duty") is None):
                    continue
                key = (uid, c.get("name"))
                out["fans"].append({
                    "device": device, "channel": c.get("name"), "label": labels.get(key),
                    "rpm": sig(c["rpm"], "RPM", src, fresh, age) if c.get("rpm") is not None
                    else unavailable(src, "no RPM reading", "RPM"),
                    "duty_pct": sig(c["duty"], "%", src, fresh, age) if c.get("duty") is not None
                    else unavailable(src, "no duty reading", "%"),
                    "setting": settings.get(key),
                })
            for temp in latest.get("temps", []) or []:
                if not isinstance(temp, dict) or temp.get("temp") is None:
                    continue
                label = labels.get((uid, temp.get("name")))
                words = f"{temp.get('name')} {label or ''}".lower()
                out["temps"].append({"device": device, "name": temp.get("name"), "label": label,
                                     "coolant": any(w in words for w in COOLANT_WORDS),
                                     "temp_c": sig(temp["temp"], "C", src, fresh, age)})
        out["readings"] = "ok"
    active = _cc_body(reads, "/modes-active")
    if isinstance(active, dict):
        uid = active.get("current_mode_uid")
        modes = {m.get("uid"): m.get("name") for m in (_cc_body(reads, "/modes") or {}).get("modes", []) or []
                 if isinstance(m, dict)}
        out["mode"] = sig(modes.get(uid) or ("unnamed mode" if uid else "none active"), None,
                          "CoolerControl GET /modes-active")
    return out


def cooling_readings(snap: dict[str, Any], limit: int = 6) -> list[str]:
    """Human-readable CoolerControl readings for explanations. Labelled as readings; never acted on."""
    try:
        return _cooling_readings(snap, limit)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError):
        return []


def _cooling_readings(snap: dict[str, Any], limit: int) -> list[str]:
    cc = snap.get("cooling", {}).get("coolercontrol") or {}
    if cc.get("readings") != "ok":
        return []
    items = []
    if ok(cc.get("mode")):
        items.append(f"reading: CoolerControl mode {val(cc['mode'])}")
    for t in cc.get("temps", []):
        if t.get("coolant") and t["temp_c"].get("value") is not None:
            items.append(f"reading: coolant {t.get('label') or t['name']} {t['temp_c']['value']:.1f} C"
                         + ("" if t["temp_c"]["status"] == "ok" else f" ({t['temp_c']['status']})"))
    for f in cc.get("fans", []):
        rpm, duty = f["rpm"].get("value"), f["duty_pct"].get("value")
        if rpm is None and duty is None:
            continue
        parts = ([f"{rpm:.0f} RPM"] if rpm is not None else []) + ([f"duty {duty:.0f}%"] if duty is not None else [])
        stale = "" if f["rpm"]["status"] == "ok" or f["duty_pct"]["status"] == "ok" else " (stale)"
        items.append(f"reading: {f['device']}/{f['channel']}{' ' + repr(f['label']) if f.get('label') else ''} "
                     f"{', '.join(parts)}{' (' + f['setting'] + ')' if f.get('setting') else ''}{stale}")
    return items[:limit]


def classify(arbiter: str | None, cpu: float | None, gpu: float | None, gpu_power: float | None,
             gpu_limit: float | None, reasons: list[str] | None, busiest_core: float | None = None) -> dict[str, Any]:
    basis: list[str] = []
    if arbiter == "gaming":
        basis.append("arbiter reports gaming")
    if cpu is None and gpu is None:
        return {"value": "unknown", "confidence": "none", "basis": basis + ["no CPU or GPU load signal"]}
    # Only measured board power decides "at the cap"; a software power-cap event alone does not.
    at_cap = None
    if gpu_power is not None and gpu_limit:
        at_cap = gpu_power >= 0.9 * gpu_limit
    gpu_busy = gpu is not None and gpu >= 60
    cpu_busy = cpu is not None and cpu >= 50
    core_bound = busiest_core is not None and busiest_core >= CORE_BUSY_PCT and (gpu is None or gpu < 90)
    if gpu is None or cpu is None:
        basis.append("one of CPU/GPU load unavailable")
    if arbiter == "gaming" and core_bound:
        value = "gaming-cpu-limited"
    elif gpu_busy and cpu_busy:
        value = "mixed"
    elif gpu_busy:
        value = "gpu-bound" if at_cap else "gpu-heavy"  # unknown cap relation is not "bound"
    elif cpu_busy:
        value = "cpu-heavy"
    elif (cpu is None or cpu < 15) and (gpu is None or gpu < 10):
        value = "idle" if arbiter != "gaming" else "gaming-light"
    else:
        value = "light"
    if arbiter == "gaming" and value in ("cpu-heavy", "light"):
        value = "gaming-cpu-limited" if value == "cpu-heavy" else "gaming-light"
    if cpu is not None:
        basis.append(f"CPU {cpu:.0f}%")
    if busiest_core is not None:
        basis.append(f"busiest core {busiest_core:.0f}%")
    if gpu is not None:
        basis.append(f"GPU {gpu:.0f}%")
    if at_cap is not None:
        basis.append("GPU at its power cap" if at_cap else "GPU below its power cap")
    elif gpu is not None:
        basis.append("GPU power unknown: cap relation unknown")
    if "sw_power_cap" in (reasons or []) and not at_cap:
        basis.append("software power-cap event reported (not taken as binding on its own)")
    confidence = "medium"
    if gpu is None or cpu is None:
        confidence = "low"
    elif arbiter == "gaming" and busiest_core is None and gpu < 90:
        confidence = "low"
        basis.append("per-core load unavailable: a main-thread CPU limit cannot be ruled out")
    return {"value": value, "confidence": confidence, "basis": basis}


def build_snapshot(source: Any, deadline: float = DEADLINE_S) -> dict[str, Any]:
    started = time.monotonic()
    raw, meta = gather(source, deadline)
    now = source.now()
    # Live reads are taken now; a fixture may declare sample ages to exercise staleness.
    ages = source.raw.get("ages", {}) if isinstance(source, FixtureSource) else {}

    arb = raw.get("arbiter")
    if arb:
        daemon = arb.get("daemon")
        status = "ok" if daemon in (None, "active") else "stale"
        note = None if status == "ok" else f"arbiter daemon is {daemon}; status file may be stale"
        arbiter = sig(arb.get("status"), None, str(ARBITER_ROOT / "status"), status,
                      note=note)
        arbiter["changed_age_s"] = round(max(0.0, now - arb["mtime"]), 1) if arb.get("mtime") else None
    else:
        arbiter = unavailable(str(ARBITER_ROOT / "status"), f"arbiter status {meta['arbiter']['status']}")

    gpu = parse_nvidia(raw.get("nvidia"), ages.get("nvidia"))
    util = parse_cpu_util(raw.get("cpu_util"), now)
    cpu = parse_cpu(raw.get("hwmon"), raw.get("cpufreq"), util, ages.get("hwmon"), raw.get("cpu_cores"))
    cooler = parse_cooler(raw.get("coolercontrol"), meta["coolercontrol"], now)
    fans = parse_fans(raw.get("hwmon"), raw.get("commissioning"), gpu, cooler)

    nct = _hw(raw.get("hwmon"), "nct6798") or {}
    case = unavailable("hwmon nct6798 SYSTIN", "not exposed", "C")
    for k, v in nct.items():
        if k.endswith("_label") and v == "SYSTIN" and _num(nct.get(k.replace("_label", "_input"))) is not None:
            case = sig(_num(nct[k.replace("_label", "_input")]) / 1000.0, "C", "hwmon nct6798 SYSTIN (board sensor)")
    nvme = [sig(_num(d.get("temp1_input")) / 1000.0, "C", "hwmon nvme temp1 (composite)")
            for d in (raw.get("hwmon") or {}).get("nvme", []) if _num(d.get("temp1_input")) is not None]

    measured = []
    if ok(gpu["board_power_w"]):
        measured.append({"component": "GPU board", "watts": val(gpu["board_power_w"]),
                         "source": gpu["board_power_w"]["source"], "coverage": "GPU board only"})
    power = {
        "measured": measured,
        "gpu_board_w": gpu["board_power_w"],
        "cpu_package_w": cpu["package_power_w"],
        "wall_w": unavailable("wall meter", "no wall or PSU meter is configured on Helix; never inferred", "W"),
        "coverage": "GPU board only" if measured else "none",
        "note": "Component readings are not whole-workstation power; wall energy is not measured.",
    }

    reasons = gpu.get("throttle_reasons")
    workload = classify(val(arbiter), val(util), val(gpu["utilisation_pct"]), val(gpu["board_power_w"]),
                        val(gpu["limit_enforced_w"]), reasons, val(cpu["busiest_core_pct"]))

    knob = raw.get("knob") or {}
    requested, default = val(gpu["limit_requested_w"]), val(gpu["limit_default_w"])
    if requested is None:
        limit_owner = "unknown (limit unreadable)"
    elif knob_in_effect(knob, requested, raw.get("boot_id")):
        limit_owner = f"owner knob ({knob.get('mode', 'manual')})"
    elif default is not None and requested == default:
        limit_owner = "driver default (stock)"
    else:
        limit_owner = "unknown external setter (limit differs from default and from the knob record)"
    owners = {
        "gpu_power_limit": limit_owner,
        "gpu_fans": "GPU firmware",
        "motherboard_fans": sorted({f["owner"] for f in fans if f["channel"].startswith("nct6798") and f.get("spinning")}) or ["unknown"],
        "workload": "helix-resource-arbiter" if ok(arbiter) else "unknown",
        "automation": "none: shadow mode only; no governor writes",
    }

    issues = []
    for name, m in meta.items():
        if m["status"] != "ok":
            issues.append(f"provider {name}: {m['status']}" + (f" ({m.get('error')})" if m.get("error") else ""))
    for label, s in (("arbiter", arbiter), ("CPU utilisation", util), ("CPU temperature", cpu["temperature_c"]),
                     ("GPU temperature", gpu["temperature_c"]), ("GPU board power", gpu["board_power_w"])):
        if s["status"] != "ok":
            issues.append(f"{label}: {s['status']}" + (f" - {s.get('note')}" if s.get("note") else ""))
    if cooler["status"] != "ok":
        issues.append(f"CoolerControl: {cooler['status']} ({cooler['api']})")
    if cooler["access"].startswith(("none: refused", "none: withheld", "token rejected")):
        issues.append(f"CoolerControl readings: {cooler['access']}")
    if raw.get("commissioning") is None:
        issues.append("fan commissioning report missing: fan identity unknown")

    return {
        "schema": SNAPSHOT_SCHEMA,
        "taken_at": _dt.datetime.fromtimestamp(now, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "monotonic_s": round(time.monotonic(), 3),
        "origin": "fixture" if isinstance(source, FixtureSource) else "live",
        "fixture": getattr(source, "raw", {}).get("name") if isinstance(source, FixtureSource) else None,
        "configuration_revision": raw.get("revision"),
        "workload": {"arbiter": arbiter, "classification": workload},
        "cpu": cpu,
        "gpu": gpu,
        "power": power,
        "fans": fans,
        "temperatures": {"case_c": case, "nvme_c": nvme},
        "cooling": {"coolercontrol": cooler,
                    "commissioning_report": None if raw.get("commissioning") is None else {
                        "generated_at": raw["commissioning"].get("generated_at"),
                        "applied": raw["commissioning"].get("applied"),
                        "commissioned_channels": [r.get("channel") for r in raw["commissioning"].get("results", [])]}},
        "control_owner": owners,
        "knob": dict({k: knob.get(k) for k in ("mode", "requested_w", "applied_w", "override_until", "previous_w", "updated_at", "pending")},
                     in_effect=knob_in_effect(knob, requested, raw.get("boot_id"))) if knob else None,
        "providers": meta,
        "issues": issues,
        "elapsed_s": round(time.monotonic() - started, 3),
    }


# ---------------------------------------------------------------- policy engine

def allowed_caps(gpu: dict[str, Any]) -> list[int]:
    lo = max(UNIT_MIN_W, val(gpu.get("limit_min_w")) or UNIT_MIN_W)
    hi = min(UNIT_MAX_W, val(gpu.get("limit_max_w")) or UNIT_MAX_W)
    return [c for c in CAPS if lo <= c <= hi]


def clamp_cap(watts: float, caps: list[int]) -> int | None:
    """The nearest approved cap that does not exceed ``watts`` (or the lowest approved)."""
    if not caps:
        return None
    below = [c for c in caps if c <= watts]
    return max(below) if below else min(caps)


def _override_active(knob: dict[str, Any], now: float) -> bool:
    if not knob or knob.get("mode") in (None, "adaptive"):
        return False
    until = knob.get("override_until")
    return until is None or until > now


def decide(snap: dict[str, Any], profile: str = "adaptive", history: dict[str, Any] | None = None,
           now: float | None = None, target_fps: float | None = None) -> dict[str, Any]:
    """Propose at most ONE change, by priority: protection, owner override, interactive/gaming, noise/energy.

    Pure: the same snapshot, profile and history always give the same decision. ``history``
    carries the last (simulated) change time and value so replay can enforce thermal settling.
    """
    history = history or {}
    now = now if now is not None else time.time()
    gpu, cpu = snap["gpu"], snap["cpu"]
    workload = snap["workload"]["classification"]["value"]
    arbiter = val(snap["workload"]["arbiter"])
    caps = allowed_caps(gpu)
    requested = val(gpu["limit_requested_w"])
    enforced = val(gpu["limit_enforced_w"])
    draw = val(gpu["board_power_w"])
    gpu_util = val(gpu["utilisation_pct"])
    gpu_temp = gpu["temperature_c"]
    knob = snap.get("knob") or {}
    reasons: list[str] = []
    abstain: list[str] = []
    proposal: dict[str, Any] | None = None
    layer = "noise-energy"
    binding_now = False
    readings = cooling_readings(snap)

    def finish(constraint: str, action: str) -> dict[str, Any]:
        headline = explain_headline(snap, proposal, action)
        return {
            "schema": DECISION_SCHEMA,
            "mode": "shadow",
            "profile": profile,
            "workload": workload,
            "priority_layer": layer,
            "limiting_constraint": constraint,
            "proposal": proposal,
            "action": action,
            "headline": headline,
            "reasons": reasons,
            "abstentions": abstain,
            "allowed_caps_w": caps,
            "undo": undo_hint(knob),
            "writes": "none (shadow)",
            "binding_now": binding_now,
            "cooling_readings": {"items": readings, "note": CC_READINGS_NOTE},
        }

    # 1. Hardware and thermal protection, and trustworthy safety signals.
    if not gpu.get("available"):
        layer = "protection"
        abstain.append("GPU telemetry unavailable: optional GPU control inhibited")
        return finish("GPU telemetry unavailable", "none")
    if gpu_temp.get("status") != "ok":
        layer = "protection"
        abstain.append(f"GPU temperature {gpu_temp.get('status')}: optional GPU control inhibited")
        return finish("stale or missing GPU safety signal", "none")
    hw_limits = {"hw_thermal", "hw_power_brake", "hw_slowdown", "sw_thermal"} & set(gpu.get("throttle_reasons") or [])
    if val(gpu_temp) >= GPU_TEMP_PROTECT_C or hw_limits:
        layer = "protection"
        reasons.append(f"GPU {val(gpu_temp):.0f} C" + (f", {', '.join(sorted(hw_limits))}" if hw_limits else ""))
        abstain.append("hardware protection is active and owns the GPU; the governor does not compete with it")
        return finish("GPU thermal/hardware protection", "none")
    if not caps:
        layer = "protection"
        abstain.append("card reports no limit range overlapping the approved caps; refusing")
        return finish("unsupported limit range", "none")
    if requested is None or enforced is None:
        layer = "protection"
        abstain.append("current GPU limit unreadable: cannot preserve prior state")
        return finish("limit unreadable", "none")
    if cpu["temperature_c"].get("status") == "ok" and val(cpu["temperature_c"]) >= CPU_TEMP_HOT_C:
        fan_note = next((r for r in readings if " RPM" in r), None)
        reasons.append(f"CPU {val(cpu['temperature_c']):.0f} C: CPU cooling is CoolerControl's job; noted only"
                       + (f" ({fan_note}; not acted on)" if fan_note else ""))

    # 2. Owner override wins over any automatic policy.
    if profile in ("stock", "restore", "manual") or _override_active(knob, now):
        layer = "owner-override"
        target = None
        if profile == "stock":
            target = val(gpu["limit_default_w"])
            reasons.append("Stock: the card's verified default limit; automation off")
        elif profile == "restore":
            target = knob.get("previous_w")
            reasons.append("Restore: the limit recorded before the knob first changed it; automation off")
            if target is None:
                abstain.append("no recorded previous limit to restore")
        elif profile == "manual":
            target = knob.get("requested_w")
            reasons.append("Manual: the owner's fixed cap")
        else:
            reasons.append(f"owner override ({knob.get('mode')}) holds until released or expiry; automation never retakes it")
        if target is not None and target != requested:
            proposal = {"variable": "gpu.power_limit_w", "from": requested, "to": int(target), "source": profile}
            return finish("owner choice", "set")
        return finish("owner choice", "none")

    # Thermal settling: one change at a time, then wait.
    last = history.get("last_change_at")
    if last is not None and now - last < SETTLE_S:
        layer = "settling"
        abstain.append(f"settling: {SETTLE_S - (now - last):.0f} s left after the last change before another")
        return finish("thermal settling", "none")

    # 3. Interactive and gaming targets.
    if profile == "target-fps":
        layer = "interactive"
        abstain.append("Target FPS needs a qualified live frame-time source and calibrated caps; none is qualified yet")
        return finish("no qualified frame-time telemetry", "none")
    if profile in PROFILE_CAPS:
        layer = "interactive"
        target = clamp_cap(PROFILE_CAPS[profile], caps)
        reasons.append(f"{profile.title()} uses a PROVISIONAL, UNCALIBRATED cap of {target} W until increment 2 measures it")
        if target != requested:
            proposal = {"variable": "gpu.power_limit_w", "from": requested, "to": target, "source": profile,
                        "calibrated": False}
            return finish("fixed profile", "set")
        return finish("fixed profile", "none")

    # 4. Adaptive (opt-in, shadow only): noise and energy.
    if profile != "adaptive":
        abstain.append(f"unknown profile {profile}")
        return finish("unknown profile", "none")
    if workload == "unknown" or gpu_util is None:
        abstain.append("workload unknown: no safe inference")
        return finish("unknown workload", "none")
    confidence = snap["workload"]["classification"]["confidence"]
    if confidence not in ("medium", "high"):
        abstain.append(f"workload confidence {confidence}: Adaptive acts only on medium or better")
        return finish("low confidence", "none")
    if draw is None:
        abstain.append("GPU board power unavailable: cannot tell whether a cap would bind")
        return finish("missing power reading", "none")
    headroom = enforced - draw
    # Guard 1: workloads where the GPU is not the limiter.
    if workload in ("cpu-heavy", "idle", "light", "gaming-light", "gaming-cpu-limited"):
        reasons.append(f"workload {workload}: the GPU is not what limits this work")
        abstain.append(f"workload {workload}: a GPU cap reduction would be ineffective here")
        return finish("GPU not the limiter", "none")
    # Without a qualified frame-time source the engine cannot see frame-time pressure, so it
    # never models more than one step below stock: the provisional Balanced cap is its floor.
    floor = min(caps) if snap.get("frame_time_qualified") else clamp_cap(PROFILE_CAPS["balanced"], caps)
    lower = [c for c in caps if floor <= c < requested]
    if not lower:
        abstain.append(f"at the deepest cap modelled without frame-time telemetry ({floor} W)"
                       if not snap.get("frame_time_qualified") else f"already at the lowest approved cap ({min(caps)} W)")
        return finish("frame-time evidence" if not snap.get("frame_time_qualified") else "lowest approved cap", "none")
    step = max(lower)
    # Guard 2: the proposed lower cap must actually bind, and keep binding.
    if draw < step + BINDING_MARGIN_W:
        reasons.append(f"GPU draws {draw:.0f} W of a {enforced:.0f} W cap ({headroom:.0f} W headroom); a {step} W cap"
                       f" would not bind (needs draw of at least {step + BINDING_MARGIN_W:.0f} W)")
        abstain.append("a lower GPU cap would not bind: reduction would be ineffective")
        return finish("GPU not power-limited", "none")
    binding_now = True
    seen = history.get("binding_streak", 0) + 1
    if seen < BINDING_SAMPLES:
        abstain.append(f"binding seen in {seen} of {BINDING_SAMPLES} consecutive samples: waiting for it to be sustained")
        return finish("binding not yet sustained", "none")
    reasons.append(f"GPU-bound at its cap ({draw:.0f}/{enforced:.0f} W) for {seen} samples; one bounded step down"
                   " for less heat and noise")
    reasons.append("frame-time impact is NOT measured: Adaptive stays shadow-only until qualified")
    proposal = {"variable": "gpu.power_limit_w", "from": requested, "to": step, "source": "adaptive", "shadow_only": True}
    return finish("noise and energy", "step-down")


def update_history(history: dict[str, Any], decision: dict[str, Any], now: float) -> None:
    """Carry the settling clock and the consecutive-binding count from one sample to the next."""
    history["binding_streak"] = history.get("binding_streak", 0) + 1 if decision.get("binding_now") else 0
    if decision["proposal"]:
        history["last_change_at"] = now
        history["binding_streak"] = 0


def explain_headline(snap: dict[str, Any], proposal: dict[str, Any] | None, action: str) -> str:
    gpu, cpu = snap["gpu"], snap["cpu"]
    workload = snap["workload"]["classification"]["value"]
    parts: list[str] = []
    cause = {
        "cpu-heavy": "CPU build warming the case." if val(snap["workload"]["arbiter"]) != "gaming" else "CPU-heavy work during play.",
        "gpu-bound": "GPU-bound load at its power cap.",
        "gpu-heavy": "GPU busy.",
        "mixed": "CPU and GPU both busy.",
        "idle": "Helix idle.",
        "light": "Light interactive load.",
        "gaming-light": "Game running with light GPU load.",
        "gaming-cpu-limited": "Game appears CPU-limited.",
        "unknown": "Workload unknown.",
    }.get(workload, f"Workload {workload}.")
    parts.append(cause)
    draw, enforced = val(gpu.get("board_power_w")), val(gpu.get("limit_enforced_w"))
    if draw is not None and enforced:
        parts.append("GPU at its cap." if draw >= 0.9 * enforced else "GPU below its cap.")
    elif gpu.get("available"):
        parts.append("GPU power unknown.")
    else:
        parts.append("GPU unavailable.")
    if proposal:
        verb = "Would step GPU cap" if action == "step-down" else "Would set GPU cap"
        parts.append(f"{verb} {proposal['from']:.0f} -> {proposal['to']} W (shadow, not applied).")
    else:
        parts.append("Leaving GPU alone.")
    return " ".join(parts)


def undo_hint(knob: dict[str, Any]) -> str:
    if knob and knob.get("applied_w") is not None:
        return "helix-environment knob set restore --apply  (returns to the recorded previous limit)"
    return "nothing to undo: no knob change has been applied"


def replay(samples: list[dict[str, Any]], profile: str = "adaptive") -> list[dict[str, Any]]:
    """Offline replay: feed fixture snapshots through the engine, simulating accepted proposals.

    A simulated change only updates the fixture's requested/enforced cap for later samples
    and the settling clock. Simulated actions cannot establish real savings (#831, increment 3).
    """
    history: dict[str, Any] = {}
    simulated_cap: float | None = None
    decisions = []
    for raw in samples:
        raw = copy.deepcopy(raw)
        if simulated_cap is not None and raw.get("nvidia"):
            fields = raw["nvidia"].split(",")
            fields[3] = fields[4] = f" {simulated_cap:.2f}"
            draw = _num(fields[2])
            if draw is not None and draw > simulated_cap - 2:
                fields[2] = f" {simulated_cap - 2:.2f}"  # a binding cap holds board power just under it
            raw["nvidia"] = ",".join(fields)
        snap = build_snapshot(FixtureSource(raw), deadline=2.0)
        now = FixtureSource(raw).now()
        decision = decide(snap, profile, history, now)
        decision["t"] = now
        decisions.append(decision)
        update_history(history, decision, now)
        if decision["proposal"]:
            simulated_cap = decision["proposal"]["to"]
    return decisions


# ---------------------------------------------------------------- knob state (shared by CLI, applet, hotkeys)

def load_knob(path: pathlib.Path | None = None) -> dict[str, Any] | None:
    path = path or KNOB_STATE
    try:
        data = json.loads(path.read_text())
        return data if data.get("schema") == KNOB_SCHEMA else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- knob actuation adapter (attended activation only)
#
# The knob is an OWNER OVERRIDE, separate from the shadow engine: the engine only ever proposes, and nothing
# calls this adapter except an explicit `knob set ... --apply` typed (or hotkey-bound) by the owner.
#
# VERIFIED actuation contract (nixos-helix #282, merged as 5a3fdd2 and deployed): `helix-gpu-power-limit@<NNN|default>.service`
# is a root oneshot running `nvidia-smi -i 0 -pl N` (or the card default), with RemainAfterExit=no so every `start`
# re-runs it (a RemainAfterExit=yes instance that is still active would make `start` a silent no-op), and polkit lets
# the owner `start` it only. Verified by reading the deployed unit (`systemctl cat`: Type=oneshot,
# RemainAfterExit=false) and polkit rule on 2026-12-31; tests/test-helix-environment-knob.py re-checks the unit and
# the exact polkit rule in the tree on every run, and fails if either drifts from this contract.
ACTUATION_CONTRACT = {"status": "verified", "type": "oneshot", "remain_after_exit": False, "verb": "start"}
SYSTEMCTL_TIMEOUT_S = 30.0
LOCK_WAIT_S = 5.0
DEVICE_QUERY = ["nvidia-smi", "-i", "0", "--query-gpu=power.limit,enforced.power.limit,uuid,count",
                "--format=csv,noheader,nounits"]


class KnobBusy(RuntimeError):
    """Another knob command holds the lock."""


def _write_atomic(path: pathlib.Path, text: str) -> None:
    """The single file-writing site for knob state: a unique temporary file, then an atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def save_knob(state: dict[str, Any], path: pathlib.Path | None = None) -> None:
    _write_atomic(path or KNOB_STATE, json.dumps(state, indent=2, sort_keys=True) + "\n")


def journal(entry: dict[str, Any], path: pathlib.Path | None = None) -> None:
    path = path or KNOB_JOURNAL
    lines = path.read_text().splitlines() if path.exists() else []
    lines = (lines + [json.dumps(entry, sort_keys=True)])[-JOURNAL_LIMIT:]
    _write_atomic(path, "\n".join(lines) + "\n")


@contextlib.contextmanager
def knob_lock(path: pathlib.Path, wait: float = LOCK_WAIT_S):
    """Serialise every knob writer (set, release, forget) across processes with an flock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as handle:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise KnobBusy("another helix-environment knob command is running; try again") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def device_id(uuid: str) -> str:
    """A stable, non-reversible binding to the card: never the UUID itself, in state, samples or fixtures."""
    return hashlib.sha256(("helix-knob:" + uuid.strip()).encode()).hexdigest()[:16]


def read_device(runner: Callable[[list[str]], str]) -> dict[str, Any]:
    out = runner(DEVICE_QUERY)
    parts = [p.strip() for p in out.splitlines()[0].split(",")]
    if len(parts) < 4 or not parts[2]:
        raise RuntimeError(f"unexpected nvidia-smi answer ({len(parts)} fields)")
    count = _num(parts[3])
    return {"requested_w": _num(parts[0]), "enforced_w": _num(parts[1]), "device_id": device_id(parts[2]),
            "count": int(count) if count is not None else None}


def _default_runner(args: list[str]) -> str:
    return _run(args, SYSTEMCTL_TIMEOUT_S)


def plan_knob(snap: dict[str, Any], mode: str, watts: int | None, knob: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve a knob request to a unit instance, or a refusal. Pure."""
    gpu = snap["gpu"]
    knob = knob or {}
    if not gpu.get("available"):
        return {"refused": "GPU telemetry unavailable; refusing on unsupported or missing hardware"}
    if gpu.get("name") != DESIGNATED_GPU:
        return {"refused": f"GPU {gpu.get('name')!r} is not the designated {DESIGNATED_GPU}; refusing"}
    caps = allowed_caps(gpu)
    if not caps:
        return {"refused": "card's limit range does not overlap the approved caps 250-360 W"}
    if mode == "adaptive":
        return {"refused": "Adaptive is shadow-only until qualified; use `helix-environment watch --shadow`"}
    if mode == "target-fps":
        return {"refused": "Target FPS needs a qualified frame-time source; not available yet"}
    if mode == "stock":
        return {"instance": "default", "target_w": val(gpu["limit_default_w"]), "why": "card's verified default"}
    if mode == "restore":
        prev = knob.get("previous_w")
        if prev is None:
            return {"refused": "no previous limit was recorded by the knob; nothing to restore (try stock)"}
        if float(prev).is_integer() and UNIT_MIN_W <= prev <= UNIT_MAX_W:
            return {"instance": f"{int(prev):03d}", "target_w": prev, "why": "limit recorded before the knob's first change"}
        return {"instance": "default", "target_w": val(gpu["limit_default_w"]),
                "why": f"recorded {prev} W is outside the unit's {UNIT_MIN_W}-{UNIT_MAX_W} W; restoring the card default"}
    if mode == "manual":
        if watts is None or watts not in caps:
            return {"refused": f"manual needs --watts, one of {caps}"}
        return {"instance": f"{watts:03d}", "target_w": watts, "why": "owner's fixed cap"}
    if mode in PROFILE_CAPS:
        target = clamp_cap(PROFILE_CAPS[mode], caps)
        return {"instance": f"{target:03d}", "target_w": target, "why": f"{mode} (provisional, uncalibrated cap)"}
    return {"refused": f"unknown mode {mode}"}


def knob_set(snap: dict[str, Any], mode: str, watts: int | None, apply: bool, expires_s: float | None,
             runner: Callable[[list[str]], str] | None = None, state_path: pathlib.Path | None = None,
             journal_path: pathlib.Path | None = None, now: float | None = None,
             lock_wait: float = LOCK_WAIT_S, boot_id: str | None = None) -> dict[str, Any]:
    """Dry run by default. ``apply`` is the owner's explicit action; see the contract above.

    Outcomes: ``verified``; ``readback mismatch``; ``unverified`` (readback failed); ``unknown`` (systemctl timed
    out: the change may or may not have happened); ``failed`` (systemctl refused). Only ``verified`` exits 0.
    """
    now = now if now is not None else time.time()
    state_path = state_path or KNOB_STATE
    result: dict[str, Any] = {"mode": mode, "applied": False}
    if expires_s is not None and not (math.isfinite(expires_s) and expires_s > 0):
        result["plan"] = {"refused": "--expires must be a positive, finite number of minutes"}
        return result
    result["plan"] = plan = plan_knob(snap, mode, watts, load_knob(state_path))
    if "refused" in plan:
        return result
    command = ["systemctl", "start", "--no-ask-password", ACTUATION_UNIT.format(plan["instance"])]
    result["command"] = command
    if not apply:
        result["note"] = "dry run: nothing executed, no state written (add --apply to act)"
        return result
    try:
        with knob_lock(state_path.with_name("knob.lock"), lock_wait):
            return _apply_locked(snap, mode, watts, expires_s, runner or _default_runner, state_path,
                                 journal_path or state_path.with_name("journal.jsonl"), now, result, boot_id or read_boot_id())
    except KnobBusy as error:
        result["outcome"], result["error"] = "busy", str(error)
        return result


def _apply_locked(snap: dict[str, Any], mode: str, watts: int | None, expires_s: float | None,
                  runner: Callable[[list[str]], str], state_path: pathlib.Path, journal_path: pathlib.Path,
                  now: float, result: dict[str, Any], boot_id: str | None) -> dict[str, Any]:
    knob = load_knob(state_path) or {"schema": KNOB_SCHEMA}
    result["plan"] = plan = plan_knob(snap, mode, watts, knob)  # re-planned under the lock, on fresh state
    if "refused" in plan:
        return result
    command = result["command"] = ["systemctl", "start", "--no-ask-password", ACTUATION_UNIT.format(plan["instance"])]
    try:
        pre = read_device(runner)
    except Exception as error:  # noqa: BLE001
        result["plan"] = {"refused": f"cannot read the current GPU state, so nothing was changed: {error}"}
        return result
    if pre["count"] != 1:
        result["plan"] = {"refused": f"expected exactly one NVIDIA GPU, found {pre['count']}; refusing"}
        return result
    if knob.get("previous_w") is not None and not knob.get("device_id"):
        result["plan"] = {"refused": "the knob record has no device binding; check the limit, then run"
                                     " `helix-environment knob forget` to start a fresh record"}
        return result
    if knob.get("device_id") and knob["device_id"] != pre["device_id"]:
        result["plan"] = {"refused": "the knob record belongs to a different GPU; it is never reapplied elsewhere"}
        return result
    if boot_id is None:
        result["plan"] = {"refused": "cannot read the boot id, so the knob record cannot be tied to this boot; refusing"}
        return result
    pending = knob.pop("pending", None)
    if pending and pending.get("boot_id") == boot_id and pre["requested_w"] is not None \
            and abs(pre["requested_w"] - float(pending.get("target_w") or -1)) < 0.5:
        knob["applied_w"] = pre["requested_w"]  # an earlier start, this boot, whose outcome was unknown did take effect
    in_effect = knob_in_effect(knob, pre["requested_w"], boot_id)
    if mode == "restore":
        if not in_effect:
            result["plan"] = {"refused": f"the knob is not in effect (the limit is {pre['requested_w']} W, set by a reboot"
                                         " or something else); that is already the owner state, nothing to restore"}
            save_knob(knob, state_path)
            return result
    elif knob.get("previous_w") is None or not in_effect:
        # The true previous owner state is whatever holds now: first change, or the knob's own change is gone.
        knob.update({"previous_w": pre["requested_w"], "device_id": pre["device_id"], "previous_captured_at": now,
                     "boot_id": boot_id})
    target = plan["target_w"]
    entry = {"at": now, "mode": mode, "command": command, "before_w": [pre["requested_w"], pre["enforced_w"]],
             "previous_w": knob.get("previous_w"), "target_w": target, "outcome": "pending"}
    # Persist the prior state and intent BEFORE acting, so a crash or timeout never loses what Restore needs.
    knob["pending"] = {"at": now, "mode": mode, "target_w": target, "boot_id": boot_id}
    save_knob(knob, state_path)
    journal(entry, journal_path)
    try:
        runner(command)
    except subprocess.TimeoutExpired:
        entry["outcome"] = "unknown: systemctl timed out; run `helix-environment knob status`"
        journal(entry, journal_path)
        result.update({"outcome": "unknown", "error": entry["outcome"]})
        return result  # the pending marker stays, so the next command reconciles against the readback
    except Exception as error:  # noqa: BLE001
        knob.pop("pending", None)
        save_knob(knob, state_path)
        entry["outcome"] = f"failed: {error}"
        journal(entry, journal_path)
        result.update({"outcome": "failed", "error": str(error)})
        return result
    try:
        after: dict[str, Any] | None = read_device(runner)
    except Exception as error:  # noqa: BLE001
        after, entry["readback_error"] = None, str(error)
    verified = bool(after) and after["device_id"] == pre["device_id"] and after["requested_w"] is not None \
        and target is not None and abs(after["requested_w"] - float(target)) < 0.5
    if after is None:
        outcome = "unverified: readback failed; run `helix-environment knob status`"
    else:
        outcome = "verified" if verified else "readback mismatch"
        knob.pop("pending", None)
    entry.update({"after_w": [after["requested_w"], after["enforced_w"]] if after else None, "outcome": outcome})
    journal(entry, journal_path)
    knob.update({
        "mode": mode,
        "requested_w": int(target) if target is not None else None,
        "applied_w": after["requested_w"] if after else None,
        "override_until": (now + expires_s) if expires_s else None,
        "updated_at": now,
        "boot_id": boot_id,
        "last_action": entry,
    })
    if mode == "restore" and verified:
        knob["previous_w"] = None
    save_knob(knob, state_path)
    result.update({"applied": True, "verified": verified, "outcome": outcome,
                   "readback_w": [after["requested_w"], after["enforced_w"]] if after else None})
    return result


def knob_release(state_path: pathlib.Path | None = None, lock_wait: float = LOCK_WAIT_S) -> dict[str, Any]:
    """End an override in the shared state. Writes no hardware; the current limit stays as is."""
    state_path = state_path or KNOB_STATE
    with knob_lock(state_path.with_name("knob.lock"), lock_wait):
        knob = load_knob(state_path)
        if not knob:
            return {"released": False, "note": "no knob state"}
        knob["override_until"] = 0
        knob["mode"] = "released"
        save_knob(knob, state_path)
    return {"released": True, "note": "override released; the current limit is unchanged and automation stays off (shadow only)"}


def knob_forget(state_path: pathlib.Path | None = None, lock_wait: float = LOCK_WAIT_S) -> dict[str, Any]:
    """Start a fresh knob record (state only; the current limit is unchanged)."""
    state_path = state_path or KNOB_STATE
    with knob_lock(state_path.with_name("knob.lock"), lock_wait):
        save_knob({"schema": KNOB_SCHEMA}, state_path)
    return {"forgotten": True, "note": "knob record cleared; the current limit is unchanged"}


# ---------------------------------------------------------------- rendering

def fmt(s: dict[str, Any] | None, digits: int = 0) -> str:
    if not s:
        return "unknown"
    if s.get("status") == "ok" and s.get("value") is not None:
        v = s["value"]
        text = f"{v:.{digits}f}" if isinstance(v, (int, float)) else str(v)
        return f"{text} {s['unit']}" if s.get("unit") and s["unit"] != "%" else (f"{text}%" if s.get("unit") == "%" else text)
    if s.get("status") == "stale" and s.get("value") is not None:
        return f"STALE {s['value']} {s.get('unit') or ''} (age {s.get('age_s')} s)".rstrip()
    return s.get("status", "unknown").upper()


def render_snapshot(snap: dict[str, Any]) -> str:
    g, c, p = snap["gpu"], snap["cpu"], snap["power"]
    w = snap["workload"]
    lines = [
        f"Helix environment  {snap['taken_at']}  [{snap['origin']}{(': ' + snap['fixture']) if snap.get('fixture') else ''}]"
        f"  rev {snap.get('configuration_revision') or 'unknown'}",
        f"Workload   arbiter {fmt(w['arbiter'])}; inferred {w['classification']['value']}"
        f" ({w['classification']['confidence']} confidence: {', '.join(w['classification']['basis'])})",
        f"CPU        {fmt(c['utilisation_pct'])} load (busiest core {fmt(c['busiest_core_pct'])}), Tctl {fmt(c['temperature_c'], 1)}, CCD {fmt(c['ccd_temperature_c'], 1)},"
        f" {fmt(c['frequency_mhz'])}, PSI some {fmt(c['pressure_some_avg10'], 2)}",
        f"GPU        {g.get('name') or 'unknown'}: {fmt(g['utilisation_pct'])} load, {fmt(g['temperature_c'])},"
        f" {fmt(g['clock_graphics_mhz'])}, fan duty {fmt(g['fan_duty_pct'])}, {g.get('pstate') or ''}",
        f"GPU limit  requested {fmt(g['limit_requested_w'])}, enforced {fmt(g['limit_enforced_w'])},"
        f" default {fmt(g['limit_default_w'])}, range {fmt(g['limit_min_w'])}-{fmt(g['limit_max_w'])};"
        f" events {', '.join(g.get('throttle_reasons') or []) or 'none'}",
        "Power      " + ("; ".join(f"{m['component']} {m['watts']:.0f} W via {m['source']} (coverage: {m['coverage']})"
                                   for m in p["measured"]) or "no measured component power")
        + f"; CPU package {fmt(p['cpu_package_w'])}; wall {fmt(p['wall_w'])}",
        f"Temps      case (SYSTIN) {fmt(snap['temperatures']['case_c'])}; NVMe "
        + (", ".join(fmt(t) for t in snap["temperatures"]["nvme_c"]) or "unknown"),
        "Fans",
    ]
    for f in snap["fans"]:
        if f["channel"].startswith("nct6798") and not f.get("spinning") and "commissioned" not in f["identity"]:
            continue
        rpm = fmt(f["rpm"]) if f["rpm"]["status"] != "unsupported" else f"duty {f['duty_pct']}%" if f["duty_pct"] is not None else "unknown"
        lines.append(f"  {f['channel']:<16} {rpm:<10} {f['mode']}; owner: {f['owner']}; {f['identity']}")
    stopped = [f["channel"].split("/")[1] for f in snap["fans"] if f["channel"].startswith("nct6798/") and f.get("spinning") is False
               and "commissioned" not in f["identity"]]
    if stopped:
        lines.append(f"  (no fan spinning on {', '.join(stopped)})")
    cc = snap["cooling"]["coolercontrol"]
    lines.append(f"Cooling    coolercontrold {cc['unit']}; API {cc['api']}; access: {cc['access']}")
    if cc.get("readings") == "ok":
        lines.append(f"  CoolerControl mode {fmt(cc['mode'])} (readings only; never written)")
        for f in cc["fans"]:
            lines.append(f"  cc {f['device'] + '/' + str(f['channel']):<22} {fmt(f['rpm']):<10} duty {fmt(f['duty_pct'])}"
                         f"{'; ' + f['label'] if f.get('label') else ''}{'; ' + f['setting'] if f.get('setting') else ''}")
        for tc in cc["temps"]:
            lines.append(f"  cc {tc['device'] + '/' + str(tc['name']):<22} {fmt(tc['temp_c'], 1)}"
                         f"{'; ' + tc['label'] if tc.get('label') else ''}{'; coolant' if tc.get('coolant') else ''}")
    o = snap["control_owner"]
    lines.append(f"Owners     GPU limit: {o['gpu_power_limit']}; board fans: {', '.join(o['motherboard_fans'])};"
                 f" automation: {o['automation']}")
    if snap["issues"]:
        lines.append("Unavailable/stale")
        lines.extend(f"  - {i}" for i in snap["issues"])
    lines.append(f"(snapshot took {snap['elapsed_s']} s; read-only)")
    return "\n".join(lines)


def render_decision(d: dict[str, Any]) -> str:
    lines = [f"Shadow [{d['profile']}]: {d['headline']}",
             f"  layer {d['priority_layer']}; limiting constraint: {d['limiting_constraint']}; writes: {d['writes']}"]
    lines.extend(f"  because {r}" for r in d["reasons"])
    lines.extend(f"  abstaining: {a}" for a in d["abstentions"])
    readings = (d.get("cooling_readings") or {}).get("items") or []
    if readings:
        lines.append("  cooling readings (shown, never acted on): " + "; ".join(r.removeprefix("reading: ") for r in readings))
    lines.append(f"  undo: {d['undo']}")
    return "\n".join(lines)


def render_knob(snap: dict[str, Any], knob: dict[str, Any] | None, decision: dict[str, Any]) -> str:
    g = snap["gpu"]
    draw, enforced = val(g["board_power_w"]), val(g["limit_enforced_w"])
    headroom = f"{enforced - draw:.0f} W" if draw is not None and enforced is not None else "unknown"
    knob = knob or {}
    until = knob.get("override_until")
    override = "none" if not knob.get("mode") or knob.get("mode") == "released" else (
        "until released" if until is None else ("expired" if until <= time.time() else
                                                _dt.datetime.fromtimestamp(until).strftime("until %H:%M")))
    in_effect = (snap.get("knob") or {}).get("in_effect")
    stale = knob.get("applied_w") is not None and (in_effect is False or (
        in_effect is None and knob.get("applied_w") != val(g["limit_requested_w"])))
    return "\n".join([
        f"Mode       {knob.get('mode') or 'stock (no knob state)'}   override: {override}"
        + ("   NOT IN EFFECT: the limit changed outside the knob, or the record is from an earlier boot" if stale else "")
        + ("   LAST ACTION OUTCOME UNKNOWN: compare the watts below with the request" if knob.get("pending") else ""),
        f"Watts      requested {fmt(g['limit_requested_w'])}, enforced {fmt(g['limit_enforced_w'])}, measured {fmt(g['board_power_w'])}"
        f" (GPU board), headroom {headroom}",
        f"Thermal    GPU {fmt(g['temperature_c'])}, CPU {fmt(snap['cpu']['temperature_c'], 1)}",
        f"Why        {decision['headline']}",
        f"Undo       {undo_hint(knob)}",
    ])


# ---------------------------------------------------------------- CLI

def _live_source() -> LiveSource:
    return LiveSource()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="helix-environment", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("snapshot", "explain", "watch"):
        p = sub.add_parser(name)
        p.add_argument("--json", action="store_true", help="versioned JSON instead of the human view")
        p.add_argument("--profile", choices=PROFILES, default="adaptive")
        p.add_argument("--fixture", type=pathlib.Path, help="read a recorded fixture instead of live Helix")
        p.add_argument("--deadline", type=float, default=DEADLINE_S)
        if name == "watch":
            p.add_argument("--shadow", action="store_true", required=True, help="required: watch never acts")
            p.add_argument("--interval", type=float, default=10.0)
            p.add_argument("--count", type=int, default=0, help="stop after N samples (0 = until interrupted)")
    p = sub.add_parser("replay")
    p.add_argument("trace", type=pathlib.Path)
    p.add_argument("--profile", choices=PROFILES, default="adaptive")
    p.add_argument("--json", action="store_true")
    k = sub.add_parser("knob")
    ksub = k.add_subparsers(dest="action", required=True)
    ks = ksub.add_parser("status")
    ks.add_argument("--json", action="store_true")
    # [knob-actuation-cli]
    kset = ksub.add_parser("set")
    kset.add_argument("mode", choices=PROFILES)
    kset.add_argument("--watts", type=int)
    kset.add_argument("--expires", type=float, help="override expiry in minutes")
    kset.add_argument("--apply", action="store_true", help="actually start the root actuation unit")
    kset.add_argument("--json", action="store_true")
    ksub.add_parser("release")
    ksub.add_parser("forget", help="clear the knob record (state only)")
    # [/knob-actuation-cli]
    args = parser.parse_args(argv)

    def source_for(fixture: pathlib.Path | None) -> Any:
        if fixture is None:
            return LiveSource()
        data = json.loads(fixture.read_text())
        return FixtureSource(data["samples"][0] if "samples" in data else data)

    if args.command in ("snapshot", "explain"):
        snap = build_snapshot(source_for(args.fixture), args.deadline)
        decision = decide(snap, args.profile)
        if args.json:
            print(json.dumps(snap if args.command == "snapshot" else {"snapshot": snap, "decision": decision}, indent=2))
        else:
            print(render_snapshot(snap) if args.command == "snapshot" else render_snapshot(snap) + "\n\n" + render_decision(decision))
        return 0
    if args.command == "watch":
        history: dict[str, Any] = {}
        n = 0
        try:
            while True:
                snap = build_snapshot(source_for(args.fixture), args.deadline)
                now = time.time()
                decision = decide(snap, args.profile, history, now)
                update_history(history, decision, now)  # simulated: a proposal starts the settling clock
                if args.json:
                    print(json.dumps({"snapshot": snap, "decision": decision}), flush=True)
                else:
                    print(f"{snap['taken_at']}  {decision['headline']}  [{snap['workload']['classification']['value']};"
                          f" GPU {fmt(snap['gpu']['board_power_w'])}/{fmt(snap['gpu']['limit_enforced_w'])};"
                          f" Tctl {fmt(snap['cpu']['temperature_c'])}]", flush=True)
                n += 1
                if args.count and n >= args.count:
                    return 0
                time.sleep(max(1.0, args.interval))
        except KeyboardInterrupt:
            return 0
    if args.command == "replay":
        data = json.loads(args.trace.read_text())
        decisions = replay(data["samples"], args.profile)
        if args.json:
            print(json.dumps(decisions, indent=2))
        else:
            print(f"Replay of {data.get('name', args.trace.name)} [fixture, simulated actions only]")
            for d in decisions:
                print(f"  t+{d['t'] - decisions[0]['t']:>5.0f}s  {d['headline']}")
        return 0
    if args.command == "knob":
        if args.action in ("release", "forget"):  # [knob-actuation-cli]
            try:
                print(json.dumps(knob_release() if args.action == "release" else knob_forget(), indent=2))
            except KnobBusy as error:
                print(f"helix-environment: {error}", file=sys.stderr)
                return 1
            return 0
        snap = build_snapshot(_live_source())
        knob = load_knob()
        if args.action == "status":
            decision = decide(snap, (knob or {}).get("mode") if (knob or {}).get("mode") in PROFILES else "adaptive")
            if args.json:
                print(json.dumps({"schema": KNOB_SCHEMA, "knob": knob, "decision": decision,
                                  "gpu": {k: snap["gpu"][k] for k in ("board_power_w", "limit_requested_w",
                                                                       "limit_enforced_w", "temperature_c")},
                                  "cpu_temperature_c": snap["cpu"]["temperature_c"]}, indent=2))
            else:
                print(render_knob(snap, knob, decision))
            return 0
        result = knob_set(snap, args.mode, args.watts, args.apply,
                          args.expires * 60 if args.expires is not None else None)
        print(json.dumps(result, indent=2))
        if "refused" in result["plan"] or result.get("error"):
            return 1
        if result["applied"] and not result.get("verified"):
            return 3  # applied but not verified: never reported as success
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
