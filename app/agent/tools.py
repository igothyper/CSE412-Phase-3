"""The four FabMetric agent tools from the Phase 1 proposal.

Each tool has a plain-Python function (used by the Django backend, returns
dicts and raises on error) and a LangChain @tool wrapper (used by the agent,
returns a JSON string and reports errors in it instead of raising).
"""
import json
import re
from collections import OrderedDict

from langchain_core.tools import tool

from console.hooks import HookError, assert_read_only

from . import db

# Functions a read-only transaction does not stop, which an agent has no reason to call.
FORBIDDEN_FUNCTIONS = re.compile(
    r"\b(pg_read_file|pg_read_binary_file|pg_ls_\w+|pg_stat_file|pg_terminate_backend|pg_cancel_backend|"
    r"pg_reload_conf|pg_rotate_logfile|pg_sleep\w*|set_config|dblink\w*|lo_\w+|pg_advisory\w*)\s*\(",
    re.I,
)
STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")
EXPERIMENT_CODE = re.compile(r"(\d+)-(\d+)-(\d+)-(\d+)")
SIMULATION_HORIZON = 50000  # every run lasts 50,000 time units (see the Phase 2 report)

# Last results by normalized query, so verify_result can check the real rows
# when the agent passes an empty or shortened result.
recent_results = OrderedDict()


def normalize(query):
    return " ".join((query or "").strip().rstrip(";").lower().split())


def remember(query, result):
    recent_results[normalize(query)] = result
    recent_results.move_to_end(normalize(query))
    while len(recent_results) > 20:
        recent_results.popitem(last=False)


# ---------------------------------------------------------------------------
# get_database_schema
# ---------------------------------------------------------------------------

PHASES_BY_KIND = """
SELECT CASE WHEN m.component_id IS NOT NULL THEN 'machine'
            WHEN c.component_id IS NOT NULL THEN 'coordinator'
            ELSE 'transducer' END AS kind,
       array_agg(DISTINCT o.phase ORDER BY o.phase) AS phases
FROM   observation o
LEFT   JOIN machine m     ON m.component_id = o.component_id
LEFT   JOIN coordinator c ON c.component_id = o.component_id
WHERE  o.phase IS NOT NULL
GROUP  BY 1 ORDER BY 1
"""


def phase_values():
    """Distinct observation.phase values per component kind, e.g. {'machine': ['busy_1', 'idle', ...]}."""
    result = db.run_read_query(PHASES_BY_KIND)
    return {kind: phases for kind, phases in result["rows"]}


def lookup_values():
    segments = db.run_read_query("SELECT segment_name FROM segment ORDER BY 1")["rows"]
    stages = db.run_read_query("SELECT DISTINCT stage FROM component ORDER BY 1")["rows"]
    return [row[0] for row in segments], [row[0] for row in stages]


def schema_text(schema=None):
    """The schema as text for the LLM: tables, typed columns, keys, row counts and value notes."""
    schema = schema or db.describe_schema()
    lines = [f"PostgreSQL database '{db.setting('DB_NAME', 'fabmetric')}', schema public.", ""]
    for table in schema["tables"]:
        lines.append(f"TABLE {table['name']} ({table['row_count']:,} rows)")
        for column in table["columns"]:
            flags = []
            if column["pk"]:
                flags.append("PK")
            if not column["nullable"] and not column["pk"]:
                flags.append("NOT NULL")
            lines.append(f"  {column['name']} {column['type']}{' ' + ' '.join(flags) if flags else ''}")
        if len(table["primary_key"]) > 1:
            lines.append(f"  PRIMARY KEY ({', '.join(table['primary_key'])})")
        for fk in table["foreign_keys"]:
            lines.append(f"  FOREIGN KEY ({', '.join(fk['columns'])}) REFERENCES "
                         f"{fk['ref_table']}({', '.join(fk['ref_columns'])})")
        lines.append("")

    try:
        segments, stages = lookup_values()
        phases = phase_values()
    except db.DatabaseError:
        segments, stages, phases = [], [], {}
    lines.append("VALUE NOTES")
    if segments:
        lines.append(f"  segment.segment_name values: {', '.join(segments)}")
    if stages:
        lines.append(f"  component.stage values: {', '.join(stages)}")
    for kind, values in phases.items():
        lines.append(f"  observation.phase for {kind}s: {', '.join(values)}")
    lines += [
        f"  Each simulation run lasts {SIMULATION_HORIZON:,} time units; observation.time is simulation time (no dates).",
        "  Observation rows are not evenly spaced: weight each row by the time until the component's next row",
        "  (LEAD(time) OVER (PARTITION BY component_id, exp_code ORDER BY time)) instead of counting rows.",
        "  observation.sigma is often 'Infinity' (no scheduled next event).",
        "  experiment.exp_code is 'PA-PB-TW-ROWS': Product A wafers, Product B wafers, test wafers, rows in the source CSV.",
        "  A component's subclass table (machine, coordinator, transducer) tells its kind; machine_obs,",
        "  coordinator_obs and transducer_obs hold the kind-specific measures for the same (component_id, exp_code, time).",
        "  transducer 'tr' watches the whole fab (segment_name NULL).",
    ]
    return "\n".join(lines)


