.pragma library
// Pure logic for the three activity lamps, kept free of QML so scripts/test-activity-lamps.cjs runs the real code.

var MAX_AGE_SECONDS = 15;           // three of the Netdata child's five-second collection intervals

var QUERIES = [
    {context: "systemd.service.cpu.utilization", instance: "systemd_ollama.cpu", mode: "sum", skip: []},
    {context: "system.cpu", instance: "", mode: "sum", skip: ["iowait", "guest", "guest_nice", "idle"]},
    {context: "nvidia_smi.gpu_utilization", instance: "", mode: "gpu", skip: []}
];

// [turn on above, turn off below]; an edge needs two (on) or three (off) consecutive samples.
var BANDS = [[25, 10], [25, 15], [15, 8]];

function url(base, spec) {
    return base + "?contexts=" + encodeURIComponent(spec.context) +
        (spec.instance ? "&scope_instances=" + encodeURIComponent(spec.instance) : "") +
        "&after=-" + MAX_AGE_SECONDS + "&points=3&format=json2&options=jsonwrap%7Cnonzero";
}

// The newest row whose every selected dimension has a value (the in-progress interval is reported as null).
// Returns a number, or null when the sample is missing, stale, partial or malformed: unknown, never idle.
function reduce(spec, payload, nowSeconds) {
    var r = payload && payload.result;
    if (!r || !Array.isArray(r.labels) || !Array.isArray(r.data)) return null;
    var rows = r.data.filter(function(row) {
        return Array.isArray(row) && typeof row[0] === "number" &&
               row[0] >= nowSeconds - MAX_AGE_SECONDS && row[0] <= nowSeconds + 5;
    }).sort(function(a, b) { return b[0] - a[0]; });
    for (var i = 0; i < rows.length; i++) {
        var row = rows[i], sum = 0, complete = true, found = false;
        for (var j = 1; j < r.labels.length; j++) {
            var label = r.labels[j];
            if (spec.mode === "gpu" && label !== "gpu") continue;
            if (spec.skip.indexOf(label) >= 0) continue;
            var cell = row[j], value = Array.isArray(cell) ? cell[0] : cell;
            if (typeof value !== "number" || !isFinite(value) || value < 0) { complete = false; break; }
            sum += value; found = true;
        }
        if (complete && found) return spec.mode === "gpu" ? Math.min(sum, 100) : sum;
    }
    return null;
}

// One lamp's hysteresis. state = {lit, streak}; returns the next state. Unknown extinguishes the lamp.
function step(state, value, band) {
    if (value === null) return {lit: false, streak: 0};
    if (!state.lit) {
        var up = value > band[0] ? state.streak + 1 : 0;
        return up >= 2 ? {lit: true, streak: 0} : {lit: false, streak: up};
    }
    var down = value < band[1] ? state.streak + 1 : 0;
    return down >= 3 ? {lit: false, streak: 0} : {lit: true, streak: down};
}
