# StudentFlex AI

StudentFlex AI matches students with flexible part-time vacancies using timetable and availability constraints.
It combines deterministic job matching with a Coordinator–Delegator workflow and eight specialised workers.
Employers can submit vacancies; unconfigured job, geocoding and routing providers remain clearly unavailable.

## Project status

This repository is the `deployment-prep` branch. Local SQLite migration, health endpoint and backend tests pass (**31 passed, 1 skipped**; the PostgreSQL integration test is skipped). Frontend dependencies are not installed in this workspace because npm registry DNS failed; frontend checks have not passed here. No cloud services or live application URL are configured.

## Local setup

Requirements: Python 3.12, Node.js 20+, npm, PowerShell. Run commands from the repository root unless a `cd` is shown.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Keep your existing ignored `backend/.env` private. After the setup block, stay in the `backend` directory. For a local SQLite run, set the SQLite URL in the current PowerShell process; this takes precedence over `.env` without overwriting saved credentials. Run migrations and start the API in that same terminal:

```powershell
cd backend
$env:DATABASE_URL = "sqlite:///./studentflex_local.db"
$env:CORS_ORIGINS = "http://127.0.0.1:3000"
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
cd frontend
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm ci
npm run dev
```

Frontend: `http://127.0.0.1:3000`; API: `http://127.0.0.1:8000`; docs: `/docs`. Keep the host consistent because browser cookies are host-sensitive.

## Environment

Use the committed [backend/.env.example](backend/.env.example) and [frontend/.env.example](frontend/.env.example) as templates. They contain placeholders and local-only defaults. `.env`, `.env.local`, credentials, local databases, virtual environments and generated output are ignored. Never commit secrets. Set `DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS`, `RATE_LIMIT_REDIS_URL`, and production cookie settings privately for hosted environments. Frontend `NEXT_PUBLIC_API_URL` is a public API origin, never a secret.

## Local feature status and test logins

Implemented locally: student/employer account and profile flows, timetable and personal unavailable periods, deterministic matching, saved jobs/applications, employer vacancy/applicant management, the CWD Coordinator/Delegator/eight-worker workflow, and MCP stdio tools. Employer-created vacancies are submissions, not independently verified listings.

Not configured: Supabase staging database, Upstash Redis, Render, Vercel, live job-feed provider, business/geocoding provider, routing provider, and external LLM provider. Without those cloud providers, live discovery and provider-confirmed commute estimates are unavailable. No reusable test login credentials are provided; create synthetic local accounts.

## Test commands

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm ci
npm run typecheck
npm run lint
npm run build
npm audit
```

Latest backend run: **31 passed, 1 skipped**; the skip is the PostgreSQL integration test. SQLite migration reached revision `0001_initial`; in-process `GET /health` returned HTTP 200 (`{"status":"ok"}`). Frontend `npm ci` failed with `ENOTFOUND registry.npmjs.org`; frontend typecheck, lint, build and npm audit are not verified in this workspace.

## Features and provider status

- Student registration/login, profile, timetable, upload parsing, unavailable periods, saved jobs and application tracking: implemented; covered by local API tests where applicable.
- Employer profile, vacancy CRUD/status and applicant review: implemented with ownership checks; local API tests cover access control.
- CWD Coordinator, Delegator and eight workers: implemented. Workflow outputs distinguish unknown/unconfigured provider data.
- MCP stdio server: implemented with the tools listed below.
- JSON job feeds are optional and unconfigured in the sample environment. Employer submissions are labelled employer-submitted, not independently verified. No live business discovery, geocoder, routing or LLM provider is configured. Do not treat a nearby business as a vacancy or an unknown commute as provider-confirmed.
- No live staging or public deployment URL has been verified.

## API endpoints

Authentication: `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`, `POST /api/auth/logout-all`.

Student: `GET /health`, `GET /api/profile`, `PUT /api/profile`, `GET /api/timetable`, `PUT /api/timetable`, `PUT /api/availability/unavailable`, `POST /api/timetable/upload`, `POST /api/match`, `POST /api/orchestrate`, `GET /api/jobs/recommendations`, `GET /api/jobs/saved`, `POST /api/jobs/{job_id}/save`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/report`, `POST /api/jobs/{job_id}/applications`, `GET /api/applications`, `GET /api/dashboard`.

Employer: `GET /api/employer/profile`, `PUT /api/employer/profile`, `GET /api/employer/jobs`, `POST /api/employer/jobs`, `PATCH /api/employer/jobs/{job_id}`, `PATCH /api/employer/jobs/{job_id}/status`, `GET /api/employer/jobs/{job_id}/applications`, `GET /api/employer/applications/{application_id}`, `PATCH /api/employer/applications/{application_id}/status`.

## MCP tools

The official Python MCP SDK server (`python -m app.mcp_server`) exposes `check_shift_compatibility`, `evaluate_job_trust`, `analyse_job_details`, `estimate_commute_status`, and `list_tool_capabilities` over stdio.

## Security notes

Browser access uses HttpOnly access/refresh cookies, refresh rotation, logout invalidation, and CSRF cookie/header matching on unsafe requests. Production requires Secure cookies, exact CORS origins and shared Redis rate limiting. Local SQLite is for development only. Never use a production database for integration tests.

## AI usage log

AI assistance was used to help author and review project code, tests, configuration and documentation. StudentFlex decision outputs described here use deterministic Python validation, schedule matching and compatibility rules; no external LLM provider is configured. No real student data or confirmed vacancies were generated by AI.

## Architecture and deployment

See [ARCHITECTURE.md](ARCHITECTURE.md) for the workflow diagram, data model and trade-offs. Deployment descriptors are present at `backend/render.yaml` and `frontend/vercel.json`; they do not mean the services are deployed. The branch is pushed to the repository URL above. Do not present a staging URL until HTTPS/browser acceptance has passed.
