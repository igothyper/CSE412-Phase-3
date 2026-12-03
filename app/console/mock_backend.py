import re
import time

from .hooks import HookError

TABLES = {
    "segment": ("Fab segment (process area).", 3, ["segment_name varchar(50) pk"]),
    "component": ("Any simulation component (superclass of machine, coordinator, transducer).", 25,
                  ["component_id varchar(50) pk", "stage varchar(50) required"]),
    "coordinator": ("Dispatches wafers to machines.", 6, ["component_id varchar(50) pk > component.component_id"]),
    "machine": ("Process tool, belongs to a segment and is dispatched by a coordinator.", 12,
                ["component_id varchar(50) pk > component.component_id", "segment_name varchar(50) > segment.segment_name",
                 "coordinator_id varchar(50) > coordinator.component_id"]),
    "transducer": ("Watches a segment and records throughput.", 7,
                   ["component_id varchar(50) pk > component.component_id", "segment_name varchar(50) > segment.segment_name"]),
    "experiment": ("One simulation run; exp_code encodes the wafer mix.", 18,
                   ["exp_code varchar(100) pk", "num_pa integer required", "num_pb integer required",
                    "num_tw integer required", "num_rows integer required"]),
    "runs_in": ("Which components ran in which experiments.", 448,
                ["component_id varchar(50) pk > component.component_id", "exp_code varchar(100) pk > experiment.exp_code"]),
    "observation": ("Time-series state of a component in an experiment.", 217912,
                    ["component_id varchar(50) pk > runs_in.component_id", "exp_code varchar(100) pk > runs_in.exp_code",
                     "time numeric(14,4) pk", "phase varchar(30)", "sigma double"]),
    "machine_obs": ("Observation subclass for machines.", 105288,
                    ["component_id varchar(50) pk > observation.component_id", "exp_code varchar(100) pk > observation.exp_code",
                     "time numeric(14,4) pk > observation.time", "proc_times double", "load_time double",
                     "unload_time double", "transport_time double"]),
    "coordinator_obs": ("Observation subclass for coordinators.", 52295,
                        ["component_id varchar(50) pk > observation.component_id", "exp_code varchar(100) pk > observation.exp_code",
                         "time numeric(14,4) pk > observation.time", "queue_sizes double", "dispatch_outs double"]),
    "transducer_obs": ("Observation subclass for transducers.", 60329,
                       ["component_id varchar(50) pk > observation.component_id", "exp_code varchar(100) pk > observation.exp_code",
                        "time numeric(14,4) pk > observation.time", "thruput double", "turnaround double", "ariv double"]),
}

EXPERIMENT_FIELDS = ["num_pa", "num_pb", "num_tw", "num_rows"]
EXPERIMENTS = [
    ("0-18-0-664", 0, 18, 0, 664), ("0-6-0-235", 0, 6, 0, 235), ("0-9-3-484", 0, 9, 3, 484),
    ("12-18-6-1541", 12, 18, 6, 1541), ("12-24-0-1417", 12, 24, 0, 1417), ("12-6-0-729", 12, 6, 0, 729),
    ("18-0-0-665", 18, 0, 0, 665), ("2-3-1-240", 2, 3, 1, 240), ("27-0-9-1496", 27, 0, 9, 1496),
    ("3-2-1-241", 3, 2, 1, 241), ("3-3-0-256", 3, 3, 0, 256), ("36-0-0-1307", 36, 0, 0, 1307),
    ("6-0-0-235", 6, 0, 0, 235), ("6-12-0-760", 6, 12, 0, 760), ("6-6-0-508", 6, 6, 0, 508),
    ("6-9-3-701", 6, 9, 3, 701), ("9-0-3-501", 9, 0, 3, 501), ("9-9-0-774", 9, 9, 0, 774),
]
experiments = {code: dict(zip(["exp_code", *EXPERIMENT_FIELDS], (code, *counts))) for code, *counts in EXPERIMENTS}

MACHINES = [
    ("a1", "Diffusion", "ab1"), ("b1", "Diffusion", "ab1"), ("c1", "Implantation", "cd1"), ("d1", "Implantation", "cd1"),
    ("e1", "Lithography", "ee1"), ("f1", "Lithography", "ee1"), ("g1", "Lithography", "ee1"), ("a2", "Diffusion", "ab2"),
    ("b2", "Diffusion", "ab2"), ("c2", "Implantation", "cd2"), ("d2", "Implantation", "cd2"), ("e2", "Lithography", "ee2"),
]

