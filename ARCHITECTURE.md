# StudentFlex AI Architecture

## System view

```mermaid
flowchart LR
  Browser[Next.js student/employer UI] -->|HTTPS JSON, cookies + CSRF| API[FastAPI API]
  API --> Coord[Coordinator]
  Coord --> Delegator[Delegator: dependency DAG, retries, timeout, trace]
  Delegator --> P[Student Profile Worker]
  Delegator --> T[Timetable Intelligence Worker]
  Delegator --> L[Location Intelligence Worker]
  Delegator --> D[Job Discovery Worker]
  Delegator --> A[Job Analysis Worker]
  Delegator --> M[Job Matching Worker]
  Delegator --> C[Commute Analysis Worker]
  Delegator --> S[Trust & Safety Worker]
  API --> DB[(SQLAlchemy: SQLite local / PostgreSQL hosted)]
  API --> Redis[(Redis shared rate limits in production)]
  MCP[Official Python MCP stdio server] --> Match[Deterministic matching/trust tools]
```

Coordinator owns the workflow. Delegator validates and schedules dependencies, runs independent tasks concurrently, retries within bounds and returns structured task/audit reports. Workers have separate responsibilities and structured outputs. Deterministic Python rules own time conflicts, availability, salary and compatibility constraints. External provider data remains unknown/unavailable when no permitted provider is configured.

## Workflow

1. Student request enters a role-protected FastAPI route.
2. Coordinator builds shared workflow input from the authenticated student's saved profile, timetable and unavailable periods plus available job records.
3. Delegator runs independent profile/timetable/location/discovery tasks concurrently, then runs analysis/trust/commute/matching according to dependencies.
4. Each task returns status, output/error, timing and retry metadata. Coordinator validates outputs and returns recommendations plus execution trace.
5. The API persists profiles, timetables, employer vacancies, saved jobs and applications through SQLAlchemy.

## Data model (core relationships)

```mermaid
erDiagram
  USER ||--o| STUDENT_PROFILE : owns
  USER ||--o| EMPLOYER_PROFILE : owns
  STUDENT_PROFILE ||--o{ TIMETABLE_ENTRY : has
  STUDENT_PROFILE ||--o{ UNAVAILABLE_PERIOD : marks
  EMPLOYER_PROFILE ||--o{ JOB : submits
  STUDENT_PROFILE ||--o{ SAVED_JOB : saves
  JOB ||--o{ SAVED_JOB : referenced_by
  STUDENT_PROFILE ||--o{ APPLICATION : submits
  JOB ||--o{ APPLICATION : receives
  USER ||--o{ AGENT_EXECUTION : traces
```

Account roles separate student and employer operations. Employer vacancy/applicant API queries scope data to the authenticated employer. A vacancy submitted by an employer is not independently verified by this system.

## MCP boundary

`backend/app/mcp_server.py` registers five official SDK tools: `check_shift_compatibility`, `evaluate_job_trust`, `analyse_job_details`, `estimate_commute_status`, and `list_tool_capabilities`. The MCP server uses stdio. It does not claim discovery or route-provider access.

## Security and deployment shape

Browser auth uses HttpOnly access and refresh cookies; unsafe cookie-auth requests require a matching CSRF cookie/header. Refresh tokens rotate; logout revokes session/account token version. CORS is explicit-origin and credentialed. Production uses TLS, Secure cookies, PostgreSQL and Redis-backed shared rate limits. Local development supports SQLite and process-local limits. `backend/render.yaml` and `frontend/vercel.json` describe deployment configuration only; hosting and live browser behavior remain unverified.

## Trade-offs

- Deterministic matching is explainable and testable; without configured feeds/geocoding/routing it returns limited vacancy data and unknown commute values.
- SQLite keeps local setup simple; PostgreSQL is intended for hosted staging/production, but this staging connection has not yet passed migration/integration verification.
- Stdio MCP is simple for local tool discovery/invocation; it is not a hosted remote MCP endpoint.
- Process-local development rate limits are convenient but do not coordinate instances; production requires Redis and fails startup without it.
- Cookie auth improves browser token isolation but requires correct same-site HTTPS origins, CORS credentials and CSRF handling.
