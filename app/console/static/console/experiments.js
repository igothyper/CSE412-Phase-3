let exps = [], editing = null;
const dlg = $("#dlg"), form = $("#form"), ferr = $("#form-err");

async function load() {
  try { exps = await api("/api/experiments"); draw(); } catch (e) { $("#list").innerHTML = `<div class="err-box">${esc(e.message)}</div>`; }
}

function mix(e) {
  const t = e.num_pa + e.num_pb + e.num_tw || 1;
  const p = (n, c) => `<i style="width:${(n / t) * 100}%;background:${c}" title="${n}"></i>`;
  return `<div class="stack">${p(e.num_pa, "#2dd4bf")}${p(e.num_pb, "#a78bfa")}${p(e.num_tw, "#fbbf24")}</div>`;
}

function draw() {
  const f = $("#filter").value.trim().toLowerCase();
  const rows = exps.filter(e => e.exp_code.toLowerCase().includes(f));
  $("#count").textContent = `${rows.length} of ${exps.length} runs`;
  if (!rows.length) { $("#list").innerHTML = '<div class="empty">No experiments match.</div>'; return; }
  $("#list").innerHTML = `<div class="tbl-wrap"><table><thead><tr><th>exp_code</th><th>Product A</th><th>Product B</th><th>Test</th><th>Rows</th><th>Observations</th><th>Wafer mix</th><th></th></tr></thead><tbody>` +
    rows.map(e => `<tr><td class="mono"><b>${esc(e.exp_code)}</b></td><td class="num">${e.num_pa}</td><td class="num">${e.num_pb}</td><td class="num">${e.num_tw}</td><td class="num">${e.num_rows.toLocaleString()}</td><td class="num">${e.observation_count == null ? "—" : e.observation_count.toLocaleString()}</td><td>${mix(e)}</td>
      <td><button class="sm" data-edit="${esc(e.exp_code)}">Edit</button> <button class="sm danger" data-del="${esc(e.exp_code)}">Delete</button></td></tr>`).join("") +
    "</tbody></table></div>";
  document.querySelectorAll("[data-edit]").forEach(b => (b.onclick = () => openDlg(b.dataset.edit)));
  document.querySelectorAll("[data-del]").forEach(b => (b.onclick = () => del(b.dataset.del)));
}

function openDlg(code) {
  editing = code;
  ferr.hidden = true;
  form.reset();
  $("#dlg-title").textContent = code ? "Edit " + code : "New experiment";
  form.exp_code.readOnly = !!code;
  if (code) { const e = exps.find(x => x.exp_code === code); for (const k of ["exp_code", "num_pa", "num_pb", "num_tw", "num_rows"]) form[k].value = e[k]; }
  dlg.showModal();
}

form.onsubmit = async ev => {
  ev.preventDefault();
  const body = Object.fromEntries(new FormData(form));
  try {
    if (editing) { delete body.exp_code; await api("/api/experiments/" + encodeURIComponent(editing), { method: "PATCH", body }); }
    else await api("/api/experiments", { method: "POST", body });
    dlg.close(); toast(editing ? "Experiment updated" : "Experiment created"); load();
  } catch (e) { ferr.textContent = e.message; ferr.hidden = false; }
};

async function del(code) {
  const e = exps.find(x => x.exp_code === code) || {};
  const linked = e.observation_count == null ? "Its runs_in rows and observations"
    : `Its ${e.runs_in_count.toLocaleString()} runs_in rows and ${e.observation_count.toLocaleString()} observations`;
  const warning = e.observation_count ? "\n\nThis is loaded simulation data: getting it back means reloading the database." : "";
  if (!confirm(`Permanently delete experiment ${code} from the database?\n${linked} are deleted too (ON DELETE CASCADE).${warning}`)) return;
  try {
    const r = await api("/api/experiments/" + encodeURIComponent(code), { method: "DELETE" });
    toast(r.observation_rows != null ? `Deleted ${code} (${r.observation_rows.toLocaleString()} observations)` : "Deleted " + code);
    load();
  } catch (err) { toast(err.message, true); }
}

$("#add").onclick = () => openDlg(null);
$("#cancel").onclick = () => dlg.close();
$("#filter").oninput = draw;
load();
