import json
import os
import re
import shutil
import sys
from pathlib import Path

import django

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "dist"
PAGES = {"chat": "index.html", "dashboard": "dashboard.html", "experiments": "experiments.html", "schema": "schema.html", "sql": "sql.html"}

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fabmetric.settings")
django.setup()

from django.template.loader import render_to_string

from console import mock_backend


def relative_links(html):
    html = re.sub(r'(href|src)="/static/', r'\1="static/', html)
    html = html.replace('href="/"', 'href="index.html"')
    return re.sub(r'href="/([a-z]+\.html)"', r'href="\1"', html)


def mock_data():
    return {
        "schema": mock_backend.get_database_schema(),
        "insights": mock_backend.INSIGHTS,
        "answers": mock_backend.ANSWERS,
        "intents": mock_backend.INTENTS,
        "outOfScope": mock_backend.OUT_OF_SCOPE,
        "experiments": mock_backend.list_experiments(),
        "machines": mock_backend.MACHINES,
    }


def build(api_base):
    shutil.rmtree(OUTPUT, ignore_errors=True)
    shutil.copytree(ROOT / "console" / "static" / "console", OUTPUT / "static" / "console")
    for name, filename in PAGES.items():
        (OUTPUT / filename).write_text(relative_links(render_to_string(f"console/{name}.html", {"active": name})), encoding="utf-8")
    config = {"apiBase": api_base, "mock": not api_base}
    (OUTPUT / "static" / "console" / "config.js").write_text(f"window.FABMETRIC = {json.dumps(config)};\n", encoding="utf-8")
    (OUTPUT / "mock-data.json").write_text(json.dumps(mock_data()), encoding="utf-8")
    (OUTPUT / ".nojekyll").write_text("")


if __name__ == "__main__":
    build(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "")
    print(f"built {OUTPUT}")
