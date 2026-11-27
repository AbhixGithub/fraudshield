# Security

FraudShield is a local demonstration application, not a hardened production fraud platform. This
document describes what is implemented, what is deliberately out of scope, and what must change
before any real deployment.

> The demo stores synthetic PaySim data and demo accounts in a local SQLite file. Do not load real
> customer or payment data into this project without completing the hardening checklist below.

## Threat model

| Asset | Threat | Current mitigation |
| --- | --- | --- |
| User password | Credential theft from a database leak | scrypt hashing via `werkzeug.security`; passwords never logged or returned |
| Session | Session hijacking, fixation, CSRF | HttpOnly/SameSite cookies, token rotation on login, global CSRF check |
| Login endpoint | Password guessing, credential stuffing | Per IP+email window (5 failures / 15 min), temporary account lockout |
| Transaction data | Unauthorised access, identifier leakage | Login required on every API/page; account numbers masked in serialisation and CSV |
| API writes | Cross-site request forgery | `X-CSRF-Token` required on all POST/PUT/PATCH/DELETE |
| Database | SQL injection | SQLAlchemy parameterised queries and ORM filters; no string-built SQL with user input |
| Browser | XSS, clickjacking, MIME sniffing | Strict CSP (no inline scripts), `X-Frame-Options: DENY`, `nosniff`, referrer policy |
| Request body | Memory exhaustion | 2 MB `MAX_CONTENT_LENGTH` |
| Audit trail | Repudiation | `audit_logs` for login, registration, scoring, review, alert and profile actions |
| Model artifact | Silent corruption or replacement | Load failures surface as `503 model_unavailable`; version and threshold stored with every prediction |
| Demo exposure | Demo credentials being mistaken for production | Credentials documented as demo-only; production refuses the default `SECRET_KEY` |

Out of scope: a determined attacker with local filesystem access, a compromised host, malicious
dependencies, or a real production traffic volume. Those require infrastructure controls beyond
this codebase.

## Implemented controls

### Authentication

- Passwords hashed with **scrypt** (`generate_password_hash`, Werkzeug default parameters).
- Password policy: at least 10 characters with uppercase, lowercase, digit and symbol.
- Login accepts email case-insensitively; responses do not reveal whether an email exists.
- Unknown-email logins still perform a dummy scrypt hash check to reduce timing differences.
- Failed logins increment a per-user counter; reaching the configured limit sets `locked_until`.
- A separate in-process sliding window limits attempts per `remote_addr|email`.
- `login_user(..., fresh=True)` and `session.permanent = True`; session lifetime is 8 hours.
- The CSRF token is regenerated on login and registration (session-fixation defence).
- Logout clears the session, not just the Flask-Login user id.

### Authorisation

- Every page except login/register redirects unauthenticated visitors to `/login?next=…`.
- Every data API requires a session; unauthenticated API calls receive JSON `401`.
- Transaction review, alert actions and profile updates always use `current_user`.
- An `admin_required` decorator exists, but **role-specific authorisation is not currently
  enforced** on any endpoint. The `admin`/`analyst` field is informational in this demo.

### CSRF

- A `before_request` hook rejects any state-changing request without a matching token.
- The token lives in the signed session and is compared with `hmac.compare_digest`.
- Tokens are accepted from `X-CSRF-Token` or a `csrf_token` form field.
- Every fetch wrapper in `static/js/app.js` adds the header automatically.
- Static files are exempt. There are no other exemptions.
- The token is exposed in a `<meta>` tag on authenticated pages and through `GET /api/auth/me`.

### Input and output

- Server-side validation for registration, password change, profile, transactions and filters.
- Transaction references are restricted to 6–64 safe characters and are unique at the database level.
- Account identifiers are restricted to a conservative character set.
- Amounts and balances must be finite, non-negative (amount positive), ≤ 1e12 and at most two
  decimal places.
- Transaction timestamps reject values more than 5 minutes in the future or 365 days in the past.
- Pagination and demo replay counts are clamped.
- CSV export is capped at 5,000 rows and escapes fields through Python's `csv` module.
- Account numbers are masked in `Transaction.to_dict()` and the CSV exporter. Raw values remain in
  SQLite for scoring and audit.
- JSON error handlers never include stack traces, SQL or file paths.

### Browser hardening

Set on every response:

```text
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob:; font-src 'self'; connect-src 'self';
  frame-ancestors 'none'; base-uri 'self'; form-action 'self'
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: geolocation=(), microphone=(), camera=()
```

- All JavaScript, CSS, fonts and charts are vendored locally; no CDN scripts are allowed by the CSP.
- API responses and auth pages use `Cache-Control: no-store`.
- `Strict-Transport-Security` is added when `SESSION_COOKIE_SECURE=true`.
- Jinja autoescaping is on. The frontend builds DOM nodes with `textContent`/safe helpers rather
  than injecting untrusted HTML.

