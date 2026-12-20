#!/usr/bin/env node
// Offline fixture for the activity lamps' logic. Payloads are real Netdata v2 responses from the Helix host:
// "active" rows were observed while local inference was running (GPU 95%, ollama.service about 449% of one core);
// "idle" payloads were captured moments after it ended. Timestamps are shifted so freshness is deterministic.
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const source = fs.readFileSync(path.join(__dirname, "..", "plasmoids", "org.alienrobot.helixactivity",
    "contents", "code", "activity.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const Activity = new Function(source + "\nreturn {QUERIES, BANDS, MAX_AGE_SECONDS, url, reduce, step};")();
const FIXTURES = {"active": {"gpu": {"result": {"labels": ["time", "gpu"], "data": [[1797194030, [null]], [1797194025, [95]], [1797194020, [95]]]}}, "llm": {"result": {"labels": ["time", "user", "system"], "data": [[1797194030, [null], [null]], [1797194025, [447.39452], [1.5205113]], [1797194020, [446.7498], [1.674542]]]}}, "cpu": {"result": {"labels": ["time", "softirq", "irq", "user", "system", "iowait"], "data": [[1797194030, [null], [null], [null], [null], [null]], [1797194025, [0.1405346], [0.3362798], [32.009248], [1.4932044], [0.1806902]]]}}}, "idle": {"llm": {"result": {"labels": ["time", "user", "system"], "data": [[1797194145, [null], [null]], [1797194140, [0], [0]], [1797194135, [0], [0]]]}}, "cpu": {"result": {"labels": ["time", "softirq", "irq", "user", "system", "iowait"], "data": [[1797194145, [null], [null], [null], [null], [null]], [1797194140, [0.0826993], [0.4460578], [7.4620016], [2.120189], [0.2882307]], [1797194135, [0.0625313], [0.3751876], [2.263632], [1.4257129], [0.1375688]]]}}, "gpu": {"result": {"labels": ["time", "gpu"], "data": [[1797194145, [null]], [1797194140, [2]], [1797194135, [2]]]}}}};

let checks = 0;
function check(name, fn) { fn(); checks++; }
// Re-time a captured payload so its newest row is `age` seconds old at `now`.
function retime(payload, now, age) {
    const copy = JSON.parse(JSON.stringify(payload));
    const newest = Math.max(...copy.result.data.map(r => r[0]));
    copy.result.data.forEach(r => { r[0] = r[0] - newest + now - age; });
    return copy;
}
const now = 1_800_000_000;

check("lamp order is LLM, CPU, GPU and the LLM is declared a proxy of the ollama service", () => {
    assert.deepStrictEqual(Activity.QUERIES.map(q => q.context),
        ["systemd.service.cpu.utilization", "system.cpu", "nvidia_smi.gpu_utilization"]);
    assert.strictEqual(Activity.QUERIES[0].instance, "systemd_ollama.cpu");
});

check("GPU reads the single gpu dimension of the newest complete row and ignores the in-progress null row", () => {
    const p = retime(FIXTURES.active.gpu, now, 0);
    assert.ok(p.result.data.some(r => r.slice(1).some(c => c[0] === null)), "fixture should contain the in-progress row");
    assert.strictEqual(Activity.reduce(Activity.QUERIES[2], p, now + 2), 95);
    assert.strictEqual(Activity.reduce(Activity.QUERIES[2], retime(FIXTURES.idle.gpu, now, 0), now + 2) < Activity.BANDS[2][1], true);
});

check("CPU is busy time: iowait is not counted as busy", () => {
    const p = retime(FIXTURES.active.cpu, now, 0);
    const labels = p.result.labels;
    const row = p.result.data.filter(r => r.slice(1).every(c => c[0] !== null)).sort((a, b) => b[0] - a[0])[0];
    let expected = 0, io = 0;
    labels.slice(1).forEach((l, i) => { if (l === "iowait") io = row[i + 1][0]; else expected += row[i + 1][0]; });
    assert.ok(labels.includes("iowait"), "fixture should include an iowait dimension");
    const got = Activity.reduce(Activity.QUERIES[1], p, now + 2);
    assert.ok(Math.abs(got - expected) < 1e-9, `busy ${got} should equal non-iowait sum ${expected}`);
    assert.ok(io >= 0);
});

check("LLM is the ollama service's CPU in percent of one core and may exceed 100", () => {
    const p = retime(FIXTURES.active.llm, now, 0);
    const got = Activity.reduce(Activity.QUERIES[0], p, now + 2);
    assert.ok(Math.abs(got - (447.39452 + 1.5205113)) < 1e-9 && got > 100, `during inference: ${got}`);
    const idle = Activity.reduce(Activity.QUERIES[0], retime(FIXTURES.idle.llm, now, 0), now + 2);
    assert.ok(idle !== null && idle < Activity.BANDS[0][1], `idle: ${idle}`);
});

check("a stale sample is unknown, not idle", () => {
    for (const q of [0, 1, 2]) {
        const key = ["llm", "cpu", "gpu"][q];
        assert.strictEqual(Activity.reduce(Activity.QUERIES[q], retime(FIXTURES.active[key], now, Activity.MAX_AGE_SECONDS + 1), now), null);
        assert.notStrictEqual(Activity.reduce(Activity.QUERIES[q], retime(FIXTURES.active[key], now, 5), now), null);
    }
});

check("a row with any missing dimension is skipped; all rows incomplete is unknown", () => {
    const p = retime(FIXTURES.active.cpu, now, 0);
    const damaged = JSON.parse(JSON.stringify(p));
    damaged.result.data.forEach(r => { r[1] = [null]; });
    assert.strictEqual(Activity.reduce(Activity.QUERIES[1], damaged, now), null);
});

check("malformed, empty and error payloads are unknown", () => {
    for (const bad of [null, {}, {result: {}}, {result: {labels: ["time", "gpu"], data: []}},
                       {result: {labels: ["time", "gpu"], data: [[now, [-1]]]}}, {result: {labels: ["time", "gpu"], data: [[now, ["x"]]]}}]) {
        assert.strictEqual(Activity.reduce(Activity.QUERIES[2], bad, now), null);
    }
});

check("only the LLM query is scoped to an instance; no catalogue request exists", () => {
    const base = "http://127.0.0.1:19999/api/v2/data";
    const urls = Activity.QUERIES.map(q => Activity.url(base, q));
    assert.ok(urls[0].includes("scope_instances=systemd_ollama.cpu"));
    assert.ok(!urls[1].includes("scope_instances") && !urls[2].includes("scope_instances"));
    urls.forEach(u => { assert.ok(u.startsWith(base + "?contexts=")); assert.ok(!u.includes("/charts")); });
});

check("hysteresis: one spike does not light, two do; one dip does not extinguish, three do", () => {
    const band = Activity.BANDS[1];                       // CPU
    let s = {lit: false, streak: 0};
    s = Activity.step(s, 90, band); assert.strictEqual(s.lit, false);
    s = Activity.step(s, 5, band);  assert.strictEqual(s.lit, false);       // the spike did not persist
    s = Activity.step(s, 90, band); s = Activity.step(s, 90, band); assert.strictEqual(s.lit, true);
    s = Activity.step(s, 5, band);  assert.strictEqual(s.lit, true);        // a single dip
    s = Activity.step(s, 90, band); assert.strictEqual(s.lit, true);        // recovered: streak resets
    s = Activity.step(s, 5, band); s = Activity.step(s, 5, band); assert.strictEqual(s.lit, true);
    s = Activity.step(s, 5, band);  assert.strictEqual(s.lit, false);
});

check("values between the bands never change the state, and unknown extinguishes and resets", () => {
    const band = Activity.BANDS[1];
    let s = {lit: true, streak: 0};
    for (let i = 0; i < 10; i++) s = Activity.step(s, (band[0] + band[1]) / 2, band);
    assert.strictEqual(s.lit, true);
    s = Activity.step(s, null, band);
    assert.deepStrictEqual(s, {lit: false, streak: 0});
});

console.log(`activity lamp fixtures: ${checks} checks passed`);
