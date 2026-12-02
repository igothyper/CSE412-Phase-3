const EXPERIMENT_FIELDS = ["num_pa", "num_pb", "num_tw", "num_rows"];
const EXPERIMENT_CODE = /\b(\d+)-(\d+)-(\d+)-(\d+)\b/;
const FORBIDDEN_KEYWORDS = /\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|call|do|vacuum)\b/i;
const MOCK_AGENT_DELAY_MS = 900;

let mockData;

async function loadMockData() {
  if (!mockData) {
    const data = await fetch("mock-data.json").then(response => response.json());
    mockData = { ...data, experiments: Object.fromEntries(data.experiments.map(experiment => [experiment.exp_code, experiment])) };
  }
  return mockData;
}

const fail = message => { throw new Error(message); };
const normalize = sql => sql.toLowerCase().split(/\s+/).join(" ");
const queryResult = (columns, rows) => ({ columns, rows, row_count: rows.length, elapsed_ms: 12.4 });

function decodeExperiment(code) {
  const match = (code || "").trim().match(/^(\d+)-(\d+)-(\d+)-(\d+)$/);
  if (!match) fail("Experiment code must look like PA-PB-TW-ROWS, e.g. 12-18-6-1541.");
  const [productA, productB, test, steps] = match.slice(1).map(Number);
  return { exp_code: code.trim(), pa_wafers: productA, pb_wafers: productB, tw_wafers: test, total_steps: steps };
}

function parseCounts(fields, requireAll) {
  const counts = {};
  for (const name of EXPERIMENT_FIELDS) {
    if (fields[name] == null || fields[name] === "") {
      if (requireAll) counts[name] = 0;
      continue;
    }
    counts[name] = Number(fields[name]);
    if (!Number.isInteger(counts[name])) fail(`${name} must be an integer.`);
    if (counts[name] < 0) fail(`${name} must be >= 0.`);
  }
  return counts;
}

function findExperiment(data, code) {
  return data.experiments[code] ?? fail(`Experiment '${code}' not found.`);
}

function assertReadOnly(query) {
  const sql = (query || "").trim().replace(/;\s*$/, "");
  if (!sql) fail("Query is empty.");
  if (sql.includes(";")) fail("Only a single statement is allowed.");
  if (!/^(select|with)\b/i.test(sql)) fail("Only SELECT / WITH queries are allowed.");
  const forbidden = sql.replace(/'(?:[^']|'')*'/g, "''").match(FORBIDDEN_KEYWORDS);
  if (forbidden) fail(`Read-only mode: '${forbidden[0].toUpperCase()}' is not allowed.`);
  return sql;
}

function runSql(data, query) {
  const sql = normalize(assertReadOnly(query));
  const insight = Object.values(data.insights).find(candidate => normalize(candidate.sql) === sql);
  if (insight) return queryResult(insight.columns, insight.rows);
  if (/\bjoin\b/.test(sql)) fail("Mock backend cannot run arbitrary joins; connect the real backend.");
  if (/\bfrom\s+experiment\b/.test(sql)) {
    const columns = ["exp_code", ...EXPERIMENT_FIELDS];
    return queryResult(columns, Object.values(data.experiments).map(row => columns.map(column => row[column])));
  }
  if (/\bfrom\s+segment\b/.test(sql)) return queryResult(["segment_name"], [["Diffusion"], ["Implantation"], ["Lithography"]]);
  if (/\bfrom\s+machine\b/.test(sql)) return queryResult(["component_id", "segment_name", "coordinator_id"], data.machines);
  return fail("Mock backend only runs the sample queries and SELECTs on experiment, segment and machine.");
}

function verifyResult(result) {
  if (result.rows.flat().some(cell => typeof cell === "number" && cell < 0)) return { ok: false, note: "Negative value found in a time/count column." };
  const index = result.columns.indexOf("pct_idle_time");
  if (index >= 0 && result.rows.some(row => row[index] > 100)) return { ok: false, note: "Percentage above 100." };
  return { ok: true, note: "All values non-negative; percentages within 0-100%; row count > 0." };
}