IDLE_SQL = """WITH spans AS (
  SELECT o.component_id, o.phase,
         COALESCE(LEAD(o.time) OVER (PARTITION BY o.component_id, o.exp_code ORDER BY o.time), 50000) - o.time AS dur
  FROM observation o
  WHERE o.component_id IN (SELECT component_id FROM machine)
)
SELECT m.component_id, m.segment_name,
       ROUND((100.0 * SUM(s.dur) FILTER (WHERE s.phase = 'idle') / SUM(s.dur))::numeric, 1) AS pct_idle_time,
       ROUND((SUM(s.dur) FILTER (WHERE s.phase = 'idle'))::numeric, 0) AS idle_units,
       ROUND(SUM(s.dur)::numeric, 0) AS total_units
FROM spans s JOIN machine m ON m.component_id = s.component_id
GROUP BY m.component_id, m.segment_name
ORDER BY pct_idle_time DESC
LIMIT 6"""

BOTTLENECK_SQL = """SELECT m.segment_name, c.component_id AS coordinator,
       ROUND(AVG(co.queue_sizes)::numeric, 2) AS avg_queue,
       MAX(co.queue_sizes) AS max_queue
FROM coordinator c
JOIN coordinator_obs co ON co.component_id = c.component_id
JOIN (SELECT DISTINCT coordinator_id, segment_name FROM machine) m ON m.coordinator_id = c.component_id
GROUP BY m.segment_name, c.component_id
ORDER BY avg_queue DESC"""

CYCLE_TIME_SQL = """WITH seq AS (
  SELECT m.segment_name, o.component_id, o.exp_code, o.time, o.phase,
         LAG(o.phase) OVER w AS prev_phase,
         COALESCE(LEAD(o.time) OVER w, o.time) - o.time AS dur
  FROM observation o JOIN machine m ON m.component_id = o.component_id
  WINDOW w AS (PARTITION BY o.component_id, o.exp_code ORDER BY o.time)
), marked AS (
  SELECT *, SUM(CASE WHEN phase = 'loading' AND COALESCE(prev_phase,'') <> 'loading' THEN 1 ELSE 0 END)
            OVER (PARTITION BY component_id, exp_code ORDER BY time) AS cycle_no
  FROM seq
), cycles AS (
  SELECT segment_name, component_id, exp_code, cycle_no, SUM(dur) AS cycle_time
  FROM marked WHERE cycle_no > 0 AND phase <> 'idle'
  GROUP BY segment_name, component_id, exp_code, cycle_no
)
SELECT segment_name, COUNT(*) AS cycles,
       ROUND(AVG(cycle_time)::numeric, 2) AS avg_cycle_time,
       ROUND(MIN(cycle_time)::numeric, 2) AS min_cycle_time,
       ROUND(MAX(cycle_time)::numeric, 2) AS max_cycle_time
FROM cycles WHERE segment_name IN ('Lithography','Diffusion')
GROUP BY segment_name ORDER BY avg_cycle_time DESC"""

INSIGHTS = {
    "idle": {
        "title": "Most idle machines",
        "description": "Share of simulated time each machine spent in the idle phase, across all 18 runs (rows weighted by duration).",
        "sql": IDLE_SQL, "label": "component_id", "value": "pct_idle_time", "unit": "%",
        "columns": ["component_id", "segment_name", "pct_idle_time", "idle_units", "total_units"],
        "rows": [["d2", "Implantation", 99.7, 897090, 900000], ["d1", "Implantation", 99.6, 896654, 900000],
                 ["c1", "Implantation", 98.9, 889983, 900000], ["c2", "Implantation", 98.8, 889531, 900000],
                 ["e1", "Lithography", 98.5, 886119, 900000], ["f1", "Lithography", 98.5, 886061, 900000]],
    },
    "bottleneck": {
        "title": "Bottleneck: coordinator queues",
        "description": "Average and peak queue size per coordinator and the segment it dispatches to.",
        "sql": BOTTLENECK_SQL, "label": "coordinator", "value": "avg_queue", "unit": "",
        "columns": ["segment_name", "coordinator", "avg_queue", "max_queue"],
        "rows": [["Diffusion", "ab1", 3.92, 27], ["Lithography", "ee2", 3.55, 15], ["Implantation", "cd2", 0.55, 3],
                 ["Lithography", "ee1", 0.26, 3], ["Diffusion", "ab2", 0.19, 3], ["Implantation", "cd1", 0.04, 3]],
    },
    "cycle_time": {
        "title": "Cycle time: Diffusion vs Lithography",
        "description": "Active (non-idle) time from one loading start to the next, averaged per segment.",
        "sql": CYCLE_TIME_SQL, "label": "segment_name", "value": "avg_cycle_time", "unit": " t.u.",
        "columns": ["segment_name", "cycles", "avg_cycle_time", "min_cycle_time", "max_cycle_time"],
        "rows": [["Diffusion", 384, 327.77, 289.10, 682.02], ["Lithography", 1227, 68.26, 30.76, 336.73]],
    },
}

