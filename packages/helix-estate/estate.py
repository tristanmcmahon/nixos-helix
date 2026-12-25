#!/usr/bin/env python3
"""helix-estate: the Gaze estate dashboard.

One process, four fixed-title windows (Hosts, Bagger, Connectivity, Traffic) that Gaze binds by app id and caption.
A loopback-only HTTP server serves the pages and three read-only data routes:

  /api/nd/data   a GET proxy to the Netdata parent, limited to the estate's hosts and to chart ids, nothing else
  /api/nd/find   chart ids on a host whose context (or id prefix) is in an allow-list, so pages need no hard-coded ids
  /api/local     Helix's own CPU temperatures from hwmon (this build of Netdata has no sensors collector)
  /api/bagger    a synopsis of the hamLife programme ledger, read with hamLife's own loader; it never writes

The browser profile is off the record: no cache or storage is written to disk.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(os.environ.get("HELIX_ESTATE_WEB", Path(__file__).resolve().parent / "web"))
PARENT = os.environ.get("HELIX_ESTATE_PARENT", "http://192.168.1.8:19999").rstrip("/")
HOSTS = ("helix", "infernalnexus")
HAMLIFE = Path(os.environ.get("HELIX_ESTATE_HAMLIFE", "~/Projects/hamlife-pilot")).expanduser()
STATE = Path(os.environ.get("HELIX_ESTATE_STATE", "~/.local/state/hamlife/pilot-v1")).expanduser()
HWMON = Path(os.environ.get("HELIX_ESTATE_HWMON", "/sys/class/hwmon"))
APP_ID = "org.helix.estate"
WINDOWS = (("hosts", "Estate · Hosts"), ("bagger", "Estate · Bagger"),
           ("connectivity", "Estate · Connectivity"), ("traffic", "Estate · Traffic"))

CHART_ID = re.compile(r"^[A-Za-z0-9_.:/@+-]{1,200}$")
DIMS = re.compile(r"^[A-Za-z0-9_.,| -]{0,200}$")
GROUPS = ("average", "max", "min", "sum")
# What /api/nd/find may list: exact contexts, or chart-id prefixes (the NAS's sensors charts have no stable context).
FIND_CONTEXTS = frozenset({"ping.host_rtt", "ping.host_packet_loss", "dns_query.query_time", "dns_query.query_status",
                           "nvidia_smi.gpu_utilization", "nvidia_smi.gpu_temperature", "nvidia_smi.gpu_power_draw",
                           "nvidia_smi.gpu_performance_state", "smartctl.device_temperature", "mdstat.mdstat_health"})
FIND_PREFIXES = ("sensors.temperature_", "mdstat.md", "disk_space.")
STATIC = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
TIMEOUT = 8


class Cache:
    """A small time-bounded cache, so four windows polling the same thing cost one upstream request."""

    def __init__(self):
        self._lock, self._items = threading.Lock(), {}

    def get(self, key, ttl, make):
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
            if hit and now - hit[0] < ttl:
                return hit[1]
        value = make()
        with self._lock:
            self._items[key] = (time.monotonic(), value)
        return value


CACHE = Cache()


def _fetch_json(url):
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
        return json.loads(r.read(16 * 1024 * 1024))


def nd_data(q):
    host, chart = q.get("host", ""), q.get("chart", "")
    if host not in HOSTS or not CHART_ID.match(chart) or ".." in chart:
        raise ValueError("host or chart refused")
    try:
        after, points = int(q.get("after", "-600")), int(q.get("points", "60"))
    except ValueError:
        raise ValueError("after/points must be integers")
    if not (-31 * 86400 <= after <= 0 and 1 <= points <= 2000):
        raise ValueError("after/points out of range")
    group = q.get("group", "average")
    dims = q.get("dimensions", "")
    if group not in GROUPS or not DIMS.match(dims):
        raise ValueError("group or dimensions refused")
    params = {"chart": chart, "after": after, "points": points, "group": group, "format": "json", "options": "seconds,abs"}
    if dims:
        params["dimensions"] = dims
    url = f"{PARENT}/host/{host}/api/v1/data?" + urllib.parse.urlencode(params)
    return CACHE.get(url, 4, lambda: _fetch_json(url))


def _charts(host):
    def make():
        charts = _fetch_json(f"{PARENT}/host/{host}/api/v1/charts").get("charts", {})
        out = []
        for cid, c in charts.items():
            ctx = c.get("context", "")
            if ctx in FIND_CONTEXTS or cid.startswith(FIND_PREFIXES):
                labels = c.get("chart_labels") or {}
                out.append({"id": cid, "context": ctx, "title": c.get("title", ""), "units": c.get("units", ""),
                            "labels": {k: str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}})
        return out
    return CACHE.get(("charts", host), 120, make)


def nd_find(q):
    host, want = q.get("host", ""), q.get("context", "")
    if host not in HOSTS or not (want in FIND_CONTEXTS or (want.startswith(FIND_PREFIXES) and CHART_ID.match(want))):
        raise ValueError("host or context refused")
    return [c for c in _charts(host) if c["context"] == want or c["id"].startswith(want)]


def local_temps():
    """CPU temperatures from hwmon: k10temp (AMD) or coretemp (Intel). Values in degrees Celsius."""
    out = []
    for d in sorted(HWMON.glob("hwmon*")):
        try:
            name = (d / "name").read_text().strip()
        except OSError:
            continue
        if name not in ("k10temp", "coretemp"):
            continue
        for inp in sorted(d.glob("temp*_input")):
            label_file = d / inp.name.replace("_input", "_label")
            try:
                label = label_file.read_text().strip() if label_file.exists() else inp.name
                out.append({"chip": name, "label": label, "c": round(int(inp.read_text().strip()) / 1000, 1)})
            except (OSError, ValueError):
                continue
    return {"temps": out}


def _timer_active(unit):
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=3)
        return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def bagger():
    def make():
        if str(HAMLIFE) not in sys.path:
            sys.path.insert(0, str(HAMLIFE))
        try:
            from hamlife import programme  # read-only loader; never writes
        except Exception as exc:  # pragma: no cover - depends on the pilot checkout
            return {"error": f"hamLife loader unavailable: {type(exc).__name__}"}
        view, err = programme.load(STATE)
        if view is None:
            return {"error": f"ledger unreadable: {err}"}
        states, desk = {}, 0
        for n in view["nodes"]:
            states[n["state"]] = states.get(n["state"], 0) + 1
            owner = n.get("owner") or {}
            if n["state"] == "candidate_ready" and n["kind"] == "capability" and owner.get("okind") == "acceptance":
                desk += 1
        days = {}
        for ev in view.get("events", []):
            day = str(ev.get("at", ""))[:10]
            d = days.setdefault(day, {"entries": 0, "accepted": 0})
            d["entries"] += 1
            if ev.get("type") == "advance" and ev.get("state") == "accepted":
                d["accepted"] += 1
        recent = [{"day": k, **days[k]} for k in sorted(days)[-14:]]
        try:
            size = (STATE / programme.FILE).stat().st_size
        except OSError:
            size = None
        return {
            "nodes": len(view["nodes"]), "states": states, "desk": desk,
            "entries": view.get("entries"), "ledger_bytes": size, "ledger_max": getattr(programme, "MAX_BYTES", None),
            "open_register": sum(1 for r in view.get("register", []) if not r.get("closure")),
            "owner_hold": (STATE / "owner-hold.json").exists(),
            "pilot_timer": _timer_active("hamlife-pilot.timer"),
            "days": recent,
        }
    return CACHE.get("bagger", 30, make)


ROUTES = {"/api/nd/data": nd_data, "/api/nd/find": nd_find, "/api/local": lambda q: local_temps(),
          "/api/bagger": lambda q: bagger()}


class Handler(BaseHTTPRequestHandler):
    server_version = "helix-estate"

    def log_message(self, *a):  # keep the journal quiet
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path in ROUTES:
            q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
            try:
                body, code = json.dumps(ROUTES[url.path](q)).encode(), 200
            except ValueError as exc:
                body, code = json.dumps({"error": str(exc)}).encode(), 400
            except Exception as exc:
                body, code = json.dumps({"error": f"upstream: {type(exc).__name__}"}).encode(), 502
            return self._send(code, body, "application/json")
        name = url.path.lstrip("/") or "hosts.html"
        path = (WEB / name).resolve()
        if path.parent != WEB.resolve() or path.suffix not in STATIC or not path.is_file():
            return self._send(404, b"not found", "text/plain")
        return self._send(200, path.read_bytes(), STATIC[path.suffix])


def serve(port=0):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def single_instance():
    """Only one estate process: a second launch would duplicate windows and make every Gaze slot ambiguous."""
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
    fh = open(runtime / "helix-estate.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return fh


def main(argv):
    if "--serve-only" in argv:  # development: pages in an ordinary browser
        httpd = serve(int(os.environ.get("HELIX_ESTATE_PORT", "19990")))
        print(f"http://127.0.0.1:{httpd.server_address[1]}/hosts.html", flush=True)
        threading.Event().wait()
        return 0
    lock = single_instance()
    if lock is None:
        print("helix-estate is already running", file=sys.stderr)
        return 0
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QColor
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication(argv)
    app.setApplicationName("helix-estate")
    app.setDesktopFileName(APP_ID)
    httpd = serve()
    port = httpd.server_address[1]
    profile = QWebEngineProfile(app)  # no storage name: off the record, nothing written to disk
    zoom = float(os.environ.get("HELIX_ESTATE_ZOOM", "2.0"))
    views = []
    for key, title in WINDOWS:
        view = QWebEngineView()
        page = QWebEnginePage(profile, view)
        page.setBackgroundColor(QColor("#0b0e13"))
        view.setPage(page)
        # Pages are laid out for half the cell's device pixels; Chromium resets zoom per load, so reapply it.
        page.loadFinished.connect(lambda _ok, v=view: v.setZoomFactor(zoom))
        view.setWindowTitle(title)
        view.resize(1920, 1080)
        view.load(QUrl(f"http://127.0.0.1:{port}/{key}.html"))
        view.show()
        views.append((key, view))
    if "--screenshot" in argv:  # development: render off screen (QT_QPA_PLATFORM=offscreen), save PNGs, quit
        from PySide6.QtCore import QTimer
        out = Path(argv[argv.index("--screenshot") + 1])
        sizes = {"hosts": (1920, 2160), "bagger": (1921, 812), "connectivity": (1921, 676), "traffic": (1921, 628)}
        for key, view in views:
            view.resize(*sizes[key])

        def shoot():
            for key, view in views:
                view.grab().save(str(out / f"{key}.png"))
            app.quit()
        QTimer.singleShot(int(os.environ.get("HELIX_ESTATE_SHOT_MS", "9000")), shoot)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
