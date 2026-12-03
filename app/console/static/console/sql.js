const q = $("#q"), errEl = $("#err");
const pre = sessionStorage.getItem("fabmetric.sql");
if (pre) { q.value = pre; sessionStorage.removeItem("fabmetric.sql"); }

async function run() {
  errEl.hidden = true;
  $("#run").disabled = true;
  $("#meta").textContent = "running…";
  try {
    const r = await api("/api/sql", { method: "POST", body: { query: q.value } });
    $("#out").innerHTML = renderTable(r.columns, r.rows);
    $("#meta").textContent = `${r.row_count} rows${r.truncated ? " (row limit reached, first rows only)" : ""} · ${r.elapsed_ms} ms`;
  } catch (e) {
    errEl.textContent = e.message; errEl.hidden = false;
    $("#meta").textContent = "";
  }
  $("#run").disabled = false;
}

$("#run").onclick = run;
q.onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run(); };
$("#samples").onchange = e => { if (e.target.value) { q.value = e.target.value; e.target.value = ""; run(); } };
if (pre) run();
