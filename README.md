# FabMetric (CSE412 Phase 3)

FabMetric is a natural-language interface over a PostgreSQL database of semiconductor-fab
simulation data (the ACIMS Two-Stage Cascade Mini-Fab dataset: 18 runs, 25 components,
217,912 observations). You ask a question in a chat page. An agent built with LangChain and
Gemini reads the schema, writes read-only SQL, runs it, checks the result and answers with a
short written summary, the result table, a chart and the SQL it used.

## Project layout

```
database/                 Phase 2 SQL (schema, data load, queries) and the CSV data
  fabmetric_schema.sql    the 11-table schema
  02_load_data.sql        loads the data (run from inside database/)
  03_queries.sql          the Phase 2 example queries
  04_readonly_role.sql    read-only login role for the agent (optional, recommended)
docs/                     Phase 1 proposal and Phase 2 report
app/                      the Django web app
  agent/                  the FabMetric agent
    db.py                 PostgreSQL connections (read-only and write)
    tools.py              the four agent tools
    prompts.py            the agent's system prompt
    agent.py              LangChain + Gemini agent
    live_backend.py       what the web pages call: chat, schema, SQL, dashboard, experiments
  console/                pages, templates, JavaScript, and the mock backend
  fabmetric/              Django settings
  .env.example            settings template (copy to app/.env)
```

## Setup

You need Python 3.12 or newer, PostgreSQL (tested on 18) and a Google AI Studio API key.
The commands below are for Windows PowerShell; on macOS or Linux use `source venv/bin/activate`
and `cp` instead of `Copy-Item`.

### 1. PostgreSQL and the data

Each machine needs its own PostgreSQL with the FabMetric data loaded, and its own
password: nothing about the database is shared through the repo. If `psql` is not on your
PATH, use its full path, e.g. `"C:\Program Files\PostgreSQL\18\bin\psql.exe"`.

```powershell
createdb -U postgres fabmetric
psql -U postgres -d fabmetric -f database/fabmetric_schema.sql
cd database
psql -U postgres -d fabmetric -f 02_load_data.sql    # must run from inside database/
cd ..
```

Check the load: `observation` should have 217,912 rows (105,288 machine, 52,295 coordinator
and 60,329 transducer observations), with 18 experiments and 448 `runs_in` rows.

### 2. Read-only role for the agent (recommended)

`database/04_readonly_role.sql` creates a login role `fabmetric_ro` that can only read the
tables. Every session of that role is read-only and has a 15 s statement timeout, so even a
bad query from the agent cannot change data. Choose your own password when you run it:

```powershell
psql -U postgres -d fabmetric -1 -v ro_password='choose-a-password' -f database/04_readonly_role.sql
```

Then set `DB_RO_USER=fabmetric_ro` and `DB_RO_PASSWORD` in `app/.env` (step 4). The script can
be run again safely. Without it, the agent connects as `DB_USER`, still inside a read-only
transaction with a timeout and a blocklist of unsafe functions.

### 3. Python environment

From the repo root:

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r app/requirements.txt
```

### 4. Settings (`app/.env`)

```powershell
Copy-Item app/.env.example app/.env
```

Open `app/.env` and fill in your values. It is listed in `app/.gitignore`: never commit it.

| Setting | Meaning |
|---|---|
| `DB_NAME`, `DB_HOST`, `DB_PORT` | Where the database is (default `fabmetric` on `localhost:5432`). |
| `DB_USER`, `DB_PASSWORD` | Owner account, used by the experiments page to write. Leave the password empty if your Postgres does not ask for one. |
| `DB_RO_USER`, `DB_RO_PASSWORD` | Read-only account from step 2, used by the agent and the SQL console. Leave empty to fall back to `DB_USER`. |
| `SQL_TIMEOUT_MS`, `SQL_MAX_ROWS` | Statement timeout and row cap for read-only queries (default 15000 ms, 500 rows). |
| `GOOGLE_API_KEY` | Your key from Google AI Studio (aistudio.google.com, "Get API key"). |
| `GEMINI_MODEL` | The Gemini model ID to use, exactly as AI Studio shows it. |
| `AGENT_MAX_STEPS` | Most tool calls the agent may make for one question (default 12). |
| `FABMETRIC_BACKEND` | `agent.live_backend` (default) or `console.mock_backend` for canned demo data with no database or key. |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` | Django settings for local use. |

### 5. Run

```powershell
cd app
python manage.py runserver
```

Open http://127.0.0.1:8000. The sidebar badge shows `LINK: LIVE` with the real backend.

## The pages

- **Agent** (chat): ask questions in plain English. Each answer shows a verification badge, a
  chart, the result table, the SQL and the agent's steps.
- **Telemetry**: the three Phase 2 analyses (idle machines, bottleneck queues, cycle time),
  run live. The cycle-time query is cached for 10 minutes; editing experiments clears the cache.
- **Experiments**: list, create, edit and delete experiments. These are real writes through a
  separate write connection. Deleting asks for confirmation first and says how many
  observations go with it, because the delete cascades to `runs_in` and all observation tables.
- **Schema**: tables, columns, keys and row counts, read from the database.
- **SQL console**: run your own read-only query.

## How the agent works

The agent has the four tools from the Phase 1 proposal:

| Tool | What it does |
|---|---|
| `get_database_schema()` | Tables, typed columns, keys and row counts from the catalog, plus the allowed segment, stage and phase values. No row data. |
| `execute_read_only_sql(query)` | Runs one `SELECT`/`WITH` statement and returns JSON rows, or the error so the agent can fix the query. |
| `decode_experiment_configuration(experiment_code)` | Splits a code like `12-18-6-1541` into Product A, Product B and test wafers and the row count (returned as both `num_rows` and `total_steps`), and checks it against the `experiment` table. |
| `verify_result(query, result)` | Sanity checks before answering: no negative times or counts, percentages within 0-100, no phase or segment names that do not exist, empty or truncated results. |

Safety layers on every agent query: only a single `SELECT`/`WITH` is accepted, unsafe functions
(such as `pg_read_file` and `pg_sleep`) are refused, the query runs in a read-only transaction
with a statement timeout and a row cap, and with step 2 the login itself can only read.

Two requests from the proposal cannot be answered with this dataset, which has no maintenance
events and no per-lot tracking: unscheduled downtime longer than 120 minutes, and lots that
spent more than 30% of their cycle time in queue. The agent says so and suggests a related
question instead.

## Troubleshooting

- **"Gemini's request limit was reached"**: the free tier allows only a few requests per
  minute, and each question takes several. Wait a minute. If it persists, the daily quota may
  be used up.
- **"Gemini is busy right now"**: Google reports high demand. It is usually brief; try again.
- **"The agent is not configured"**: set `GOOGLE_API_KEY` and `GEMINI_MODEL` in `app/.env` and
  restart the server.
- **"Cannot connect to PostgreSQL"**: check that Postgres is running and the `DB_*` settings,
  including the password if your server needs one.
- **Empty pages or zero counts**: the data is not loaded; see step 1.
