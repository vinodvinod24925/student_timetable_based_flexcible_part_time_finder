# Architecture and implementation plan

## Current slice
FastAPI exposes validated profile/job schemas and a deterministic match endpoint. Orchestration is intentionally plain Python until CWD is defined. Scheduling is deterministic and conservative: an offline shift needs an explicit available interval and is rejected on any class/unavailable overlap. Listing provenance and verification status travel with every job.

## Target modules
- Profile/timetable: private account-owned data, manual corrections, validated document import.
- Discovery connectors: permitted official APIs, employer-submitted vacancies, and source registry with refresh and terms metadata.
- Agents: profile, timetable, location, discovery, analysis, matching, commute, trust; orchestrator passes typed state.
- MCP: separate authenticated, permission-scoped tools for student, timetable, location, job, matching, application domains. MCP is a tool boundary, not peer-to-peer orchestration.
- Storage: PostgreSQL/PostGIS, migrations, ownership constraints and audit records.

## Workflow
```mermaid
flowchart LR
Student --> Profile --> Timetable --> Orchestrator
Orchestrator --> Discovery --> Analysis --> Trust
Orchestrator --> Commute
Timetable --> Matching
Analysis --> Matching
Trust --> Matching
Commute --> Matching
Matching --> Student
```

## Delivery sequence
1. Confirm CWD meaning and provider credentials/terms.
2. Add database, migrations, account security, ownership checks.
3. Add timetable editor/import and manual correction.
4. Integrate permitted job sources and employer vacancy portal.
5. Add routing, matching explanations, agent orchestration and MCP tools.
6. Add responsive frontend and application tracking.
7. Add tests, CI, security review, then deploy with configured credentials and verify live endpoints.
## CWD task graph

```mermaid
flowchart TD
Coordinator --> Delegator
Delegator --> Profile
Delegator --> Timetable
Delegator --> Location
Delegator --> Discovery
Discovery --> Analysis
Discovery --> Commute
Timetable --> Commute
Analysis --> Trust
Profile --> Matching
Timetable --> Matching
Commute --> Matching
Trust --> Matching
Matching --> Coordinator
```

Tasks use `TaskMessage`: workflow/task/agent IDs, type, status, validated dictionary input/output, structured error, attempt limits, timestamps and duration. The delegator schedules ready tasks concurrently, waits at dependency boundaries, retries within a fixed bound, skips dependents after failure and returns a full trace. The coordinator assembles only outputs actually returned by workers. No LLM is allowed to report fabricated execution or listings.

## Phase 2 persistence and student journey

SQLAlchemy models cover users, student profiles, colleges, skills, timetables/events, availability, preferences, employers/businesses/jobs/shifts, saved jobs, applications, notifications and agent execution records. A configurable SQLAlchemy URL supports local SQLite and PostgreSQL. Alembic owns schema migration. Auth uses Argon2 password hashes and signed access/refresh JWTs. Student routes scope reads/writes through the authenticated user and profile ID. Timetable uploads extract drafts only; an explicit confirmed PUT persists class events and derives the weekly free intervals. The student Next.js app uses live API calls for account, profile, timetable, saved-job and application pages; no vacancy feed is configured.
