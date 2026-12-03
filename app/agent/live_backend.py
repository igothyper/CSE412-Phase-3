"""Real FabMetric backend: PostgreSQL + the Gemini agent.

Provides the same functions as console/mock_backend.py, so console/hooks.py can
load it through the FABMETRIC_BACKEND setting (the default in settings.py).

- Agent, SQL console, schema, dashboard and the experiment list use the
  read-only connection (db.read_cursor).
- Creating, editing and deleting experiments uses the separate write
  connection (db.write_cursor). The agent never gets that connection.
"""
import threading
import time

import psycopg2
from psycopg2 import errors

from console.hooks import HookError
from console.mock_backend import INSIGHTS as INSIGHT_DEFINITIONS, TABLES as TABLE_INFO

from . import agent, db, tools

EXPERIMENT_FIELDS = ["num_pa", "num_pb", "num_tw", "num_rows"]


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

def error_chain(error):
    seen = []
    while error is not None and error not in seen:
        seen.append(error)
        error = error.__cause__ or error.__context__
    return seen


def friendly_model_error(error):
    """A plain-English message for Gemini API failures, or None if it is something else."""
    chain = error_chain(error)
    text = " ".join(str(e) for e in chain)
    lowered = text.lower()
    codes = {getattr(e, attr) for e in chain for attr in ("code", "status_code")
             if isinstance(getattr(e, attr, None), int)}
    if 429 in codes or "resource_exhausted" in lowered or "quota" in lowered or "rate limit" in lowered:
        return ("Gemini's request limit was reached (the free tier allows only a few requests per minute, and each "
                "question takes several). Wait a minute and ask again. If it keeps happening, the daily quota may be used up.")
    if codes & {500, 502, 503, 504} or "unavailable" in lowered or "high demand" in lowered or "overloaded" in lowered:
        return "Gemini is busy right now (Google reports high demand). This is usually brief: please try again in a minute."
    if codes & {401, 403} or "api_key_invalid" in lowered or "api key not valid" in lowered or "permission_denied" in lowered:
        return "Gemini rejected the API key. Check GOOGLE_API_KEY in app/.env, then restart the server."
    if 404 in codes or "not_found" in lowered or "is not found" in lowered:
        return "Gemini does not know the model set in GEMINI_MODEL (app/.env). Check the exact model ID in Google AI Studio."
    if "timeout" in lowered or "timed out" in lowered or "deadline" in lowered:
        return "Gemini took too long to answer. Please try again, or ask a narrower question."
    return None


def ask_agent(message, history):
    try:
        return agent.ask(message, history)
    except HookError:
        raise
    except Exception as error:
        friendly = friendly_model_error(error)
        if friendly:
            raise HookError(friendly) from error
        raise


# ---------------------------------------------------------------------------
# Schema, SQL console, experiment decoding
# ---------------------------------------------------------------------------

def database_call(function, *args):
    try:
        return function(*args)
    except db.DatabaseError as error:
        raise HookError(str(error)) from error


def get_database_schema():
    schema = database_call(db.describe_schema)
    for table in schema["tables"]:
        table["description"] = TABLE_INFO.get(table["name"], ("",))[0]
    return schema


def execute_read_only_sql(query):
    return database_call(tools.run_read_only, query)


def decode_experiment_configuration(code):
    return tools.decode_experiment(code)


# ---------------------------------------------------------------------------
# Dashboard insights (live queries; the slow one is cached)
# ---------------------------------------------------------------------------

CACHED_INSIGHTS = {"cycle_time"}  # several window passes over all machine observations
CACHE_SECONDS = 600
insight_cache = {}
cache_lock = threading.Lock()


def clear_insight_cache():
    with cache_lock:
        insight_cache.clear()


def get_insight(kind):
    if kind not in INSIGHT_DEFINITIONS:
        raise HookError(f"Unknown insight '{kind}'.")
    definition = INSIGHT_DEFINITIONS[kind]
    if kind in CACHED_INSIGHTS:
        with cache_lock:
            hit = insight_cache.get(kind)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return {**hit[1], "cached": True}
    result = database_call(db.run_read_query, definition["sql"])
    insight = {key: definition[key] for key in ("title", "description", "sql", "label", "value", "unit")}
    insight.update(columns=result["columns"], rows=result["rows"], elapsed_ms=result["elapsed_ms"], cached=False)
    if kind in CACHED_INSIGHTS:
        with cache_lock:
            insight_cache[kind] = (time.monotonic(), insight)
    return insight


