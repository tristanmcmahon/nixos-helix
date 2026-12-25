// Estate dashboard helpers shared by the four pages. Everything is read from this app's own loopback server.
"use strict";
const Estate = (() => {
  const api = async (path, params) => {
    const r = await fetch(path + (params ? "?" + new URLSearchParams(params) : ""), { cache: "no-store" });
    const j = await r.json();
    if (!r.ok || j.error) throw new Error(j.error || r.status);
    return j;
  };
  // Netdata data: rows oldest first; each row [t, ...dims] in labels order.
  const data = async (host, chart, after, points, extra) => {
    const j = await api("/api/nd/data", Object.assign({ host, chart, after, points }, extra || {}));
    const rows = (j.data || []).slice().sort((a, b) => a[0] - b[0]);
    return { labels: j.labels || [], rows };
  };
  const find = (host, context) => api("/api/nd/find", { host, context });
  const col = (d, name) => { const i = d.labels.indexOf(name); return d.rows.map((r) => (i < 0 || r[i] === null ? null : Math.abs(r[i]))); };
  const sumBut = (d, skip) => d.rows.map((r) => {
    if (r.slice(1).every((v) => v === null)) return null;
    return d.labels.reduce((s, l, i) => (i === 0 || skip.includes(l) ? s : s + Math.abs(r[i] || 0)), 0);
  });
  const last = (vals) => { for (let i = vals.length - 1; i >= 0; i--) if (vals[i] !== null) return vals[i]; return null; };
  // A sparkline path for a 400×h viewBox; nulls break the line (a powered-off or suspended host).
  const sparkPath = (vals, h) => {
    const nums = vals.filter((v) => v !== null);
    const max = Math.max(...nums, 1e-9), n = vals.length;
    let d = "", pen = false;
    vals.forEach((v, i) => {
      if (v === null) { pen = false; return; }
      const x = (400 * i / Math.max(1, n - 1)).toFixed(1), y = (h - 2 - (h - 4) * v / max).toFixed(1);
      d += (pen ? " L" : " M") + x + " " + y; pen = true;
    });
    return d.trim();
  };
  // Spans with no data (host off or suspended) as a dashed baseline, so a gap reads as "no data", not a glitch.
  const gapPath = (vals, h) => {
    const n = vals.length, x = (i) => (400 * i / Math.max(1, n - 1)).toFixed(1);
    let d = "", start = -1;
    vals.concat([0]).forEach((v, i) => {
      if (v === null && start < 0) start = Math.max(0, i - 1);
      if (v !== null && start >= 0) { d += ` M${x(start)} ${h - 2} L${x(Math.min(i, n - 1))} ${h - 2}`; start = -1; }
    });
    return d.trim();
  };
  const spark = (el, vals, h, warn) => {
    const ns = "http://www.w3.org/2000/svg";
    el.setAttribute("viewBox", `0 0 400 ${h}`);
    el.setAttribute("preserveAspectRatio", "none");
    el.style.height = h + "px";
    el.classList.toggle("warn", !!warn);
    let [gap, line] = el.querySelectorAll("path");
    if (!line) {
      gap = document.createElementNS(ns, "path"); gap.setAttribute("class", "gap");
      line = document.createElementNS(ns, "path"); el.append(gap, line);
    }
    gap.setAttribute("d", gapPath(vals, h));
    line.setAttribute("d", sparkPath(vals, h));
  };
  const $ = (id) => document.getElementById(id);
  const text = (id, v) => { const e = $(id); if (e) e.textContent = v; };
  const fmt = {
    pct: (v) => (v === null ? "–" : v.toFixed(1) + "%"),
    gib: (mib) => (mib === null ? "–" : (mib / 1024).toFixed(1) + " GiB"),
    tb: (gib) => (gib === null ? "–" : (gib / 1024).toFixed(2) + " TB"),
    ms: (v) => (v === null ? "–" : v.toFixed(1) + " ms"),
    up: (s) => {
      if (s === null) return "–";
      const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
      return d ? `${d} d ${h} h` : h ? `${h} h ${m} m` : `${m} m`;
    },
  };
  // Run fn now and every `ms`; a failure marks the page stale instead of blanking it.
  const every = (ms, fn) => {
    const stale = document.createElement("div");
    stale.className = "stale";
    document.body.appendChild(stale);
    const tick = async () => {
      try { await fn(); stale.textContent = ""; }
      catch (e) { stale.textContent = "stale: " + e.message; }
    };
    tick();
    setInterval(tick, ms);
  };
  const clock = (id) => {
    const f = () => text(id, new Date().toLocaleString("en-NZ", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));
    f(); setInterval(f, 15000);
  };
  return { api, data, find, col, sumBut, last, spark, $, text, fmt, every, clock };
})();