ANSWERS = {
    "idle": ("Implantation machines are the most idle. **d2** (99.7%) and **d1** (99.6%) sit idle nearly the whole run, "
             "followed by c1 and c2 (~98.8-98.9%) and Lithography machines e1 / f1 (98.5%). Every machine is idle most of "
             "the time because wafers are processed early and the rest of the 50,000-unit run is empty."),
    "bottleneck": ("The Stage 1 Diffusion coordinator **ab1** is the bottleneck: average queue 3.92 and a peak of 27 wafers. "
                   "Next is Stage 2 Lithography coordinator **ee2** (avg 3.55, peak 15). The other four coordinators average below 0.6."),
    "cycle_time": ("A Diffusion cycle averages **327.77** time units, about 4.8x a Lithography cycle (**68.26**). This matches "
                   "Diffusion also having the longest queues. Lithography completes more cycles (1,227 vs 384) since its cycles are shorter."),
}

INTENTS = [
    ("idle", r"idle|starv|least used|underused"),
    ("bottleneck", r"bottleneck|queue|wip|congest|slow"),
    ("cycle_time", r"cycle|lithograph|diffusion|photolith|thin.?film"),
]
OUT_OF_SCOPE = r"downtime|maintenance|failure|120|\blots?\b.*(30|queue)|waiting in queue"
EXPERIMENT_CODE = re.compile(r"\b(\d+)-(\d+)-(\d+)-(\d+)\b")


def get_database_schema():
    def column(spec):
        name, type_, *flags = spec.split()
        references = flags[flags.index(">") + 1] if ">" in flags else None
        return {"name": name, "type": type_.replace("double", "double precision"), "pk": "pk" in flags,
                "nullable": not ({"pk", "required"} & set(flags)), "fk": references}
    return {"tables": [{"name": name, "description": description, "row_count": rows, "columns": [column(c) for c in columns]}
                       for name, (description, rows, columns) in TABLES.items()]}


def decode_experiment_configuration(code):
    match = EXPERIMENT_CODE.fullmatch((code or "").strip())
    if not match:
        raise HookError("Experiment code must look like PA-PB-TW-ROWS, e.g. 12-18-6-1541.")
    product_a, product_b, test, steps = map(int, match.groups())
    return {"exp_code": code.strip(), "pa_wafers": product_a, "pb_wafers": product_b, "tw_wafers": test, "total_steps": steps}


def parse_counts(fields, require_all):
    counts = {}
    for name in EXPERIMENT_FIELDS:
        if fields.get(name) in (None, ""):
            if require_all:
                counts[name] = 0
            continue
        try:
            counts[name] = int(fields[name])
        except (TypeError, ValueError):
            raise HookError(f"{name} must be an integer.")
        if counts[name] < 0:
            raise HookError(f"{name} must be >= 0.")
    return counts


def find_experiment(code):
    if code not in experiments:
        raise HookError(f"Experiment '{code}' not found.")
    return experiments[code]


def list_experiments():
    return sorted(experiments.values(), key=lambda experiment: experiment["exp_code"])


def create_experiment(fields):
    code = (fields.get("exp_code") or "").strip()
    if not code:
        raise HookError("exp_code is required.")
    if code in experiments:
        raise HookError(f"Experiment '{code}' already exists.")
    experiments[code] = {"exp_code": code, **parse_counts(fields, require_all=True)}
    return experiments[code]


def update_experiment(code, fields):
    find_experiment(code).update(parse_counts(fields, require_all=False))
    return experiments[code]


