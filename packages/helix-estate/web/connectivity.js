"use strict";
const E = Estate, N = NetPaths, $ = E.$;
E.text("router-ip", N.ROUTER); E.text("nas-ip", N.NAS); E.text("cf-ip", N.CF);

const show = (lblId, nodeId, ms, loss) => {
  const lbl = $(lblId);
  const bad = loss !== null && loss >= 50;
  lbl.textContent = ms === null ? "no data" : bad ? `${loss.toFixed(0)}% loss` : E.fmt.ms(ms) + (loss ? ` · ${loss.toFixed(0)}% loss` : "");
  lbl.classList.toggle("warn", bad || (loss !== null && loss > 0));
  if (nodeId) $(nodeId).classList.toggle("down", bad);
};

E.every(10000, async () => {
  const [p, d] = await Promise.all([N.ping(), N.dns()]);
  const losses = [];
  for (const [host, lbl, node] of [[N.ROUTER, "l-router", "n-router"], [N.NAS, "l-nas", "n-nas"], [N.CF, "l-cf", "n-cf"]]) {
    if (!p[host]) { show(lbl, node, null, null); continue; }
    const [ms, loss] = await Promise.all([N.nowAvg("helix", p[host].rtt, "avg"), p[host].loss ? N.nowAvg("helix", p[host].loss) : null]);
    show(lbl, node, ms, loss);
    if (loss !== null) losses.push(loss);
  }
  const cf = d.cf ? await N.nowAvg("helix", d.cf) : null;
  E.text("l-dns", cf === null ? "DNS: no data" : "DNS query " + E.fmt.ms(cf * 1000));
  const nas = d.nas ? await N.nowAvg("infernalnexus", d.nas) : null;
  E.text("l-resolver", nas === null ? "NAS resolver: no data" : "NAS resolver, public A: " + E.fmt.ms(nas * 1000));
  E.text("loss", !losses.length ? "ping job not collecting yet" :
    losses.every((l) => l === 0) ? "0% loss on every path" : `packet loss on ${losses.filter((l) => l > 0).length} path(s)`);
});
