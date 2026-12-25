"use strict";
const E = Estate, $ = E.$;
const DAY = -86400, PTS = 96;
const chips = {};
const renderChips = () => {
  const box = $("chips"); box.textContent = "";
  for (const [t, warn] of Object.values(chips)) {
    const c = document.createElement("span"); c.className = "chip";
    const d = document.createElement("span"); d.className = "dot" + (warn ? " warn" : ""); d.setAttribute("aria-hidden", "true");
    c.append(d, document.createTextNode(t)); box.appendChild(c);
  }
};
const temps = (id, items) => {
  const box = $(id); box.textContent = "";
  for (const [k, v] of items) {
    const t = document.createElement("div"); t.className = "temp";
    const l = document.createElement("span"); l.className = "muted"; l.textContent = k;
    const b = document.createElement("b"); b.textContent = v;
    t.append(l, b); box.appendChild(t);
  }
};
const meter = (id, frac, warn) => {
  $(id).style.width = Math.max(0, Math.min(100, 100 * frac)).toFixed(1) + "%";
  $(id).parentElement.classList.toggle("warn", !!warn);
};
const space = async (host, mount) => {
  const d = await E.data(host, "disk_space." + mount, -60, 1);
  const used = E.last(E.col(d, "used")), avail = E.last(E.col(d, "avail")), root = E.last(E.col(d, "reserved for root")) || 0;
  return { used, total: used + avail + root, frac: used / (used + avail + root) };
};
const firstId = async (host, ctx, match) => {
  const list = await E.find(host, ctx);
  const hit = list.find((c) => !match || c.id.includes(match));
  return hit ? hit.id : null;
};
const tib = (gib) => (gib / 1024).toFixed(2) + " TiB";

async function helix() {
  const [cpu, cpuNow, ram, up, wr, wrHour, root, local] = await Promise.all([
    E.data("helix", "system.cpu", DAY, PTS), E.data("helix", "system.cpu", -30, 1), E.data("helix", "system.ram", -30, 1),
    E.data("helix", "system.uptime", -30, 1), E.data("helix", "disk.nvme0n1", DAY, PTS, { dimensions: "writes" }),
    E.data("helix", "disk.nvme0n1", -3600, 1, { dimensions: "writes" }), space("helix", "/"), E.api("/api/local"),
  ]);
  const cpuNowV = E.last(E.sumBut(cpuNow, ["idle"]));
  E.text("h-cpu", E.fmt.pct(cpuNowV));
  E.spark($("h-cpu-s"), E.sumBut(cpu, ["idle"]), 60);
  const ramRow = ram.rows[ram.rows.length - 1] || [];
  const ramTotal = ram.labels.reduce((s, l, i) => (i ? s + (ramRow[i] || 0) : s), 0), ramUsed = E.last(E.col(ram, "used"));
  E.text("h-mem", E.fmt.gib(ramUsed)); E.text("h-mem-of", "of " + E.fmt.gib(ramTotal)); meter("h-mem-m", ramUsed / ramTotal);
  const upS = E.last(E.col(up, "uptime"));
  E.text("h-up", "up " + E.fmt.up(upS)); chips.helix = ["helix up " + E.fmt.up(upS), false];
  // nvme0 writes in KiB/s; a day at the last hour's rate, in GB.
  const perDay = (E.last(E.col(wrHour, "writes")) || 0) * 1024 * 86400 / 1e9;
  E.text("h-wr", perDay >= 1000 ? (perDay / 1000).toFixed(2) + " TB/day" : perDay.toFixed(1) + " GB/day");
  E.spark($("h-wr-s"), E.col(wr, "writes"), 60, perDay > 200);
  $("h-wr").classList.toggle("warn-text", perDay > 200);
  E.text("h-root", `root ${root.used.toFixed(0)} / ${root.total.toFixed(0)} GiB`);
  if (perDay > 200) chips.writes = ["helix writing " + (perDay / 1000).toFixed(1) + " TB/day", true]; else delete chips.writes;

  const [gpuId, powId, tmpId, psId, nvTempId] = await Promise.all([
    firstId("helix", "nvidia_smi.gpu_utilization"), firstId("helix", "nvidia_smi.gpu_power_draw"),
    firstId("helix", "nvidia_smi.gpu_temperature"), firstId("helix", "nvidia_smi.gpu_performance_state"),
    firstId("helix", "smartctl.device_temperature", "nvme0"),
  ]);
  const t = [];
  for (const name of ["Tctl", "Tccd1"]) {
    const hit = local.temps.find((x) => x.label === name);
    if (hit) t.push([name === "Tctl" ? "CPU Tctl" : "CPU die", hit.c.toFixed(0) + " °C"]);
  }
  if (gpuId) {
    const [g, gNow, p, tg, ps] = await Promise.all([
      E.data("helix", gpuId, DAY, PTS), E.data("helix", gpuId, -30, 1),
      powId ? E.data("helix", powId, -30, 1) : null, tmpId ? E.data("helix", tmpId, -30, 1) : null, psId ? E.data("helix", psId, -30, 1) : null,
    ]);
    E.text("h-gpu", E.fmt.pct(E.last(E.col(gNow, gNow.labels[1]))));
    E.spark($("h-gpu-s"), E.col(g, g.labels[1]), 60);
    let pstate = "";
    if (ps && ps.rows.length) { const r = ps.rows[ps.rows.length - 1]; const i = r.findIndex((v, k) => k && v); if (i > 0) pstate = ps.labels[i].toUpperCase(); }
    const watts = p ? E.last(E.col(p, p.labels[1])) : null;
    E.text("h-gpu-sub", [pstate, watts === null ? "" : watts.toFixed(0) + " W"].filter(Boolean).join(" · "));
    if (tg) t.push(["GPU", E.last(E.col(tg, tg.labels[1])).toFixed(0) + " °C"]);
  }
  if (nvTempId) { const nv = await E.data("helix", nvTempId, -120, 1); const v = E.last(E.col(nv, nv.labels[1])); if (v !== null) t.push(["NVMe", v.toFixed(0) + " °C"]); }
  temps("h-temps", t);
}