def delete_experiment(code):
    find_experiment(code)
    del experiments[code]
    return {"deleted": code, "cascaded": ["runs_in", "observation"]}


def get_insight(kind):
    if kind not in INSIGHTS:
        raise HookError(f"Unknown insight '{kind}'.")
    return INSIGHTS[kind]


def query_result(columns, rows):
    return {"columns": columns, "rows": rows, "row_count": len(rows), "elapsed_ms": 12.4}


def execute_read_only_sql(query):
    normalized = " ".join(query.lower().split())
    for insight in INSIGHTS.values():
        if " ".join(insight["sql"].lower().split()) == normalized:
            return query_result(insight["columns"], insight["rows"])
    if re.search(r"\bjoin\b", normalized):
        raise HookError("Mock backend cannot run arbitrary joins; plug in the real backend.")
    if re.search(r"\bfrom\s+experiment\b", normalized):
        columns = ["exp_code", *EXPERIMENT_FIELDS]
        return query_result(columns, [[row[column] for column in columns] for row in list_experiments()])
    if re.search(r"\bfrom\s+segment\b", normalized):
        return query_result(["segment_name"], [["Diffusion"], ["Implantation"], ["Lithography"]])
    if re.search(r"\bfrom\s+machine\b", normalized):
        return query_result(["component_id", "segment_name", "coordinator_id"], [list(machine) for machine in MACHINES])
    raise HookError("Mock backend only runs the sample queries and SELECTs on experiment, segment and machine.")


def verify_result(result):
    if any(isinstance(cell, (int, float)) and cell < 0 for row in result["rows"] for cell in row):
        return {"ok": False, "note": "Negative value found in a time/count column."}
    if "pct_idle_time" in result["columns"]:
        index = result["columns"].index("pct_idle_time")
        if any(row[index] > 100 for row in result["rows"]):
            return {"ok": False, "note": "Percentage above 100."}
    return {"ok": True, "note": "All values non-negative; percentages within 0-100%; row count > 0."}


def plain_reply(answer, tool_calls=()):
    return {"answer": answer, "sql": None, "columns": [], "rows": [], "chart": None, "verification": None,
            "tool_calls": list(tool_calls)}


def insight_reply(kind):
    insight = INSIGHTS[kind]
    result = {"columns": insight["columns"], "rows": insight["rows"]}
    return {
        "answer": ANSWERS[kind], "sql": insight["sql"], **result,
        "chart": {"label_col": insight["label"], "value_col": insight["value"]},
        "verification": verify_result(result),
        "tool_calls": [
            {"name": "get_database_schema", "input": {}, "output": f"{len(TABLES)} tables", "status": "ok"},
            {"name": "execute_read_only_sql", "input": {"query": insight["sql"]}, "output": f"{len(insight['rows'])} rows", "status": "ok"},
            {"name": "verify_result", "input": {"rows": len(insight["rows"])}, "output": "passed", "status": "ok"},
        ],
    }


def ask_agent(message, history):
    time.sleep(0.9)
    text = message.lower()
    code = EXPERIMENT_CODE.search(message)
    if code:
        decoded = decode_experiment_configuration(code.group(0))
        return plain_reply(
            f"Experiment **{decoded['exp_code']}** ran {decoded['pa_wafers']} Product A wafers, {decoded['pb_wafers']} Product B "
            f"wafers and {decoded['tw_wafers']} test wafers, for {decoded['total_steps']} simulation steps.",
            [{"name": "decode_experiment_configuration", "input": {"experiment_code": decoded["exp_code"]}, "output": decoded, "status": "ok"}])
    if re.search(OUT_OF_SCOPE, text):
        return plain_reply(
            "That question can't be answered with the loaded dataset. The Two-Stage Mini-Fab logs only record machine, coordinator "
            "and transducer states over time: there are no maintenance incidents and no per-lot tracking. Try asking about idle "
            "machines, queue bottlenecks, or cycle times instead.",
            [{"name": "get_database_schema", "input": {}, "output": "no maintenance / lot tables found", "status": "ok"}])
    for kind, pattern in INTENTS:
        if re.search(pattern, text):
            return insight_reply(kind)
    return plain_reply("I can analyse the fab simulation data. Try: which machines are idle the most, which segment is the "
                       "bottleneck, cycle time of Lithography vs Diffusion, or paste an experiment code like `12-18-6-1541`.")