const plainReply = (answer, toolCalls = []) =>
  ({ answer, sql: null, columns: [], rows: [], chart: null, verification: null, tool_calls: toolCalls });

function insightReply(data, kind) {
  const insight = data.insights[kind];
  const result = { columns: insight.columns, rows: insight.rows };
  return {
    answer: data.answers[kind], sql: insight.sql, ...result,
    chart: { label_col: insight.label, value_col: insight.value },
    verification: verifyResult(result),
    tool_calls: [
      { name: "get_database_schema", input: {}, output: `${data.schema.tables.length} tables`, status: "ok" },
      { name: "execute_read_only_sql", input: { query: insight.sql }, output: `${insight.rows.length} rows`, status: "ok" },
      { name: "verify_result", input: { rows: insight.rows.length }, output: "passed", status: "ok" },
    ],
  };
}

async function askAgent(data, message) {
  await new Promise(resolve => setTimeout(resolve, MOCK_AGENT_DELAY_MS));
  const text = message.toLowerCase();
  if (EXPERIMENT_CODE.test(message)) {
    const decoded = decodeExperiment(message.match(EXPERIMENT_CODE)[0]);
    return plainReply(
      `Experiment **${decoded.exp_code}** ran ${decoded.pa_wafers} Product A wafers, ${decoded.pb_wafers} Product B wafers and ` +
      `${decoded.tw_wafers} test wafers, for ${decoded.total_steps} simulation steps.`,
      [{ name: "decode_experiment_configuration", input: { experiment_code: decoded.exp_code }, output: decoded, status: "ok" }]);
  }
  if (new RegExp(data.outOfScope).test(text)) {
    return plainReply(
      "That question can't be answered with the loaded dataset. The Two-Stage Mini-Fab logs only record machine, coordinator and " +
      "transducer states over time: there are no maintenance incidents and no per-lot tracking. Try asking about idle machines, " +
      "queue bottlenecks, or cycle times instead.",
      [{ name: "get_database_schema", input: {}, output: "no maintenance / lot tables found", status: "ok" }]);
  }
  const intent = data.intents.find(([, pattern]) => new RegExp(pattern).test(text));
  if (intent) return insightReply(data, intent[0]);
  return plainReply("I can analyse the fab simulation data. Try: which machines are idle the most, which segment is the " +
    "bottleneck, cycle time of Lithography vs Diffusion, or paste an experiment code like `12-18-6-1541`.");
}

async function mockApi(path, method, body = {}) {
  const data = await loadMockData();
  const url = new URL(path, "http://mock");
  const route = url.pathname;
  if (route === "/api/health") return { ok: true, backend: "mock" };
  if (route === "/api/schema") return data.schema;
  if (route === "/api/chat") return askAgent(data, body.message || fail("Message is empty."));
  if (route === "/api/sql") return runSql(data, body.query);
  if (route === "/api/experiments/decode") return decodeExperiment(url.searchParams.get("code"));
  if (route.startsWith("/api/insights/")) return data.insights[route.split("/").pop()] ?? fail("Unknown insight.");
  if (route === "/api/experiments" && method === "GET") return Object.values(data.experiments).sort((a, b) => a.exp_code.localeCompare(b.exp_code));
  if (route === "/api/experiments" && method === "POST") {
    const code = (body.exp_code || "").trim() || fail("exp_code is required.");
    if (data.experiments[code]) fail(`Experiment '${code}' already exists.`);
    return (data.experiments[code] = { exp_code: code, ...parseCounts(body, true) });
  }
  const code = decodeURIComponent(route.split("/").pop());
  if (method === "PATCH") return Object.assign(findExperiment(data, code), parseCounts(body, false));
  if (method === "DELETE") {
    findExperiment(data, code);
    delete data.experiments[code];
    return { deleted: code, cascaded: ["runs_in", "observation"] };
  }
  return fail(`Unknown endpoint ${route}.`);
}
