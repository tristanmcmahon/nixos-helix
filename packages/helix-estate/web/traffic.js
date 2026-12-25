"use strict";
const E = Estate, N = NetPaths, $ = E.$;
const DAY = -86400, PTS = 96, H = 34;
const mbit = (kbit) => (kbit === null ? "–" : (kbit / 1000).toFixed(2) + " Mbit/s");
const both = (d) => d.rows.map((r) => (r[1] === null && r[2] === null ? null : Math.abs(r[1] || 0) + Math.abs(r[2] || 0)));

E.every(30000, async () => {
  const [hn, nn, p, d] = await Promise.all([
    E.data("helix", "system.net", DAY, PTS), E.data("infernalnexus", "system.net", DAY, PTS), N.ping(), N.dns(),
  ]);
  E.spark($("s-hnet"), both(hn), H); E.text("v-hnet", mbit(E.last(both(hn))) + " now");
  E.spark($("s-nnet"), both(nn), H); E.text("v-nnet", mbit(E.last(both(nn))) + " now");
  if (p[N.CF]) {
    const r = await E.data("helix", p[N.CF].rtt, DAY, PTS, { dimensions: "avg" });
    const v = E.col(r, "avg"); E.spark($("s-cf"), v, H); E.text("v-cf", E.fmt.ms(E.last(v)) + " now");
  } else { E.spark($("s-cf"), Array(PTS).fill(null), H); E.text("v-cf", "ping job not collecting yet"); }
  const series = d.cf ? E.data("helix", d.cf, DAY, PTS) : d.nas ? E.data("infernalnexus", d.nas, DAY, PTS) : null;
  if (series) {
    const s = await series, v = E.col(s, s.labels[1]).map((x) => (x === null ? null : x * 1000));
    E.spark($("s-dns"), v, H, true);
    E.text("v-dns", E.fmt.ms(E.last(v)) + (d.cf ? " via 1.1.1.1" : " via NAS resolver"));
  }
});
