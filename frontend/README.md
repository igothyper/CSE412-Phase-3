# FabMetric frontend

    python -m venv .venv && .venv\Scripts\activate
    pip install -r requirements.txt
    python manage.py runserver

Data comes from `console/mock_backend.py`. To use a real backend, write a module exposing the same functions and set `FABMETRIC_BACKEND=package.module`.
