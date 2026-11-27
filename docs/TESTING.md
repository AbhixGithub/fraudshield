# Testing and QA

The automated suite runs with `pytest` against an in-memory SQLite database and the **real exported
model pipeline**. Scoring, validation, persistence, serialisation and HTTP behaviour are exercised
end to end rather than mocked.

```powershell
python -m pytest -q
```

Expected on the shipped sample and artifacts:

```text
.....................................................                     [100%]
53 passed in ~21s
```

Counts vary slightly if you add tests or retrain. The suite is deterministic and does not touch
`instance/fraudshield.db`.

## Test layout

| File | Tests | Focus |
| --- | ---: | --- |
| `tests/test_auth.py` | 9 | Login page/CSRF issuance, CSRF rejection, registration validation, duplicate email, analyst creation and auto-login, password change, logout, protected API |
| `tests/test_transactions.py` | 12 | Fraud scoring and persistence, explanations, duplicate references, multi-field validation, future timestamps, filters/sorting/masking, CSV export, review workflow, 404/401, detail masking |
| `tests/test_alerts.py` | 4 | Acknowledge then resolve, status/severity filters, missing alert, auth requirement |
| `tests/test_profile.py` | 3 | Partial PATCH does not clobber other fields, validation, timezone persistence |
| `tests/test_currency.py` | 3 | Indian grouping, bad values, compact crore/lakh/thousand |
| `tests/test_pages_and_model.py` | 22 | Eight pages × login redirect and authenticated render, security headers, health, model metadata, analytics INR, JSON/HTML 404 |

The page matrix is parametrised: `/dashboard`, `/detect`, `/transactions`, `/monitoring`, `/alerts`,
`/analytics`, `/model-performance` and `/settings` are each checked twice, once unauthenticated
(redirect) and once as an analyst (page marker).

## Fixtures

`tests/conftest.py` provides:

| Fixture/helper | Purpose |
| --- | --- |
| `app` | `create_app("testing")`, then `drop_all()` / `create_all()`; drops tables again after the test |
| `client` | Flask test client bound to `app` |
| `analyst`, `admin` | Users created with unique emails and password `StrongPass!123` |
| `auth_client` | Client plus a signed-in analyst and its CSRF token |
| `get_csrf(client)` | Loads `/login` and reads `session["_csrf_token"]` |
| `login(client, email, password)` | Posts credentials with CSRF and returns the rotated token |
| `transaction_payload(**overrides)` | A deliberately inconsistent PaySim-style fraud payload |
| `create_fraud(client, token, **overrides)` | Posts the payload and asserts `201`, returning `data` |

Design notes:

- The database is recreated for every test, so ordering and shared state cannot mask failures.
- The model service is a process-wide singleton. It loads `ml/artifacts/model.joblib` once; tests
  assert on contract and consistency, not on memorised probabilities, because retraining can shift
  scores.
- Tests use real CSRF validation in the Flask hook. Only Werkzeug's form CSRF flag is disabled;
  the app's own token check remains active.
- Transaction tests assert on labels, presence of explanations, alert linkage, masking and status
  transitions rather than exact probability values.
- Account numbers are checked in raw form via `app.app_context()` to prove masking happens at
  serialisation, not by losing the stored value.

## What the tests cover

### Authentication and session

- `/login` renders and sets a CSRF token in the session.
- A `POST` without `X-CSRF-Token` returns `403 csrf_failed`.
- Registration rejects short names, bad emails, weak passwords and mismatched confirmation with
  field-level messages.
- Registration creates an `analyst`, hashes the password, signs the user in and rotates CSRF.
- Duplicate emails return `409 email_exists`.
- Bad passwords return `401`; successful login rotates the token and clears failures.
- Password change requires the current password, enforces strength and prevents reuse.
- Logout clears the session; protected APIs return JSON `401`.

### Transactions and scoring

