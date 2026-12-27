# StudentFlex AI production readiness audit

Status update: local implementation and checks in this workspace. This is not a deployment approval.

## Summary

| Area | Status | Evidence / remaining limit |
|---|---|---|
| Existing CWD architecture, eight workers and MCP SDK | VERIFIED (existing scope) | Existing worker/CWD tests remain in the full backend suite. No orchestration replacement was made. Prior MCP stdio checks remain prior evidence; they were not repeated in this turn. |
| Student auth and token revocation | VERIFIED at application level | Refresh rotation, logout invalidation, cookie and bearer compatibility are covered by TestClient. No public HTTPS browser session was available for live validation. |
| Browser cookie security | VERIFIED at application level; browser NOT TESTED | HttpOnly access/refresh cookies; readable CSRF cookie + header on unsafe requests; production Secure/SameSite checks and exact-origin CORS tested in TestClient. A live browser test procedure is prepared in `docs/browser-security-acceptance.md`; staging URLs are not configured. |
| Registration/login/upload throttling | PARTIALLY VERIFIED | Local in-memory limits and Redis-backed shared limits are implemented; fake-client and production-startup guard tests pass. A live Redis service was not available. Production startup requires `RATE_LIMIT_REDIS_URL`. |
| Input/upload/error security | VERIFIED for implemented controls | URL scheme validation, Pydantic bounds, upload size/type/signature checks, expanded XLSX size limit, redacted validation errors, and response security headers tested. This is not a full penetration test. |
| Employer portal | VERIFIED at application level; frontend build VERIFIED | UI/API support employer name, create/edit/close/reopen vacancy, applicant list/detail, and status changes. API test verifies another employer cannot read applicants/details. No live-browser acceptance was run. |
| SQLite migrations and relational constraints | VERIFIED | Isolated SQLite migration upgrade → downgrade → upgrade succeeded; head is `0001_initial`. Test suite now checks orphan application foreign-key rejection. |
| PostgreSQL support | PARTIALLY VERIFIED; live test BLOCKED | SQLAlchemy URL normalization and `psycopg` dependency are present. Local URL-guard tests reject SQLite and non-`_test` databases and accept a PostgreSQL `_test` URL. The guarded integration test remains skipped. A local `.env` contains a PostgreSQL URL whose database name does not end in `_test`; it was not used. `psql` is absent, Docker daemon unavailable, and no dedicated test URL is configured. |
| Provider readiness | NOT IMPLEMENTED for live provider services | Optional HTTPS JSON feeds exist but no endpoint/key is configured. No nearby business API, geocoder, route provider or LLM provider is active. Employer entries are actual account submissions but unverified. Missing commute stays unknown. |
| Dependency audit | BLOCKED | Online `npm audit --audit-level=low` failed resolving `registry.npmjs.org`; `pip-audit` installation failed resolving `pypi.org`. No current online vulnerability count is available. Prior offline npm output is explicitly not treated as a clean audit. GitHub CI is configured to run online scans but has not run. |
| Deployment/runtime | BLOCKED | Read-only dashboard inspection found a paused Supabase project, an existing Upstash free-tier Redis database with zero usage, no Render services, and Vercel still on onboarding. The app environment has no Redis URL, and no live application URLs or staging domains exist. Code is committed and pushed to `deployment-prep`; no application deployment exists. |

## Work completed

### Authentication and security

- Added default browser cookie mode. Access and refresh cookies are HttpOnly; CSRF token cookie is readable by the browser and must match `X-CSRF-Token` on authenticated unsafe requests and refresh. Refresh tokens continue rotating and revoking; logout clears cookies and invalidates the account token version.
- Production cookie mode sets Secure and defaults to SameSite=None. Production startup rejects short or placeholder JWT secrets. Bearer authentication remains available for non-browser/API clients and legacy tests.
- CORS permits credentials only for explicit `CORS_ORIGINS` entries; wildcard configuration is rejected.
- Added registration/login/upload/application/employer-write limits with Redis-backed shared counters in production and a process-local development fallback; production fails startup without a reachable Redis configuration. Added bounded input lengths, HTTP(S)-only employer source URLs, upload byte/type/signature checks, XLSX expansion limits, redacted validation error bodies, and browser security headers.
- Fake Redis regression coverage checks shared counts across separate client objects, `Retry-After`, expiry/reset, and production's missing-Redis startup guard. The credential-safe live script `backend/scripts/verify_redis.py` was run and returned `BLOCKED: RATE_LIMIT_REDIS_URL is not configured`. Connectivity and real multi-instance behavior remain unverified.
- Passwords and tokens are not included in request logging. No full penetration test or external vulnerability review was performed.