### Sessions and configuration

- `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE="Lax"`, optional `Secure`.
- `MAX_CONTENT_LENGTH=2 MB`.
- `ProductionConfig` raises at startup if `SECRET_KEY` is missing or equals `dev-only-change-me`.
- Demo users are created only by the `seed-demo` CLI command, never by a public endpoint.
- SQLite file and model artifacts are local files; protect them with OS permissions.

### Audit logging

`audit_logs` records:

- `auth.register`, `auth.login`, `auth.logout`, `auth.password_changed`
- `transaction.scored`, `transaction.confirmed_fraud`, `transaction.cleared`
- `alert.acknowledged`, `alert.resolved`
- `profile.updated`

Each row stores the user, action, entity, JSON details, IP address and UTC timestamp. The
application only inserts and reads audit rows; there is no edit or delete UI. Note that a database
administrator can still modify the table, and no cryptographic tamper-evidence is provided.

## Known gaps and risks

| Gap | Impact | Recommendation |
| --- | --- | --- |
| No role enforcement | Any signed-in user can review transactions or resolve alerts | Apply `admin_required` selectively and add ownership/queue rules |
| No MFA | Account takeover with a stolen password | Add TOTP/WebAuthn for analyst and admin accounts |
| No email verification or password reset | Self-service account recovery is absent | Add signed, expiring tokens and an email provider |
| In-process rate limiting | Resets on restart and is per process | Move to Redis or the reverse proxy |
| SQLite | Single-writer, no encryption at rest, easy to copy | PostgreSQL with encryption, backups and access control |
| No field-level encryption | Raw account numbers are stored in plaintext in SQLite | Encrypt/tokenise identifiers and minimise retention |
| No CSRF token binding to session id | Standard synchroniser-token model; adequate here | Keep, or adopt double-submit + origin checks |
| No content-security nonces | Inline styles are allowed via `unsafe-inline` | Move styles to files and drop `unsafe-inline` |
| No dependency/vulnerability scanning | Supply-chain risk | Pin hashes, run `pip-audit`, enable Dependabot |
| Flask development server | Not designed for hostile traffic | Serve with Waitress/gunicorn behind HTTPS |
| No structured security monitoring | Intrusions may go unnoticed | Ship audit/auth logs to a SIEM and alert on failures |
| Model artefacts not signed | Artifact substitution possible with filesystem access | Sign artifacts and verify at load time |
| Demo credentials in docs | Publicly known passwords | Never seed demo accounts in a real environment |
| No data-retention policy | Data accumulates indefinitely | Define retention and deletion jobs |

Additional considerations:

- **PII.** PaySim is synthetic, but the schema accepts names, account identifiers, locations and
  devices. A real deployment needs a data-protection review, retention limits and subject-access
  handling.
- **Adverse actions.** Model output is a signal, not a verdict. Do not block payments or deny service
  based solely on this system. Add human review, appeal paths and model-risk governance.
- **Logging.** The app does not log request bodies or passwords. Reverse proxies must be configured
  not to log sensitive query strings or headers.
- **CSRF and CORS.** No CORS headers are emitted, so browsers cannot read API responses
  cross-origin. Do not add wildcard CORS.
- **Error leakage.** `DEBUG=True` in development exposes the Werkzeug debugger. Never run
  development mode on a reachable interface.

## Deployment checklist

Before exposing the app beyond localhost:

1. Set a strong random `SECRET_KEY` (48+ bytes) in `.env`; keep it out of source control.
2. Set `FLASK_ENV=production` and `SESSION_COOKIE_SECURE=true`.
3. Terminate TLS at a reverse proxy and redirect HTTP to HTTPS.
4. Run under a production WSGI server (Waitress on Windows, gunicorn/uWSGI on Linux), not
   `flask run`.
5. Replace SQLite with PostgreSQL or MySQL; add Alembic migrations and least-privilege credentials.
6. Disable or delete the demo accounts and demo data; never seed them in production.
7. Enforce roles on review, alert and administrative actions; add MFA for privileged users.
8. Move rate limiting to Redis or the proxy and add a WAF/bot filter.
9. Encrypt the database and backups; tokenise or encrypt account identifiers.
10. Set up centralised logs, metrics, uptime checks and alerts for `429`, `403 csrf_failed`, `500`
    and model `503` responses.
11. Pin and audit dependencies; rebuild images regularly.
12. Define data retention, deletion and incident-response procedures.
13. Re-validate the model on recent real data, set a cost-based threshold, and add drift and
    fairness monitoring before any production decision.
14. Add a privacy notice, terms of use and an appeal path for affected customers.

## Reporting a vulnerability

This is a coursework/demo project with no security response team. If you adapt it, add a
`SECURITY.md` contact, a private disclosure channel and a target response time before deploying it.
Do not open a public issue containing exploit details or real customer data.
