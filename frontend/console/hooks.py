import re
from importlib import import_module

from django.conf import settings


class HookError(Exception):
    pass


FORBIDDEN_KEYWORDS = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|call|do|vacuum)\b", re.I)
STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")


def backend(function, *args):
    return getattr(import_module(settings.FABMETRIC_BACKEND), function)(*args)


def assert_read_only(query):
    query = (query or "").strip().rstrip(";").strip()
    if not query:
        raise HookError("Query is empty.")
    if ";" in query:
        raise HookError("Only a single statement is allowed.")
    if not re.match(r"(select|with)\b", query, re.I):
        raise HookError("Only SELECT / WITH queries are allowed.")
    forbidden = FORBIDDEN_KEYWORDS.search(STRING_LITERAL.sub("''", query))
    if forbidden:
        raise HookError(f"Read-only mode: '{forbidden.group(0).upper()}' is not allowed.")
    return query


def get_database_schema():
    return backend("get_database_schema")


def execute_read_only_sql(query):
    return backend("execute_read_only_sql", assert_read_only(query))


def decode_experiment_configuration(code):
    return backend("decode_experiment_configuration", code)


def ask_agent(message, history):
    return backend("ask_agent", message, history)


def list_experiments():
    return backend("list_experiments")


def create_experiment(fields):
    return backend("create_experiment", fields)


def update_experiment(code, fields):
    return backend("update_experiment", code, fields)


def delete_experiment(code):
    return backend("delete_experiment", code)


def get_insight(kind):
    return backend("get_insight", kind)