- The fraud-shaped payload persists a transaction, prediction and alert in one commit.
- A clean `PAYMENT` scores as genuine, stores no explanations and raises no alert.
- The prediction has the expected model name/version, threshold, probability, risk score, rule flags
  and reasons.
- Balance-reconciliation explanations correctly say “reconcile exactly” for a zero gap and contain
  no `gap ₹0.00` artefact.
- The alert's “Primary signal” matches the highest-weight rule (account drained), not list order.
- Duplicate references return `409`; the unique index is also exercised.
- Invalid payloads return every field error at once.
- Future timestamps and values with more than two decimals are rejected.
- Filters (`status`, `type`, `review_status`, dates, amounts, `risk_min`, search, sort) and
  pagination return the expected rows.
- Every serialised account number is masked; raw values remain only in the database.
- CSV export uses the `Amount (INR)` header, is masked and has the documented columns.
- Reviewing as `confirmed_fraud` resolves the alert, stores reviewer/time/note and is reflected in
  filters and analytics.
- Reviewing with an unknown status returns `422`.
- Missing transactions return `404`; anonymous API calls return `401`.

### Alerts

- Open → acknowledged → resolved records the right timestamps and user.
- Resolving an already-resolved alert returns `409 already_resolved`.
- Status and severity filters return only matching rows.
- Missing alerts return `404`; anonymous list calls return `401`.

### Profile and settings

- A partial `PATCH /api/me` with only preferences keeps the existing name, and vice versa.
- Name length, threshold range and timezone persistence are validated.
- Audit entries are written for profile changes.

### Pages, model and presentation

- All eight authenticated pages redirect anonymous visitors to `/login` and render for an analyst.
- Security headers are present on `/login`.
- `/api/health` reports database and model healthy.
- `/api/model/performance` exposes `model_key`, split counts, confusion matrix, plot URLs and
  evaluation history.
- `/api/analytics` reports `currency: "INR"` and all trend collections.
- API 404s are JSON; page 404s are HTML.
- INR formatters produce Indian digit grouping and compact units, and handle `None`/invalid values.

## Running subsets

```powershell
python -m pytest tests\test_transactions.py -q
python -m pytest -q -k "csrf or password"
python -m pytest -q --maxfail=1
python -m pytest -vv
```

Useful markers are not defined yet; `-k` name filtering is sufficient. To see the page matrix names:

```powershell
python -m pytest --collect-only -q
```

## Manual QA checklist

The automated suite does not drive a browser. Before calling a release done, run the app and check:

### Auth

- [ ] Register a new account; it lands on the dashboard signed in.
- [ ] Sign out; `/dashboard` redirects to `/login?next=/dashboard`.
- [ ] Sign in with the demo admin; the sidebar name and avatar update.
- [ ] Change the password from **Settings**, sign out, and sign back in with the new password.
- [ ] Submit a form with the CSRF meta tag removed or stale; the UI shows a session-expired message.

### Dashboard

- [ ] KPIs, charts, recent transactions and alert preview render with INR values.
- [ ] The demo banner states that metrics are fraud-enriched and not production fraud rates.
- [ ] The model card shows version, threshold and test metrics.

### Detect

- [ ] Submit the fraud-shaped payload; the result shows predicted fraud, probability, threshold,
  risk score, rule flags, explanations and the review disclaimer.
- [ ] Submit a clean payment; the result shows genuine and no fraud alert.
- [ ] Leave required fields blank; inline field errors appear.
- [ ] Enter balances with more than two decimals; validation rejects them.

### Transactions

- [ ] Search, filter by status/type/date/amount/risk, sort and paginate.
- [ ] Open the drawer; accounts are masked and the prediction/alert details are visible.
- [ ] Confirm fraud; the row and linked alert update without a page reload.
- [ ] Export CSV; it opens in Excel, uses `Amount (INR)`, and contains masked accounts.

### Alerts

- [ ] Open/acknowledged/resolved tabs and severity filters return the right counts.
- [ ] Acknowledge an open alert; it moves to the acknowledged tab.
- [ ] Resolve it; it moves to resolved and repeat resolution is prevented.
- [ ] Reviewing a transaction from the drawer resolves its alert.

