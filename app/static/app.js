// ShareWheel · SQL panel (live) and chart tooltips

(function () {
  const shell = document.querySelector(".shell");
  const list = document.getElementById("sql-list");
  const toggle = document.getElementById("toggle-sql");

  // ---- show / hide the panel (remembered) ----
  function applyPanel(on) {
    shell.classList.toggle("sql-off", !on);
    if (toggle) toggle.textContent = on ? "Hide SQL" : "Show SQL";
  }
  let panelOn = localStorage.getItem("sw-sql") !== "off";
  applyPanel(panelOn);
  if (toggle) toggle.addEventListener("click", () => {
    panelOn = !panelOn;
    localStorage.setItem("sw-sql", panelOn ? "on" : "off");
    applyPanel(panelOn);
  });

  // ---- live SQL log ----
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let lastSig = "";

  function render(entries) {
    const sig = entries.length + ":" + (entries.length ? entries[entries.length - 1].t : 0);
    if (sig === lastSig) return;
    lastSig = sig;
    // requests run in parallel threads, so group by request label, newest request on top
    const byReq = new Map();
    for (const e of entries) {
      if (!byReq.has(e.req)) byReq.set(e.req, { req: e.req, items: [], t: 0 });
      const g = byReq.get(e.req);
      g.items.push(e);
      g.t = e.t;
    }
    const groups = [...byReq.values()].sort((a, b) => b.t - a.t);
    if (!groups.length) {
      list.innerHTML = '<p class="empty small">No SQL yet. Every statement the app sends to MySQL appears here.</p>';
      return;
    }
    list.innerHTML = groups.slice(0, 40).map((g) => {
      const isRead = / (GET|HEAD) /.test(g.req);
      const body = g.items.map((e) => {
        const cls = e.error ? "failed" : e.kind;
        const meta = e.kind === "trigger" ? "" :
          `<span class="meta">${e.error ? "" : (e.rows ?? 0) + " row(s) · "}${e.ms ?? 0} ms</span>`;
        const err = e.error ? `<span class="errtxt">ERROR ${esc(e.error)}</span>` : "";
        return `<div class="sql ${cls}">${esc(e.sql)}${err}${meta}</div>`;
      }).join("");
      const head = `${esc(g.req)} · ${g.items.length} statement(s)`;
      return isRead
        ? `<details class="sqlreq"><summary class="req">${head}</summary>${body}</details>`
        : `<div class="sqlreq"><div class="req">${head}</div>${body}</div>`;
    }).join("");
  }

  async function poll() {
    if (!panelOn || !list) return;
    try {
      const r = await fetch("/api/sql-log");
      if (r.ok) render(await r.json());
    } catch (_) { /* server restarting */ }
  }
  window.swRefreshSql = poll;
  poll();
  setInterval(poll, 1500);

  // ---- chart tooltips: any element with data-tip inside .chart ----
  document.querySelectorAll(".chart").forEach((chart) => {
    const tip = chart.querySelector(".tip");
    if (!tip) return;
    chart.addEventListener("mousemove", (ev) => {
      const t = ev.target.closest("[data-tip]");
      if (!t) { tip.style.display = "none"; return; }
      tip.innerHTML = t.dataset.tip;
      tip.style.display = "block";
      const box = chart.getBoundingClientRect();
      let x = ev.clientX - box.left + 12;
      if (x + tip.offsetWidth > box.width) x = ev.clientX - box.left - tip.offsetWidth - 12;
      tip.style.left = x + "px";
      tip.style.top = (ev.clientY - box.top - 10) + "px";
    });
    chart.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  });

  // ---- confirm dangerous buttons ----
  document.querySelectorAll("form[data-confirm]").forEach((f) =>
    f.addEventListener("submit", (ev) => { if (!confirm(f.dataset.confirm)) ev.preventDefault(); }));
})();
