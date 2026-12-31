"use strict";
const E = Estate, $ = E.$;
const ORDER = [["accepted", "accepted", "var(--blue-soft)"], ["integrated", "integrated", "#5b8def"],
  ["candidate_ready", "candidate ready", "var(--orange)"], ["proposed", "proposed", "var(--soft)"], ["retired", "retired", "#3a4252"]];
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };

E.every(30000, async () => {
  const b = await E.api("/api/bagger");
  const offline = b.pilot_timer !== "active";
  const st = $("state");
  st.textContent = (b.owner_hold ? "OWNER HOLD" : "MANUFACTURING") + (offline ? " · factory offline" : "");
  st.classList.toggle("ok", !b.owner_hold && !offline);
  E.text("nodes", `${b.nodes} ledger nodes · ${b.entries} entries`);

  const stack = $("stack"), legend = $("legend");
  stack.textContent = ""; legend.textContent = "";
  const known = ORDER.map((o) => o[0]);
  const rows = ORDER.concat(Object.keys(b.states).filter((k) => !known.includes(k)).map((k) => [k, k.replace("_", " "), "var(--muted)"]));
  for (const [key, label, colour] of rows) {
    const n = b.states[key] || 0;
    if (!n) continue;
    const seg = el("div"); seg.style.width = (100 * n / b.nodes).toFixed(2) + "%"; seg.style.background = colour; stack.appendChild(seg);
    const item = el("span"); const sw = el("span", "sw"); sw.style.background = colour; sw.setAttribute("aria-hidden", "true");
    item.append(sw, document.createTextNode(`${label} ${n}`)); legend.appendChild(item);
  }
  E.text("desk", String(b.desk));
  E.text("register", String(b.open_register));
  if (b.ledger_bytes !== null) {
    E.text("ledger", (b.ledger_bytes / 1e6).toFixed(2) + " MB");
    if (b.ledger_max) E.text("ledger-of", `ledger of ${(b.ledger_max / 1048576).toFixed(0)} MiB`);
    $("ledger").classList.toggle("warn-text", b.ledger_max && b.ledger_bytes / b.ledger_max >= 0.8);
  }

  const bars = $("bars"), days = $("days");
  bars.textContent = ""; days.textContent = "";
  const max = Math.max(1, ...b.days.map((d) => d.entries));
  for (const d of b.days) {
    const bar = el("div", "bar"); bar.appendChild(el("span", "n", String(d.entries)));
    const e = el("div", "e"); e.style.height = Math.max(2, Math.round(100 * d.entries / max)) + "%";
    const a = el("div", "a"); a.style.height = d.entries ? Math.round(100 * d.accepted / d.entries) + "%" : "0";
    e.appendChild(a); bar.appendChild(e); bars.appendChild(bar);
    days.appendChild(el("span", "", d.day.slice(8)));
  }
});
