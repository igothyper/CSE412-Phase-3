const KEY = "fabmetric.chat.v1";
const msgsEl = $("#msgs"), input = $("#input"), sendBtn = $("#send");
let history = JSON.parse(localStorage.getItem(KEY) || "[]"); // [{role, text, reply?}]

function save() { localStorage.setItem(KEY, JSON.stringify(history.slice(-40))); }
function scroll() { msgsEl.scrollTop = msgsEl.scrollHeight; }

function botHtml(r) {
  let h = `<div class="bubble">${md(r.answer)}</div><div class="extras">`;
  if (r.verification) {
    h += `<div class="verify ${r.verification.ok ? "ok" : "bad"}">${r.verification.ok ? "✓ Verified" : "⚠ Check result"}: ${esc(r.verification.note)}</div>`;
  }
  if (r.chart && r.rows && r.rows.length) {
    h += `<div class="card" style="margin:0">${renderBars(r.columns, r.rows, r.chart.label_col, r.chart.value_col)}</div>`;
  }
  if (r.rows && r.rows.length) {
    h += `<details><summary>Result table (${r.rows.length} rows)</summary><div>${renderTable(r.columns, r.rows)}</div></details>`;
  }
  if (r.sql) {
    h += `<details><summary>SQL used</summary><div><pre>${esc(r.sql)}</pre>
      <div class="row" style="margin-top:8px"><button class="sm" data-copy>Copy</button>
      <a class="btn sm" data-open href="sql.html">Open in SQL console</a></div></div></details>`;
  }
  if (r.tool_calls && r.tool_calls.length) {
    h += `<details><summary>Agent steps (${r.tool_calls.length})</summary><div class="trace">` +
      r.tool_calls.map(t => `<div class="step"><span class="dot"></span><div><b class="mono">${esc(t.name)}</b>
        <div class="io">in: ${esc(JSON.stringify(t.input)).slice(0, 220)}</div>
        <div class="io">out: ${esc(typeof t.output === "string" ? t.output : JSON.stringify(t.output)).slice(0, 220)}</div></div></div>`).join("") +
      "</div></details>";
  }
  return h + "</div>";
}

function add(role, html, cls = "") {
  const d = document.createElement("div");
  d.className = `msg ${role}`;
  d.innerHTML = role === "user" ? esc(html) : html;
  if (cls) d.classList.add(cls);
  msgsEl.appendChild(d);
  scroll();
  return d;
}

function wire(el, sql) {
  const c = el.querySelector("[data-copy]");
  if (c) c.onclick = () => { navigator.clipboard.writeText(sql); toast("SQL copied"); };
  const o = el.querySelector("[data-open]");
  if (o) o.onclick = () => sessionStorage.setItem("fabmetric.sql", sql);
}

function render() {
  msgsEl.innerHTML = "";
  if (!history.length) {
    add("bot", `<div class="bubble">FabMetric agent online. Ask me about idle machines, queue bottlenecks or cycle times in the semiconductor fab simulation — pick a suggestion on the right to start.</div>`);
    return;
  }
  for (const m of history) {
    if (m.role === "user") add("user", m.text);
    else { const el = add("bot", m.reply ? botHtml(m.reply) : `<div class="bubble err">${esc(m.text)}</div>`); if (m.reply) wire(el, m.reply.sql); }
  }
}

async function ask(text) {
  text = text.trim();
  if (!text) return;
  if (!history.length) msgsEl.innerHTML = "";
  history.push({ role: "user", text });
  add("user", text);
  input.value = "";
  sendBtn.disabled = true;
  const wait = add("bot", `<div class="bubble thinking"><span class="dots"><span></span><span></span><span></span></span> Reading schema, writing SQL, verifying…</div>`);
  try {
    const reply = await api("/api/chat", {
      method: "POST",
      body: { message: text, history: history.slice(-10).map(m => ({ role: m.role, text: m.text || (m.reply && m.reply.answer) })) },
    });
    wait.remove();
    const el = add("bot", botHtml(reply));
    wire(el, reply.sql);
    history.push({ role: "bot", reply });
  } catch (e) {
    wait.remove();
    add("bot", `<div class="bubble err">${esc(e.message)}</div>`);
    history.push({ role: "bot", text: e.message });
  }
  sendBtn.disabled = false;
  save();
  input.focus();
}

$("#composer").onsubmit = e => { e.preventDefault(); ask(input.value); };
input.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input.value); } };
$("#clear").onclick = () => { history = []; save(); render(); };
document.querySelectorAll(".suggest").forEach(b => (b.onclick = () => ask(b.textContent)));
render();