@tool
def get_database_schema() -> str:
    """Return the FabMetric database schema: every table with its typed columns, primary and
    foreign keys, row counts, and notes on the allowed values (segments, stages, phases).
    Call this first, before writing any SQL. It returns no row data."""
    try:
        return schema_text()
    except db.DatabaseError as error:
        return json.dumps({"error": str(error)})


# ---------------------------------------------------------------------------
# execute_read_only_sql
# ---------------------------------------------------------------------------

def check_read_only(query):
    """Raise HookError unless the query is a single SELECT/WITH with no dangerous functions."""
    query = assert_read_only(query)
    function = FORBIDDEN_FUNCTIONS.search(STRING_LITERAL.sub("''", query))
    if function:
        raise HookError(f"Read-only mode: function '{function.group(1)}' is not allowed.")
    return query


def run_read_only(query):
    """Validate and run a read-only query. Raises HookError or db.DatabaseError."""
    query = check_read_only(query)
    result = db.run_read_query(query)
    remember(query, result)
    return result


@tool
def execute_read_only_sql(query: str) -> str:
    """Run one read-only PostgreSQL query (a single SELECT or WITH statement) against the
    FabMetric database and return the result as JSON: columns, rows (lists in column order),
    row_count and truncated. At most a few hundred rows come back, so aggregate in SQL.
    On a syntax or runtime error it returns {"error": ...}: fix the query and try again."""
    try:
        result = run_read_only(query)
    except (HookError, db.DatabaseError) as error:
        return json.dumps({"error": str(error)})
    return json.dumps(result)


# ---------------------------------------------------------------------------
# decode_experiment_configuration
# ---------------------------------------------------------------------------

def decode_experiment(code):
    """Split an experiment code PA-PB-TW-ROWS into its parts, and compare with the experiment table."""
    code = (code or "").strip()
    match = EXPERIMENT_CODE.fullmatch(code)
    if not match:
        raise HookError("Experiment code must look like PA-PB-TW-ROWS, e.g. 12-18-6-1541.")
    pa, pb, tw, rows = map(int, match.groups())
    decoded = {
        "exp_code": code,
        "pa_wafers": pa,
        "pb_wafers": pb,
        "tw_wafers": tw,
        "total_wafers": pa + pb + tw,
        "num_rows": rows,
        "total_steps": rows,  # the proposal's name for the same number
    }
    try:
        found = db.run_read_query(
            "SELECT num_pa, num_pb, num_tw, num_rows FROM experiment WHERE exp_code = %s", (code,))["rows"]
    except db.DatabaseError as error:
        decoded.update(in_database=None, note=f"Could not check the experiment table: {error}")
        return decoded
    decoded["in_database"] = bool(found)
    if found:
        stored = dict(zip(["num_pa", "num_pb", "num_tw", "num_rows"], found[0]))
        decoded["matches_database"] = stored == {"num_pa": pa, "num_pb": pb, "num_tw": tw, "num_rows": rows}
        if not decoded["matches_database"]:
            decoded["database_row"] = stored
    return decoded


@tool
def decode_experiment_configuration(experiment_code: str) -> str:
    """Decode a simulation experiment code such as '12-18-6-1541' into its batch mix:
    Product A wafers, Product B wafers, test wafers, and the number of rows (simulation
    steps) in the run. Also says whether that experiment exists in the database."""
    try:
        return json.dumps(decode_experiment(experiment_code))
    except HookError as error:
        return json.dumps({"error": str(error)})


# ---------------------------------------------------------------------------
# verify_result
# ---------------------------------------------------------------------------

NON_NEGATIVE = re.compile(r"time|dur|span|units|count|cycles?|queue|size|thruput|throughput|turnaround|ariv|"
                          r"arriv|dispatch|wafers?|rows|num_|total|avg|mean|min|max|sum|idle|busy", re.I)
PERCENT = re.compile(r"pct|percent|share|utili[sz]ation|ratio_pct", re.I)
PHASE_LITERAL = re.compile(r"\bphase\s*(?:=|<>|!=)\s*'([^']*)'|\bphase\s+(?:not\s+)?in\s*\(([^)]*)\)", re.I)
SEGMENT_LITERAL = re.compile(r"\bsegment_name\s*(?:=|<>|!=)\s*'([^']*)'|\bsegment_name\s+(?:not\s+)?in\s*\(([^)]*)\)", re.I)


