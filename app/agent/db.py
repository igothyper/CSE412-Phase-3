"""PostgreSQL access for FabMetric.

Two kinds of connection:
- read: used by the agent and the SQL console. Every query runs in a READ ONLY
  transaction with a statement timeout and a row cap. It connects as DB_RO_USER
  when that is set (see database/04_readonly_role.sql), otherwise as DB_USER.
- write: used only by the experiments page. Connects as DB_USER.

Settings come from environment variables, loaded from app/.env.
"""
import math
import os
import time
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg2
from psycopg2 import errors, sql
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class DatabaseError(Exception):
    """A query failed; the message is safe to show to the user and the agent."""


def setting(name, default=None):
    value = os.environ.get(name, "").strip()
    return value or default


def timeout_ms():
    return int(setting("SQL_TIMEOUT_MS", "15000"))


def max_rows():
    return int(setting("SQL_MAX_ROWS", "500"))


def connect(user, password):
    params = {
        "dbname": setting("DB_NAME", "fabmetric"),
        "host": setting("DB_HOST", "localhost"),
        "port": setting("DB_PORT", "5432"),
        "user": user,
        "connect_timeout": 5,
        "application_name": "fabmetric",
    }
    if password:  # optional: local setups often use trust or SSPI auth
        params["password"] = password
    try:
        return psycopg2.connect(**params)
    except psycopg2.OperationalError as error:
        raise DatabaseError(f"Cannot connect to PostgreSQL: {str(error).strip()}") from error


def read_credentials():
    if setting("DB_RO_USER"):
        return setting("DB_RO_USER"), setting("DB_RO_PASSWORD")
    return setting("DB_USER", "postgres"), setting("DB_PASSWORD")


def write_credentials():
    return setting("DB_USER", "postgres"), setting("DB_PASSWORD")


@contextmanager
def read_cursor():
    conn = connect(*read_credentials())
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout_ms(),))
            yield cursor
        conn.rollback()  # nothing to keep: the transaction is read-only
    finally:
        conn.close()


@contextmanager
def write_cursor():
    conn = connect(*write_credentials())
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = %s", (timeout_ms(),))
            yield cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def to_json(value):
    """Turn a database value into something JSON can carry.

    NUMERIC arrives as Decimal (time and every ROUND(...) result); whole numbers
    become int, the rest float. Infinity/NaN (sigma is Infinity on over half of
    the observation rows) become the strings "Infinity"/"NaN", because bare
    Infinity is not valid JSON and breaks the browser's response.json().
    """
    if isinstance(value, Decimal):
        if not value.is_finite():
            return "NaN" if value.is_nan() else ("Infinity" if value > 0 else "-Infinity")
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, memoryview):
        return value.tobytes().hex()
    return value


def describe_error(error):
    if isinstance(error, errors.QueryCanceled):
        return f"Query was cancelled after {timeout_ms() / 1000:g} s (statement timeout). Aggregate more or filter first."
    if isinstance(error, errors.ReadOnlySqlTransaction):
        return "Read-only connection: the query tried to change data."
    message = (getattr(error, "pgerror", None) or str(error)).strip()
    return message.removeprefix("ERROR:").strip()


def run_read_query(query, params=None, row_limit=None):
    """Run one read-only query. Returns columns, rows, row_count, truncated, elapsed_ms."""
    row_limit = row_limit or max_rows()
    started = time.perf_counter()
    try:
        with read_cursor() as cursor:
            cursor.execute(query, params)
            if cursor.description is None:
                raise DatabaseError("The statement returned no result set.")
            columns = [column.name for column in cursor.description]
            fetched = cursor.fetchmany(row_limit + 1)
    except psycopg2.Error as error:
        raise DatabaseError(describe_error(error)) from error
    truncated = len(fetched) > row_limit
    rows = [[to_json(value) for value in row] for row in fetched[:row_limit]]
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


SCHEMA_COLUMNS = """
SELECT table_name, column_name, data_type, character_maximum_length,
       numeric_precision, numeric_scale, is_nullable
FROM   information_schema.columns
WHERE  table_schema = 'public'
ORDER  BY table_name, ordinal_position
"""

SCHEMA_KEYS = """
SELECT con.conrelid::regclass::text AS table_name,
       con.contype,
       ARRAY(SELECT a.attname FROM unnest(con.conkey) WITH ORDINALITY k(attnum, n)
             JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
             ORDER BY k.n)::text[] AS columns,
       con.confrelid::regclass::text AS ref_table,
       ARRAY(SELECT a.attname FROM unnest(con.confkey) WITH ORDINALITY k(attnum, n)
             JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.attnum
             ORDER BY k.n)::text[] AS ref_columns
FROM   pg_constraint con
WHERE  con.connamespace = 'public'::regnamespace AND con.contype IN ('p', 'f')
ORDER  BY 1, con.contype DESC, con.conname
"""


def type_name(data_type, length, precision, scale):
    if data_type == "character varying":
        return f"varchar({length})" if length else "varchar"
    if data_type == "numeric" and precision is not None:
        return f"numeric({precision},{scale})"
    return data_type


def describe_schema():
    """Tables of the public schema with columns, keys and exact row counts. No row data."""
    try:
        with read_cursor() as cursor:
            cursor.execute(SCHEMA_COLUMNS)
            column_rows = cursor.fetchall()
            cursor.execute(SCHEMA_KEYS)
            key_rows = cursor.fetchall()
            tables = {}
            for table, column, data_type, length, precision, scale, nullable in column_rows:
                tables.setdefault(table, {"name": table, "columns": [], "primary_key": [], "foreign_keys": []})
                tables[table]["columns"].append({
                    "name": column, "type": type_name(data_type, length, precision, scale),
                    "nullable": nullable == "YES", "pk": False, "fk": None,
                })
            for table, kind, columns, ref_table, ref_columns in key_rows:
                if table not in tables:
                    continue
                if kind == "p":
                    tables[table]["primary_key"] = list(columns)
                else:
                    tables[table]["foreign_keys"].append(
                        {"columns": list(columns), "ref_table": ref_table, "ref_columns": list(ref_columns)})
            for table in tables.values():
                by_name = {column["name"]: column for column in table["columns"]}
                for name in table["primary_key"]:
                    by_name[name]["pk"] = True
                for fk in table["foreign_keys"]:
                    for column, ref_column in zip(fk["columns"], fk["ref_columns"]):
                        if by_name[column]["fk"] is None:  # keep the first (most specific) reference
                            by_name[column]["fk"] = f"{fk['ref_table']}.{ref_column}"
                cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table["name"])))
                table["row_count"] = cursor.fetchone()[0]
    except psycopg2.Error as error:
        raise DatabaseError(describe_error(error)) from error
    return {"tables": list(tables.values())}
