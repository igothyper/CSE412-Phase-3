# FabMetric app

The Django web app and the FabMetric agent. Setup, settings and how it works are in the
[main README](../README.md).

Quick start, after the database is loaded and `app/.env` is filled in (from the repo root):

    venv\Scripts\activate
    pip install -r app/requirements.txt
    cd app
    python manage.py runserver

Set `FABMETRIC_BACKEND=console.mock_backend` in `app/.env` to run with canned demo data
(no database or API key needed).
