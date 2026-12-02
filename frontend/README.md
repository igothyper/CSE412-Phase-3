# FabMetric frontend

## Run locally (Django)

Windows: double-click `run.bat`. Mac/Linux: `./run.sh`.

It creates the virtualenv, installs Django, starts the server and opens http://localhost:8000.

Data comes from `console/mock_backend.py`. To use a Python backend module, expose the same functions and set `FABMETRIC_BACKEND=package.module`.

## GitHub Pages (static)

    python build_static.py            # in-browser mock data
    python build_static.py https://api.example.com   # talk to a live backend

The build writes `dist/`, which is published on the `gh-pages` branch.

To connect a backend without rebuilding, edit `static/console/config.js` on `gh-pages`:

    window.FABMETRIC = {"apiBase": "https://api.example.com", "mock": false};

The backend must be served over HTTPS, allow CORS from the Pages origin, and implement:

| Method | Path | Body / query |
| --- | --- | --- |
| POST | `/api/chat` | `{message, history}` |
| GET | `/api/schema` | |
| POST | `/api/sql` | `{query}` |
| GET | `/api/insights/{idle,bottleneck,cycle_time}` | |
| GET, POST | `/api/experiments` | `{exp_code, num_pa, num_pb, num_tw, num_rows}` |
| GET | `/api/experiments/decode` | `?code=` |
| PATCH, DELETE | `/api/experiments/{code}` | |
| GET | `/api/health` | returns `{ok, backend}` |

Response shapes match `console/mock_backend.py`. Errors return a non-2xx status with `{"error": "message"}`.
