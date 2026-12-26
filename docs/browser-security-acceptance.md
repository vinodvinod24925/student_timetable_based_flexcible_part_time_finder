# Browser security acceptance procedure

**Status: NOT RUN.** This procedure requires deployed/staging HTTPS frontend and backend URLs, a test PostgreSQL database, and a test Redis endpoint. Do not use real student data or production accounts.

## Domain and cookie setup

Prefer same-site custom domains such as `https://app.studentflex.example` and `https://api.studentflex.example`. Set the backend `CORS_ORIGINS` to the exact frontend origin. Set `APP_ENV=production`, `AUTH_COOKIE_MODE=true`, `AUTH_COOKIE_SECURE=true`, `AUTH_COOKIE_SAMESITE=none`, and `NEXT_PUBLIC_AUTH_COOKIE_MODE=true`. Use HTTPS for both origins. Avoid separate hosting suffixes such as `vercel.app` and `onrender.com`; `SameSite=None; Secure` is required cross-site and browsers can still restrict third-party cookies.

## Test procedure

Use a clean browser profile. Record statuses and whether expected cookies exist, but do not copy token values or credentials into the report.

1. **Student registration and login:** create a synthetic student at `/register`, log in, and open the dashboard. Confirm `/api/auth/login` returns 200, the profile/dashboard calls return 200, and `sf_access`/`sf_refresh` are set with `HttpOnly; Secure; SameSite=None`. Confirm `sf_csrf` is readable and that access/refresh cookies are absent from `document.cookie`.
2. **Credentialed CORS:** in the browser Network panel verify frontend API requests include credentials and the backend responds with the exact approved `Access-Control-Allow-Origin` plus `Access-Control-Allow-Credentials: true`. Repeat from an unapproved origin and confirm the browser blocks access. Do not use `Access-Control-Allow-Origin: *`.
3. **CSRF:** send an authenticated state-changing request from the approved frontend origin without `X-CSRF-Token`; expect 403. Repeat with the CSRF header read from `sf_csrf`; expect the normal endpoint result. Try an unapproved `Origin`; expect rejection.
4. **Refresh rotation:** expire or revoke only the synthetic test access session, then trigger an authenticated API request. Confirm `/api/auth/refresh` succeeds, refresh and CSRF cookies rotate, and the retried request succeeds. Backend regression test separately verifies the old refresh token returns 401.
5. **Logout and revocation:** log out. Confirm `/api/auth/logout` returns 204 and all auth cookies are cleared. Then call the profile endpoint and refresh endpoint; expect 401. Backend regression test separately verifies old access-token revocation.
6. **Employer registration and login:** use a separate synthetic employer account at `/employer/register`, log in, and confirm the employer dashboard and profile API load with the same cookie properties.
7. **Employer ownership:** create a synthetic vacancy as employer A, create/track an application as a synthetic student, and verify employer A can list/view/update that application. Log in as employer B in a separate profile and verify employer B receives 404 for A's vacancy applicants and application details.
8. **Vacancy lifecycle:** edit the vacancy, close it, reopen it, and confirm the displayed status and active state match the API responses. Record the request status for each action.

## Evidence to save

Record the tested build commit, browser/version, frontend/API origins, UTC timestamp, request paths and status codes, cookie attributes (never values), CORS result, CSRF result, and masked synthetic account identifiers. Capture screenshots only with secrets, tokens, personal data, and cookie values excluded.