### Employer portal

- Added employer profile read/update endpoints and UI.
- Added vacancy edit and close/reopen controls. Employers can set a vacancy to employer-submitted or expired; employer accounts cannot self-mark vacancies as verified.
- Added applicant list, application details and application status update endpoints and UI.
- Ownership checks scope profile, vacancy, applicant lists, application details and status updates to the authenticated employer. Cross-employer access is covered by regression tests.

### Database and provider configuration

- `DATABASE_URL` supports SQLite and PostgreSQL/psycopg URL forms, including `postgres://` normalization. SQLite enables foreign-key enforcement.
- Local SQLite migration cycle passed. PostgreSQL migration, persistence across backend restart and relationship testing remain BLOCKED until a dedicated PostgreSQL test database is available.
- Optional JSON feed adapters require configured HTTPS URLs and optional bearer tokens. The sample config leaves them blank. There are no currently active public job or routing providers.

## Test results from this workspace

| Check | Result | Command / evidence |
|---|---|---|
| Backend suite | VERIFIED: 30 passed, 1 skipped | `backend\.venv\Scripts\python.exe -m pytest -q`; opt-in PostgreSQL integration test skipped because no `STUDENTFLEX_POSTGRES_TEST_URL` is configured. |
| Existing backend tests | VERIFIED: 19 prior cases preserved | Full suite includes original phase 2, workers and CWD test files; nine security/employer tests and two PostgreSQL URL-guard tests pass. |
| Frontend TypeScript | VERIFIED | `npm run typecheck` |
| Frontend lint | VERIFIED | `npm run lint` |
| Frontend production build | VERIFIED | `npm run build`; one earlier attempt hit an invalid generated `.next` reparse entry under OneDrive; removing only the ignored generated cache and rerunning passed. |
| SQLite migration cycle | VERIFIED | `DATABASE_URL=sqlite:///./studentflex_migration_acceptance.db`; `alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`, `alembic current` → `0001_initial`. Temporary test DB removed. |
| Python installed dependency consistency | PARTIALLY VERIFIED | `python -m pip check` found no conflicts in installed packages. The newly declared Redis client could not be installed in this offline workspace, so the live Redis integration has not been exercised. |
| npm advisory scan | BLOCKED | Online `npm audit --audit-level=low` failed with `ENOTFOUND registry.npmjs.org`; offline data was not used as a clean result. |
| Python vulnerability scan | BLOCKED | `python -m pip install pip-audit` failed with `ENOTFOUND pypi.org`; `python -m pip_audit` did not run. |
| PostgreSQL migration / restart persistence | BLOCKED | URL validation tests passed, but the opt-in PostgreSQL test for student/employer/vacancy/application records, FK enforcement and persistence after engine reopen was skipped. `psql` is unavailable and `docker info` could not connect to the Docker Desktop daemon. An actual backend-process restart remains part of live acceptance. |
| Live HTTP/browser end-to-end | NOT TESTED | The browser procedure is in `docs/browser-security-acceptance.md`. No staging origins or successful browser network path are configured. |

The backend emitted three dependency/framework deprecation warnings during tests (FastAPI `on_event` and Starlette/httpx integration). They did not fail tests; they should be resolved before dependency upgrades.

## Provider and listing labels

- **Employer-submitted vacancy:** created by an authenticated employer account; not independently employer-verified.
- **Source-confirmed JSON feed record:** returned by a configured HTTPS feed; not necessarily employer-verified.
- **Verified vacancy:** no external verification service is configured. Employers cannot self-assign this status through the current portal.
- **Nearby business without a vacancy:** no business discovery provider is configured and no such business is represented as a job.
- **Commute:** caller-supplied values can be displayed as supplied; otherwise the result is unknown. No route provider currently confirms duration or distance.

## GitHub preparation

