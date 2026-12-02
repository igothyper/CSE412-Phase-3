(async function () {
  try {
    const [schema, exps] = await Promise.all([api("/api/schema"), api("/api/experiments")]);
    const rc = n => (schema.tables.find(t => t.name === n) || {}).row_count || 0;
    const obs = rc("observation");
    $("#stats").innerHTML = [
      [exps.length, "experiments"], [rc("machine"), "machines"], [rc("coordinator"), "coordinators"],
      [rc("transducer"), "transducers"], [obs.toLocaleString(), "observations"],
    ].map(([v, l]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  } catch (e) { toast(e.message, true); }

  const kinds = ["idle", "bottleneck", "cycle_time"];
  const host = $("#cards");
  host.innerHTML = kinds.map(k => `<div class="card" id="c-${k}"><div class="empty">Loading…</div></div>`).join("");
  for (const k of kinds) {
    const el = $("#c-" + k);
    try {
      const d = await api("/api/insights/" + k);
      el.innerHTML = `<h3>${esc(d.title)}</h3><p class="desc">${esc(d.description)}</p>
        ${renderBars(d.columns, d.rows, d.label, d.value, d.unit)}
        <details style="margin-top:12px"><summary>Data</summary><div>${renderTable(d.columns, d.rows)}</div></details>
        <details style="margin-top:8px"><summary>SQL</summary><div><pre>${esc(d.sql)}</pre>
        <button class="sm" style="margin-top:8px" data-sql="${k}">Open in SQL console</button></div></details>`;
      el.querySelector("[data-sql]").onclick = () => { sessionStorage.setItem("fabmetric.sql", d.sql); location.href = "sql.html"; };
    } catch (e) {
      el.innerHTML = `<h3>${k}</h3><div class="err-box">${esc(e.message)}</div>`;
    }
  }
})();
