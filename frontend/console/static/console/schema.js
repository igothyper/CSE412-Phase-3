let tables = [], open = false;

function draw() {
  const f = $("#filter").value.trim().toLowerCase();
  const vis = tables.filter(t => !f || t.name.includes(f) || t.columns.some(c => c.name.includes(f)));
  $("#tables").innerHTML = vis.map(t => `
    <details class="table-card card" style="padding:0" ${open || f ? "open" : ""}>
      <summary><b class="mono">${esc(t.name)}</b><span class="muted" style="font-weight:400">${esc(t.description || "")}</span>
        <span class="meta">${t.columns.length} cols · ${t.row_count.toLocaleString()} rows</span></summary>
      <div><div class="tbl-wrap"><table><thead><tr><th>Column</th><th>Type</th><th>Null?</th><th>Keys</th></tr></thead><tbody>
      ${t.columns.map(c => `<tr><td class="mono">${esc(c.name)}</td><td class="mono">${esc(c.type)}</td><td>${c.nullable ? "yes" : "NOT NULL"}</td>
        <td>${c.pk ? '<span class="chip pk">PK</span> ' : ""}${c.fk ? `<span class="chip fk">FK → ${esc(c.fk)}</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>
      <div class="row" style="margin-top:8px"><button class="sm" data-peek="${esc(t.name)}">Preview rows in SQL console</button></div></div>
    </details>`).join("") || '<div class="empty">No match.</div>';
  document.querySelectorAll("[data-peek]").forEach(b => (b.onclick = () => {
    sessionStorage.setItem("fabmetric.sql", `SELECT * FROM ${b.dataset.peek} LIMIT 20`); location.href = "sql.html";
  }));
}

$("#filter").oninput = draw;
$("#expand").onclick = () => { open = !open; $("#expand").textContent = open ? "Collapse all" : "Expand all"; draw(); };
api("/api/schema").then(d => { tables = d.tables; draw(); }).catch(e => ($("#tables").innerHTML = `<div class="err-box">${esc(e.message)}</div>`));