async function nas() {
  const [cpu, cpuNow, ram, load, up, v1, usb] = await Promise.all([
    E.data("infernalnexus", "system.cpu", DAY, PTS), E.data("infernalnexus", "system.cpu", -30, 1),
    E.data("infernalnexus", "system.ram", -30, 1), E.data("infernalnexus", "system.load", -30, 1),
    E.data("infernalnexus", "system.uptime", -30, 1), space("infernalnexus", "/volume1"), space("infernalnexus", "/volumeUSB1/usbshare"),
  ]);
  E.text("n-cpu", E.fmt.pct(E.last(E.sumBut(cpuNow, ["idle"]))));
  E.spark($("n-cpu-s"), E.sumBut(cpu, ["idle"]), 60);
  E.text("n-load", "load " + (E.last(E.col(load, "load1")) || 0).toFixed(2));
  const row = ram.rows[ram.rows.length - 1] || [];
  const total = ram.labels.reduce((s, l, i) => (i ? s + (row[i] || 0) : s), 0), used = E.last(E.col(ram, "used"));
  E.text("n-mem", E.fmt.gib(used)); E.text("n-mem-of", "of " + E.fmt.gib(total)); meter("n-mem-m", used / total);
  const upS = E.last(E.col(up, "uptime"));
  E.text("n-up", "up " + E.fmt.up(upS)); chips.nas = ["infernalnexus up " + E.fmt.up(upS), false];
  for (const [id, s] of [["v1", v1], ["usb", usb]]) {
    E.text("n-" + id, tib(s.used)); E.text("n-" + id + "-of", "of " + tib(s.total));
    meter("n-" + id + "-m", s.frac, s.frac >= 0.9);
    $("n-" + id).classList.toggle("warn-text", s.frac >= 0.9);
  }
  if (usb.frac >= 0.9) chips.usb = [`usbshare ${(100 * usb.frac).toFixed(0)}% full`, true]; else delete chips.usb;
  if (v1.frac >= 0.9) chips.v1 = [`volume1 ${(100 * v1.frac).toFixed(0)}% full`, true]; else delete chips.v1;

  const t = [];
  const sensors = (await E.find("infernalnexus", "sensors.temperature_")).filter((c) => c.id.endsWith("_input"));
  if (sensors.length) {
    const vals = await Promise.all(sensors.map((c) => E.data("infernalnexus", c.id, -60, 1).then((d) => E.last(E.col(d, d.labels[1])))));
    const max = Math.max(...vals.filter((v) => v !== null));
    if (isFinite(max)) t.push(["CPU cores, hottest", max.toFixed(0) + " °C"]);
  }
  const arrays = (await E.find("infernalnexus", "mdstat.md")).filter((c) => /^mdstat\.md\d+_disks$/.test(c.id));
  if (arrays.length) {
    const ds = await Promise.all(arrays.map((c) => E.data("infernalnexus", c.id, -60, 1)));
    const down = ds.reduce((s, d) => s + (E.last(E.col(d, "down")) || 0), 0);
    const inuse = ds.map((d) => E.last(E.col(d, "inuse")) || 0);
    t.push(["RAID", down ? `${down} disk(s) down` : `${arrays.length} arrays · ${Math.min(...inuse)} disks each`]);
    chips.raid = [down ? `RAID: ${down} disk(s) down` : `RAID ${arrays.length} arrays healthy`, down > 0];
  }
  temps("n-temps", t);
}

E.clock("clock");
E.every(10000, async () => { await Promise.all([helix(), nas()]); renderChips(); });
