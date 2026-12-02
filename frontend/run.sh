#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
(sleep 2 && (open http://localhost:8000 || xdg-open http://localhost:8000) 2>/dev/null) &
.venv/bin/python manage.py runserver 8000
