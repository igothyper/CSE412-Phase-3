"""The FabMetric agent: LangChain + Gemini, with the four tools from tools.py.

ask(message, history) runs one chat turn and returns the reply shape that the
chat page (console/static/console/chat.js) renders:
    {answer, sql, columns, rows, chart, verification, tool_calls}
The Gemini model name and API key come only from the environment (app/.env).
"""
import json

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from console.hooks import HookError

from . import db, tools
from .prompts import SYSTEM_PROMPT


def make_model():
    from langchain_google_genai import ChatGoogleGenerativeAI

    api_key = db.setting("GOOGLE_API_KEY")
    model_name = db.setting("GEMINI_MODEL")
    missing = [name for name, value in (("GOOGLE_API_KEY", api_key), ("GEMINI_MODEL", model_name)) if not value]
    if missing:
        raise HookError(f"The agent is not configured: set {' and '.join(missing)} in app/.env.")
    # No temperature: the configured model uses fixed sampling and warns if one is passed.
    return ChatGoogleGenerativeAI(model=model_name, google_api_key=api_key, max_retries=2, timeout=90)


def build_agent(model=None):
    return create_agent(model or make_model(), tools=tools.TOOLS, system_prompt=SYSTEM_PROMPT)


def max_steps():
    return int(db.setting("AGENT_MAX_STEPS", "12"))


def history_messages(message, history):
    """Turn the page's [{role: 'user'|'bot', text}] history into LangChain messages.

    chat.js sends the current message as the last history item too, so it is
    dropped here and added once at the end.
    """
    items = [item for item in (history or []) if isinstance(item, dict) and (item.get("text") or "").strip()]
    if items and items[-1].get("role") == "user" and items[-1]["text"].strip() == message:
        items = items[:-1]
    messages = [HumanMessage(item["text"]) if item.get("role") == "user" else AIMessage(item["text"])
                for item in items[-10:]]
    return messages + [HumanMessage(message)]


def parse_json(text):
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None


def summarize_output(name, output):
    """A short, readable version of a tool's output for the 'Agent steps' trace."""
    data = parse_json(output)
    if isinstance(data, dict) and "error" in data:
        return f"error: {data['error']}"
    if name == "get_database_schema":
        return f"{output.count('TABLE ')} tables with columns, keys and value notes"
    if name == "execute_read_only_sql" and isinstance(data, dict):
        more = " (truncated)" if data.get("truncated") else ""
        return f"{data.get('row_count', 0)} rows{more}, {data.get('elapsed_ms', '?')} ms"
    if name == "verify_result" and isinstance(data, dict):
        return ("passed: " if data.get("ok") else "failed: ") + data.get("note", "")
    return data if data is not None else output


def collect_steps(messages):
    """Pair each tool call with its ToolMessage; returns a list of steps in order."""
    outputs = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    steps = []
    for message in messages:
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls or []:
            result = outputs.get(call["id"])
            raw = result.content if result is not None else ""
            raw = raw if isinstance(raw, str) else json.dumps(raw)
            data = parse_json(raw)
            failed = result is None or (isinstance(data, dict) and "error" in data) or getattr(result, "status", "") == "error"
            steps.append({"name": call["name"], "input": call.get("args", {}), "raw": raw, "data": data,
                          "status": "error" if failed else "ok"})
    return steps


def pick_chart(columns, rows):
    """Bar chart of the first numeric column against the first text column, for 2-30 rows."""
    if not (2 <= len(rows) <= 30):
        return None
    def is_number(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    text_columns = [i for i, _ in enumerate(columns) if all(isinstance(r[i], str) for r in rows)]
    number_columns = [i for i, _ in enumerate(columns) if all(is_number(r[i]) for r in rows)]
    if not text_columns or not number_columns:
        return None
    # Prefer an id-like label (component_id, coordinator) over segment_name, which the chart colors anyway.
    label = next((i for i in text_columns if columns[i] != "segment_name"), text_columns[0])
    return {"label_col": columns[label], "value_col": columns[number_columns[0]]}


def final_text(messages):
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            text = message.text.strip()
            if text:
                return text
    return ""


def build_reply(answer, steps):
    reply = {"answer": answer, "sql": None, "columns": [], "rows": [], "chart": None, "verification": None,
             "tool_calls": [{"name": s["name"], "input": s["input"], "output": summarize_output(s["name"], s["raw"]),
                             "status": s["status"]} for s in steps]}
    last_sql = next((s for s in reversed(steps) if s["name"] == "execute_read_only_sql" and s["status"] == "ok"
                     and isinstance(s["data"], dict)), None)
    if last_sql:
        query, result = last_sql["input"].get("query", ""), last_sql["data"]
        reply.update(sql=query.strip(), columns=result["columns"], rows=result["rows"],
                     chart=pick_chart(result["columns"], result["rows"]))
        # Our own check on the real rows, so the badge does not depend on what the model passed in.
        check = tools.check_result(query, result)
        reply["verification"] = {"ok": check["ok"], "note": check["note"]}
    return reply


def ask(message, history=None, model=None):
    """Run one chat turn. Raises HookError for configuration problems."""
    message = (message or "").strip()
    if not message:
        raise HookError("Message is empty.")
    agent = build_agent(model)
    inputs = {"messages": history_messages(message, history)}
    sent = len(inputs["messages"])
    try:
        state = agent.invoke(inputs, config={"recursion_limit": 2 * max_steps() + 1})
    except GraphRecursionError:
        return build_reply(
            f"I stopped after {max_steps()} steps without a confident answer. Try asking a narrower question, "
            "for example about one segment, coordinator or experiment.", [])
    new_messages = state["messages"][sent:]
    steps = collect_steps(new_messages)
    answer = final_text(new_messages) or "I could not produce an answer for that question."
    return build_reply(answer, steps)