def literals(pattern, query):
    found = []
    for single, many in pattern.findall(query):
        found += [single] if single else re.findall(r"'([^']*)'", many)
    return found


def parse_result(result):
    """Accept a result dict, a JSON string of one, or a list of row dicts; return (columns, rows) or None."""
    if isinstance(result, str):
        try:
            result = json.loads(result) if result.strip() else None
        except json.JSONDecodeError:
            return None
    if isinstance(result, dict) and "error" in result:
        return {"error": result["error"]}
    if isinstance(result, dict) and "columns" in result and "rows" in result:
        return result
    if isinstance(result, list) and all(isinstance(row, dict) for row in result):
        columns = list(result[0]) if result else []
        return {"columns": columns, "rows": [[row.get(c) for c in columns] for row in result]}
    return None


def check_result(query, result=None):
    """Sanity-check a query result. Returns {ok, note, problems, warnings}.

    problems make ok False (impossible values, unknown phase/segment names);
    warnings are things the answer should mention or the agent should reconsider.
    """
    parsed = parse_result(result)
    if parsed is None:
        parsed = recent_results.get(normalize(query))
    if parsed is None:
        return {"ok": False, "note": "No result to check: run the query with execute_read_only_sql first.",
                "problems": ["missing result"], "warnings": []}
    if "error" in parsed:
        return {"ok": False, "note": f"The query failed: {parsed['error']}", "problems": [parsed["error"]], "warnings": []}

    columns, rows = parsed["columns"], parsed["rows"]
    problems, warnings = [], []

    for index, column in enumerate(columns):
        values = [row[index] for row in rows if index < len(row)]
        numbers = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if PERCENT.search(column):
            bad = [v for v in numbers if v < 0 or v > 100]
            if bad:
                problems.append(f"{column} has values outside 0-100% (e.g. {bad[0]}).")
        if NON_NEGATIVE.search(column):
            negative = [v for v in numbers if v < 0]
            if negative:
                problems.append(f"{column} should not be negative but has {negative[0]}.")
        if any(v in ("Infinity", "-Infinity", "NaN") for v in values):
            warnings.append(f"{column} contains Infinity/NaN values (sigma is Infinity when no event is scheduled).")
        if rows and all(v is None for v in values):
            warnings.append(f"{column} is NULL in every row.")

    if not rows:
        warnings.append("The query returned no rows: say so instead of guessing, or check the filters.")
    if parsed.get("truncated"):
        warnings.append(f"Only the first {len(rows)} rows came back (truncated): aggregate or add LIMIT/ORDER BY.")

    query_text = query or ""
    lowered = normalize(query_text)
    try:
        known_phases = {p for values in phase_values().values() for p in values}
        known_segments = set(lookup_values()[0])
    except db.DatabaseError:
        known_phases, known_segments = set(), set()
    if known_phases:
        unknown = sorted(set(literals(PHASE_LITERAL, query_text)) - known_phases)
        if unknown:
            problems.append(f"Unknown phase value(s) {unknown}; valid phases: {sorted(known_phases)}.")
    if known_segments:
        unknown = sorted(set(literals(SEGMENT_LITERAL, query_text)) - known_segments)
        if unknown:
            problems.append(f"Unknown segment(s) {unknown}; valid segments: {sorted(known_segments)}.")
    if "observation" in lowered and "phase" in lowered and "count(" in lowered and "lead(" not in lowered:
        warnings.append("The query counts observation rows by phase; rows are unevenly spaced, so weight by "
                        "duration (LEAD(time) - time) for time shares.")

    ok = not problems
    if ok:
        note = f"Checked {len(rows)} row(s): no negative times/counts, percentages within 0-100%."
        if warnings:
            note += " Warnings: " + " ".join(warnings)
    else:
        note = " ".join(problems)
    return {"ok": ok, "note": note, "problems": problems, "warnings": warnings}


@tool
def verify_result(query: str, result: str = "") -> str:
    """Sanity-check the output of execute_read_only_sql before answering: impossible values
    (negative times or counts, percentages above 100), phase or segment names that do not
    exist, empty or truncated results. Pass the exact SQL you ran as `query`. `result` may be
    the JSON you got back, or empty to check the stored result of that same query.
    Returns {ok, note, problems, warnings}."""
    return json.dumps(check_result(query, result))


TOOLS = [get_database_schema, execute_read_only_sql, decode_experiment_configuration, verify_result]