### Monitoring

- [ ] The feed polls and prepends new rows; the pause button stops polling.
- [ ] “Replay PaySim” inserts a row, shows it in the feed, and updates KPIs.
- [ ] Fraud-only filtering works; the tab-hidden state pauses polling.

### Analytics

- [ ] 7/30/90-day switches redraw charts and KPIs.
- [ ] Hover tooltips show INR amounts, not dollars.
- [ ] Type, risk and monthly charts have sensible labels and no overflow.

### Model performance

- [ ] All six plots load with the version cache-buster.
- [ ] Comparison table, confusion matrices, threshold and feature importance match the metadata.
- [ ] Evaluation history shows six records after seeding.

### Settings

- [ ] Name, email-alert toggle, threshold and timezone save independently.
- [ ] Invalid threshold (outside 0–1) shows a field error.
- [ ] Password section rejects a wrong current password and a reused password.

### Responsive and accessibility

- [ ] At ≤992 px the sidebar becomes an off-canvas drawer; the overlay closes it.
- [ ] Tables remain usable on narrow screens without page-wide horizontal scroll.
- [ ] Focus outlines are visible; icon-only buttons have `aria-label`s.
- [ ] No console errors; no mixed content; no external CDN requests.

## Troubleshooting

### `ModuleNotFoundError` when running pytest

Run from the `fraudshield` directory so `app.py`, `tests/` and `ml/` are importable. Activate the
virtual environment first:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -q
```

### Tests fail with `ModelNotReady` / `503`

The suite needs `ml/artifacts/model.joblib` and `metadata.json`. Check they exist and are readable:

```powershell
Get-ChildItem ml\artifacts
python -m ml.train --quick   # only to confirm training works; do not deploy the quick model
```

### `sqlite3.OperationalError: database is locked`

Tests use in-memory SQLite and should not touch the dev database. A lock usually means a separate
process (the dev server, a Python shell or a DB browser) holds `instance/fraudshield.db`. Stop it,
or run tests alone. Do not point `DATABASE_URL` at the dev file while testing.

### A score changed after retraining

Tests avoid exact probabilities for this reason. If a test fails after retraining, check whether it
asserts on a hard-coded score or rank. Prefer label/consistency assertions. Re-seed or run
`flask sync-model-records` so the UI history matches the new artifact.

### CSRF failures in manual API calls

Read the token **after** login. The login response rotates it. A token copied from the pre-login
page is invalid. Use `GET /api/auth/me` with the session cookie to fetch the current token.

### Timestamps look shifted

SQLite stores naive UTC timestamps; the browser formats them in local time. The transaction input
accepts timezone offsets and normalises to UTC. Compare values in UTC when debugging.

### Port 5000 already in use

```powershell
Get-NetTCPConnection -LocalPort 5000 -State Listen |
  Select-Object OwningProcess
Stop-Process -Id <pid> -Force
```

Or run on another port: `python -m flask --app app run --port 5001`.

### Browser QA after a failed half-run

A failed QA run can leave extra users or replay transactions. They are real database rows, not test
fixtures. Log out first, then remove them deliberately (or reseed) — do not assume `pytest` cleaned
them up. `seed_demo(reset=True)` replaces the demo dataset but preserves non-demo accounts you may
want to keep.

## Adding tests

Follow the existing patterns:

1. Use `client` + `analyst`/`auth_client`; never create a second Flask app inside a test.
2. Use `transaction_payload()` for scoring tests, and override only the field under test.
3. Assert on envelope shape (`ok`, `data`, `meta`, `error.code`), not raw response text.
4. For CSRF tests, fetch a fresh token with `get_csrf` or `login`.
5. For database assertions, use `with app.app_context():` and query through SQLAlchemy.
6. Keep tests independent: no ordering assumptions and no reliance on seeded demo rows.
