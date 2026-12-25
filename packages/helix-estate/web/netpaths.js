// The estate's network paths, and how to find their Netdata charts (by context and label, never by hard-coded id).
"use strict";
const NetPaths = (() => {
  const E = Estate;
  const ROUTER = "192.168.1.1", NAS = "192.168.1.8", CF = "1.1.1.1";
  const pick = (list, key, value) => list.find((c) => c.labels[key] === value || c.id.replace(/_/g, ".").includes(value));
  // Ping charts on helix: {rtt, loss} chart ids per target host, or null while the ping job is not collecting.
  const ping = async () => {
    const [rtt, loss] = await Promise.all([E.find("helix", "ping.host_rtt"), E.find("helix", "ping.host_packet_loss")]);
    const out = {};
    for (const h of [ROUTER, NAS, CF]) {
      const r = pick(rtt, "host", h), l = pick(loss, "host", h);
      out[h] = r ? { rtt: r.id, loss: l ? l.id : null } : null;
    }
    return out;
  };
  // DNS query-time charts: helix against 1.1.1.1, and the NAS against its own resolver.
  const dns = async () => {
    const [h, n] = await Promise.all([E.find("helix", "dns_query.query_time"), E.find("infernalnexus", "dns_query.query_time")]);
    const cf = pick(h, "server", CF);
    const nas = n.find((c) => c.id.startsWith("dns_query_public")) || n[0];
    return { cf: cf ? cf.id : null, nas: nas ? nas.id : null };
  };
  const nowAvg = async (host, id, dim, after) => {
    const d = await E.data(host, id, after || -30, 1);
    return E.last(E.col(d, dim || d.labels[1]));
  };
  return { ROUTER, NAS, CF, ping, dns, nowAvg };
})();
