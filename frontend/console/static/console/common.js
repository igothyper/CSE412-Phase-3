const $ = (selector, root = document) => root.querySelector(selector);
const SEGMENTS = ["Diffusion", "Implantation", "Lithography"];
const HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

const esc = value => String(value ?? "").replace(/[&<>"']/g, char => HTML_ESCAPES[char]);
const md = text => esc(text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`(.+?)`/g, "<code>$1</code>");
const csrfToken = () => (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";

async function api(path, { method = "GET", body } = {}) {
  if (FABMETRIC.mock) return mockApi(path, method, body);
  const headers = { "Content-Type": "application/json" };
  if (csrfToken()) headers["X-CSRFToken"] = csrfToken();
  const response = await fetch(FABMETRIC.apiBase + path, { method, headers, body: body && JSON.stringify(body) });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error || `Request failed (${response.status})`);
  return data;
}

function toast(message, isError = false) {
  const element = $("#toast");
  element.textContent = message;
  element.className = isError ? "toast bad" : "toast";
  element.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (element.hidden = true), 3200);
}

function renderCell(value) {
  if (value == null) return '<span class="muted">NULL</span>';
  if (SEGMENTS.includes(value)) return `<span class="chip ${value}">${value}</span>`;
  return esc(typeof value === "number" ? value.toLocaleString(undefined, { maximumFractionDigits: 4 }) : value);
}

function renderTable(columns, rows) {
  if (!rows.length) return '<div class="empty">No rows.</div>';
  const header = columns.map(column => `<th>${esc(column)}</th>`).join("");
  const body = rows.map(row =>
    `<tr>${row.map(value => `<td class="${typeof value === "number" ? "num" : ""}">${renderCell(value)}</td>`).join("")}</tr>`
  ).join("");
  return `<div class="tbl-wrap"><table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function renderBars(columns, rows, labelColumn, valueColumn, unit = "") {
  const label = columns.indexOf(labelColumn);
  const value = columns.indexOf(valueColumn);
  const segment = columns.indexOf("segment_name");
  if (label < 0 || value < 0 || !rows.length) return "";
  const max = Math.max(...rows.map(row => Number(row[value])), 1);
  const bars = rows.map(row => {
    const segmentName = segment >= 0 ? row[segment] : row[label];
    const width = (Number(row[value]) / max) * 100;
    return `<div class="bar-row"><span class="mono">${esc(row[label])}</span>
      <div class="bar-track"><div class="bar-fill ${SEGMENTS.includes(segmentName) ? segmentName : ""}" style="width:${width}%"></div></div>
      <span class="bar-val">${Number(row[value]).toLocaleString()}${esc(unit)}</span></div>`;
  }).join("");
  const legend = SEGMENTS.map(name => `<span><i style="background:var(--seg-${name[0].toLowerCase()})"></i>${name}</span>`).join("");
  return `<div class="bars">${bars}</div>${segment >= 0 ? `<div class="legend">${legend}</div>` : ""}`;
}

api("/api/health").then(health => {
  const isMock = FABMETRIC.mock || health.backend.endsWith("mock_backend");
  $("#backend-badge").textContent = isMock ? "LINK: MOCK DATA" : "LINK: LIVE";
  $("#backend-badge").className = `badge ${isMock ? "mock" : "live"}`;
}).catch(() => ($("#backend-badge").textContent = "LINK: DOWN"));

const tick = () => ($("#clock").textContent = `${new Date().toLocaleTimeString([], { hour12: false })} LOCAL`);
tick();
setInterval(tick, 1000);