- Added root `.gitignore` entries for `.env` files, local databases, virtual environments, uploads and generated frontend artifacts. `.env.example` files are explicitly allowed.
- Added a complete frontend `package-lock.json`, backend/frontend environment examples, GitHub CI checks, and Dependabot schedules.
- Current branch: `deployment-prep`, based on fetched `origin/main` at `6fdf9e5` (`Initial commit`). That remote commit contains only a two-line README; the original two lines are preserved at the top of the expanded local README. The owner-provided `origin` is configured. Owner-confirmed author identity was set locally. Implementation commit `5aac6c6` (`Add StudentFlex AI application`) was pushed to `origin/deployment-prep`; `origin/main` remains at `6fdf9e5`. No force-push or deployment occurred.
- Sensitive file check: the local `backend/.env` exists and is ignored; its non-test database URL was not used. `frontend/.env.local` is absent. `.env.example` files are allowed by the ignore rules and contain placeholders only. Pattern scan of non-ignored project files found only the env example placeholder and synthetic test values; no key/private-key patterns were found. No secret values were printed.
- `.env` remains local and must stay excluded. Use private hosting secrets for JWT, database and feed credentials.

## Hosting dashboard observation (2026-12-23)

- Supabase: the signed-in account has one free-plan organization with one project; the project is paused. No migration, database connection or application persistence check was run from this dashboard.
- Upstash: an existing Redis database named `student_flex_agentic_ai` is visible on the free tier (AWS Mumbai); dashboard counters showed 0 commands, 0 B bandwidth and 0 B storage. Its token was masked and not copied. The repository's configured runtime still has no `RATE_LIMIT_REDIS_URL`, so service reachability and shared limiter behavior are not verified.
- Render: dashboard reports no services created.
- Vercel: dashboard is at “Onboard Your Agent”; no StudentFlex project or deployment URL was observed.
- These account/resource observations do not establish a live deployment. No resources were created, modified, or billed during this inspection.

## Remaining blockers before a public pilot

1. Resume/provision an appropriate Supabase project and provide a dedicated test database URL ending in `_test`; the existing local `.env` database was deliberately not used. Run migrations and the PostgreSQL integration test, then verify data after an actual backend process restart.
2. Restore internet access or run CI with network access; finish online `pip-audit` and `npm audit`, then resolve any findings.
3. Configure the existing Upstash endpoint and token as `RATE_LIMIT_REDIS_URL` in the private test environment, run real connectivity/expiry checks, and verify the shared limiter with multiple live app instances. Do not place the token in Git or chat.
4. Configure staging HTTPS frontend/API origins and run the browser procedure in `docs/browser-security-acceptance.md`.
5. Create/configure the Render backend and Vercel frontend projects, then set production JWT, PostgreSQL, Redis, same-site HTTPS domains, `AUTH_COOKIE_MODE=true`, `AUTH_COOKIE_SECURE=true`, and exact `CORS_ORIGINS` in their secret/environment settings.
6. Review the pushed `deployment-prep` branch and open a pull request to `main` only after the infrastructure, scan and browser blockers above are resolved. The existing remote `main` history remains intact.
7. Add monitoring, backup/restore checks, and a production security review. Configure authorized discovery/routing providers if live nearby vacancies or provider-confirmed commute data are required.

## Deployment steps after blockers are cleared

1. Review the pushed `deployment-prep` branch and its CI results. After blockers are resolved, open a pull request to `main`; do not force-push or merge without review.
2. Provision managed PostgreSQL and a dedicated test database; run the documented PostgreSQL migration and restart-persistence procedure first.
3. Configure the backend hosting service with the production variables above, deploy migrations before serving, and validate `/health`, `/docs` and `/openapi.json` over HTTPS.
4. Deploy the frontend on a same-site HTTPS domain and set `NEXT_PUBLIC_API_URL` plus `NEXT_PUBLIC_AUTH_COOKIE_MODE=true`.
5. Set backend `CORS_ORIGINS` to the exact frontend origin. Run the full browser acceptance workflow and record actual HTTP results.
6. Review security scans, logs, database backup/restore, error handling and availability before inviting pilot users.

**Readiness decision: BLOCKED for public deployment.** Local functional checks are substantially stronger, but PostgreSQL, online dependency scanning, live HTTPS browser integration, shared rate limiting and deployment operations remain unverified or unconfigured.
