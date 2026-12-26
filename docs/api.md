# API notes

`GET /health`: liveness response.

`POST /api/match`: body contains `profile`, `jobs`, and optional `weights`. Weights must be nonnegative and sum to 1. Response includes a score, eligibility, blocking reasons, and explanation. Missing age when a listing has a minimum age blocks eligibility. Unverified listings are labeled as such and require human source review. This API currently has no auth or persistence and is not suitable for public production exposure.

## Authenticated Phase 2 routes

- `POST /api/auth/register`, `/login`, `/refresh`, `/logout`.
- `GET/PUT /api/profile` (student role; profile data is account-scoped).
- `GET/PUT /api/timetable`; PUT requires `confirmed: true` and replaces confirmed events. Availability is derived from the weekly gaps.
- `POST /api/timetable/upload` returns an unconfirmed extraction draft for PDF, image, CSV or spreadsheet uploads.
- `POST /api/jobs/{id}/save`, `GET /api/jobs/saved`, `POST /api/jobs/{id}/applications`, `GET /api/applications`.
- `POST /api/employer/jobs` (employer role).

All protected routes use `Authorization: Bearer <access_token>`. Upload extraction depends on PyMuPDF, pandas/openpyxl, Pillow and pytesseract; install the Tesseract executable separately for OCR.
