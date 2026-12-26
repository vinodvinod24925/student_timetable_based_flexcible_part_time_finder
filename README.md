# student_timetable_based_flexcible_part_time_finder
uning agentic ai work flow

# StudentFlex AI

StudentFlex is a student job matching application with a Coordinator–Delegator–Worker workflow, deterministic timetable matching, employer submitted vacancies, and an official Python MCP server. The application distinguishes employer submitted records from independently verified listings and reports missing routing data as unknown.

## Local setup

Requirements: Python 3.12, Node.js 20 or newer, and PowerShell on Windows.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

For local use, keep `DATABASE_URL=sqlite:///./studentflex.db`, `AUTH_COOKIE_MODE=true`, and use one host consistently in the browser and API URL. With the sample configuration open `http://127.0.0.1:3000` (not `localhost`) so cookie site rules are consistent. Set a private `JWT_SECRET`; do not commit `.env`.

Apply migrations and start the API:

```powershell
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another PowerShell terminal:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Use the API at `http://127.0.0.1:8000` and frontend at `http://127.0.0.1:3000`. API docs are at `/docs`. On a fresh database the schema is migration-managed; do not turn on automatic schema creation in production.

## Authentication and security configuration

Browser auth uses `HttpOnly` access and refresh cookies with rotating, revocable refresh tokens. Cookie-authenticated writes require the readable CSRF cookie value in `X-CSRF-Token`; CORS allows credentials only for exact origins in `CORS_ORIGINS`. Production requires HTTPS (`APP_ENV=production` makes cookies Secure) and uses `SameSite=None` unless explicitly set. Use same-site custom domains for frontend and API in deployment, since browser third-party cookie controls may block unrelated hosting domains.

The API retains bearer-token support for non-browser clients. Do not enable the frontend legacy bearer mode for a public browser app. Registration, login, timetable uploads, student applications and employer writes use IP rate limits. Local development falls back to process memory. Production startup requires `RATE_LIMIT_REDIS_URL` and fails closed if Redis is unavailable; the shared Redis path has a fake-client unit test but has not been tested against a live Redis service.

When a dedicated Redis test endpoint is available, verify it without displaying credentials:

```powershell
$env:RATE_LIMIT_REDIS_URL='rediss://<user>:<password>@<host>:<port>/<db>'
cd backend
.\.venv\Scripts\python.exe scripts/verify_redis.py
```

Recommended production variables:

```text
APP_ENV=production
AUTH_COOKIE_MODE=true
AUTH_COOKIE_SAMESITE=none
AUTH_COOKIE_SECURE=true
JWT_SECRET=<private random value, at least 32 characters>
DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<database>
CORS_ORIGINS=https://app.example.com
RATE_LIMIT_REDIS_URL=rediss://<user>:<password>@<host>:<port>/<db>
```

Do not put secrets in `NEXT_PUBLIC_*` frontend variables. `NEXT_PUBLIC_API_URL` contains only the public API origin.

## Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm run typecheck
npm run lint
npm run build
```

For SQLite migration smoke testing, use an isolated database file:

```powershell
cd backend
$env:DATABASE_URL='sqlite:///./studentflex_migration_test.db'
alembic upgrade head
alembic downgrade base
alembic upgrade head
Remove-Item Env:DATABASE_URL
```

## PostgreSQL verification procedure

PostgreSQL support uses `psycopg` and the same `DATABASE_URL` consumed by SQLAlchemy and Alembic. SQLite tests are not PostgreSQL evidence. Point `DATABASE_URL` at a dedicated disposable test database, never production, then run:

```powershell
cd backend
$env:DATABASE_URL='postgresql+psycopg://<user>:<password>@<host>:5432/studentflex_test'
$env:STUDENTFLEX_POSTGRES_TEST_URL=$env:DATABASE_URL
alembic upgrade head
python -m pytest -q
alembic current
```

The API test suite creates and drops its test schema. Use a database whose name clearly identifies it as a test database. `test_postgres_integration.py` is guarded to accept only PostgreSQL URLs ending in `_test`; it verifies student/employer/vacancy/application records, foreign keys, and persistence after disposing and reopening SQLAlchemy's engine. To verify persistence across an actual backend process restart, run the API against the same test database, create synthetic records through the API, stop and restart Uvicorn without changing the database, and retrieve those records again. Record the PostgreSQL server/version, migration revision, test output and restart results. A SQLite run does not satisfy this procedure.

## Discovery and commute provenance

- Employer portal vacancies are real submissions by the account holder, but are labelled `employer_submitted` and are not identity verified by this app.
- Optional primary/secondary JSON feeds can be set with `JOB_FEED_PRIMARY_URL` / `JOB_FEED_SECONDARY_URL` and matching token variables. Only HTTPS URLs are used. No feed is configured in the sample environment; a connected feed is source confirmed, not employer verified.
- No business directory, geocoder, map provider or routing provider is configured. Nearby businesses are not promoted as vacancies. Commute is caller-provided when present and otherwise unknown; no route is invented.
- No LLM provider is configured. Current timetable and job analysis uses explicit fields, schemas and rule-based logic.

## Deployment preparation

`backend/render.yaml` and `frontend/vercel.json` are build descriptors, not evidence of a deployment. Before a pilot: configure managed PostgreSQL and verify the PostgreSQL procedure above; set production secrets; use same-site HTTPS frontend/API domains; configure the exact CORS origin; configure shared rate limiting and monitoring; run the complete synthetic acceptance journey against those deployed services; and review the vulnerability scan output. `origin` is configured to the repository supplied by the project owner, but no code has been committed or pushed and no hosting URL is available. Use [the browser security acceptance procedure](docs/browser-security-acceptance.md) after HTTPS staging domains are configured.
