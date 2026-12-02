import json
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from . import hooks
from .hooks import HookError


def page(template, active):
    @ensure_csrf_cookie
    def view(request):
        return render(request, f"console/{template}.html", {"active": active})
    return view


chat_page = page("chat", "chat")
dashboard_page = page("dashboard", "dashboard")
experiments_page = page("experiments", "experiments")
schema_page = page("schema", "schema")
sql_page = page("sql", "sql")


def json_api(*methods):
    def decorator(view):
        @require_http_methods(methods)
        @wraps(view)
        def wrapper(request, **kwargs):
            try:
                return JsonResponse(view(request, **kwargs), safe=False)
            except HookError as error:
                return JsonResponse({"error": str(error)}, status=400)
            except Exception as error:
                return JsonResponse({"error": f"Backend error: {error}"}, status=502)
        return wrapper
    return decorator


def body(request):
    try:
        return json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        raise HookError("Invalid JSON body.")


@json_api("POST")
def api_chat(request):
    payload = body(request)
    message = (payload.get("message") or "").strip()
    if not message:
        raise HookError("Message is empty.")
    return hooks.ask_agent(message, payload.get("history") or [])


@json_api("GET")
def api_schema(request):
    return hooks.get_database_schema()


@json_api("POST")
def api_sql(request):
    return hooks.execute_read_only_sql(body(request).get("query", ""))


@json_api("GET")
def api_insights(request, kind):
    return hooks.get_insight(kind)


@json_api("GET", "POST")
def api_experiments(request):
    if request.method == "GET":
        return hooks.list_experiments()
    return hooks.create_experiment(body(request))


@json_api("GET")
def api_decode(request):
    return hooks.decode_experiment_configuration(request.GET.get("code", ""))


@json_api("PATCH", "DELETE")
def api_experiment_detail(request, code):
    if request.method == "PATCH":
        return hooks.update_experiment(code, body(request))
    return hooks.delete_experiment(code)


def api_health(request):
    return JsonResponse({"ok": True, "backend": settings.FABMETRIC_BACKEND})