# ---------------------------------------------------------------------------
# Experiments (list: read connection; create/update/delete: write connection)
# ---------------------------------------------------------------------------

LIST_EXPERIMENTS = """
SELECT e.exp_code, e.num_pa, e.num_pb, e.num_tw, e.num_rows,
       (SELECT count(*) FROM runs_in r WHERE r.exp_code = e.exp_code) AS runs_in_count,
       COALESCE(o.n, 0) AS observation_count
FROM   experiment e
LEFT   JOIN (SELECT exp_code, count(*) AS n FROM observation GROUP BY exp_code) o USING (exp_code)
ORDER  BY e.exp_code
"""


def list_experiments():
    result = database_call(db.run_read_query, LIST_EXPERIMENTS, None, 10000)
    return [dict(zip(result["columns"], row)) for row in result["rows"]]


def parse_counts(fields, require_all):
    counts = {}
    for name in EXPERIMENT_FIELDS:
        value = fields.get(name)
        if value in (None, ""):
            if require_all:
                counts[name] = 0
            continue
        try:
            counts[name] = int(value)
        except (TypeError, ValueError):
            raise HookError(f"{name} must be a whole number.")
        if counts[name] < 0:
            raise HookError(f"{name} must be 0 or more.")
    return counts


def write(statement, params):
    """Run one statement on the write connection; returns all rows it returned."""
    try:
        with db.write_cursor() as cursor:
            cursor.execute(statement, params)
            rows = cursor.fetchall() if cursor.description else []
    except db.DatabaseError as error:
        raise HookError(str(error)) from error
    except errors.UniqueViolation as error:
        raise HookError("An experiment with that exp_code already exists.") from error
    except psycopg2.Error as error:
        raise HookError(db.describe_error(error)) from error
    clear_insight_cache()
    return rows


def experiment_row(row):
    return dict(zip(["exp_code", *EXPERIMENT_FIELDS], row))


def create_experiment(fields):
    code = (fields.get("exp_code") or "").strip()
    if not code:
        raise HookError("exp_code is required.")
    if len(code) > 100:
        raise HookError("exp_code can be at most 100 characters.")
    counts = parse_counts(fields, require_all=True)
    rows = write(
        "INSERT INTO experiment (exp_code, num_pa, num_pb, num_tw, num_rows) VALUES (%s, %s, %s, %s, %s) "
        "RETURNING exp_code, num_pa, num_pb, num_tw, num_rows",
        (code, *(counts[name] for name in EXPERIMENT_FIELDS)))
    return experiment_row(rows[0])


def update_experiment(code, fields):
    counts = parse_counts(fields, require_all=False)
    if not counts:
        raise HookError("Nothing to update.")
    assignments = ", ".join(f"{name} = %s" for name in counts)  # names come from EXPERIMENT_FIELDS only
    rows = write(
        f"UPDATE experiment SET {assignments} WHERE exp_code = %s "
        "RETURNING exp_code, num_pa, num_pb, num_tw, num_rows",
        (*counts.values(), code))
    if not rows:
        raise HookError(f"Experiment '{code}' not found.")
    return experiment_row(rows[0])


def delete_experiment(code):
    rows = write(
        """WITH counts AS (
               SELECT (SELECT count(*) FROM runs_in     WHERE exp_code = %(code)s) AS runs_in_rows,
                      (SELECT count(*) FROM observation WHERE exp_code = %(code)s) AS observation_rows
           ), gone AS (
               DELETE FROM experiment WHERE exp_code = %(code)s RETURNING exp_code
           )
           SELECT gone.exp_code, counts.runs_in_rows, counts.observation_rows FROM gone, counts""",
        {"code": code})
    if not rows:
        raise HookError(f"Experiment '{code}' not found.")
    _, runs_in_rows, observation_rows = rows[0]
    return {"deleted": code, "runs_in_rows": runs_in_rows, "observation_rows": observation_rows,
            "cascaded": ["runs_in", "observation", "machine_obs", "coordinator_obs", "transducer_obs"]}
