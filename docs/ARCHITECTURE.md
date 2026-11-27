# Architecture

FraudShield is a server-rendered Flask application with a JSON API and a small vanilla-JavaScript
frontend. It is intentionally simple to run locally: one Python process, one SQLite file and one
exported model artifact. The design still separates concerns so the scoring path, persistence,
presentation and model evaluation can be tested and replaced independently.

## Goals

- Score a payment in real time with a model trained offline
- Persist every prediction and provide a human review workflow
- Keep training and inference feature engineering identical
- Explain model outputs without pretending they are causal
- Make the demo dataset and its limitations obvious
- Provide a responsive analyst UI with no external CDN dependency

## High-level view

```mermaid
flowchart LR
    subgraph Browser
        UI[Jinja pages + vanilla JS]
        Charts[Chart.js]
    end

    subgraph Flask
        Pages[Page routes]
        API[JSON API]
        Auth[Auth + CSRF + sessions]
        Services[Service layer]
        ML[MLService singleton]
        ORM[SQLAlchemy models]
    end

    subgraph Storage
        DB[(SQLite)]
        Artifact[model.joblib + metadata.json]
        Sample[PaySim sample]
        Plots[Evaluation plots]
    end

    UI --> Pages
    UI --> API
    UI --> Charts
    API --> Auth
    API --> Services
    Services --> ML
    Services --> ORM
    ML --> Artifact
    ORM --> DB
    Pages --> ORM
    API --> Plots
    Services --> Sample
```

## Request lifecycle

### Page request

1. Flask resolves a page route in `routes/pages.py`.
2. `flask_login.login_required` redirects unauthenticated users to `/login?next=…`.
3. Jinja renders a page shell from `templates/` with the current user, CSRF token and navigation.
4. The page controller in `static/js/` calls JSON endpoints and renders data client-side.
5. `after_request` adds security headers and disables caching for API/auth responses.

### API request

1. `before_request` checks the CSRF token for `POST`, `PUT`, `PATCH` and `DELETE`.
2. The route decorator checks authentication and returns a JSON 401 if needed.
3. The route validates query/body input and calls a service.
4. The service uses SQLAlchemy models and/or the ML service.
5. The route returns the standard envelope:
   - success: `{ "ok": true, "data": …, "meta": … }`
   - failure: `{ "ok": false, "error": { "code", "message", "fields"? } }`
6. `after_request` adds CSP, `X-Frame-Options`, `nosniff`, referrer policy, permissions policy and
   `Cache-Control: no-store` for API/auth responses.

## Components

### Application factory — `app.py`

- Loads configuration from `config.py` / `.env`
- Initialises SQLAlchemy and Flask-Login
- Creates the process-wide `MLService` singleton
- Registers the `auth`, `api` and `pages` blueprints
- Installs global CSRF enforcement and security headers
- Injects template helpers (`money`, `compact_money`, `pct`, `dt`) and demo credentials
- Registers JSON/HTML error handlers
- Exposes CLI commands: `init-db`, `seed-demo`, `create-admin`, `sync-model-records`
- Calls `db.create_all()` at startup (no migration framework in this demo)

### Authentication — `routes/auth.py`, `routes/helpers.py`

- Passwords hashed with `werkzeug.security.generate_password_hash` using **scrypt**
- Session-based login via Flask-Login; no JWT
- CSRF token stored in the signed session, compared with `hmac.compare_digest`
- CSRF token rotated on login and registration
- Failed-login counters and temporary lockout; in-process rate-limit map keyed by IP + email
- Registration creates an `analyst` account and signs the user in
- `GET /api/auth/me` returns the user and current CSRF token

### Scoring — `services/transactions.py`

`create_transaction` is the core write path:

1. `validate_transaction` normalises and validates the payload, accumulating field errors.
2. `payload_to_raw_frame` maps API fields onto the PaySim raw schema.
3. `build_features` computes the 18 model features.
4. `MLService.predict_one` returns probability, threshold, label, latency and model version.
5. `transaction_history` computes 10-minute sender velocity, repeated amount and new-device signals.
6. `evaluate_rules` produces deterministic rule flags.
7. `composite_risk` blends model probability (80%) and rule score (20%).
8. `MLService.explain` produces occlusion explanations for fraud predictions.
9. The transaction, prediction and optional alert are added and committed.
10. An audit row records the scoring event.

Duplicate references are rejected before scoring and also protected by a unique index. An
`IntegrityError` rolls back and returns a validation error.

### Rules — `services/rules.py`

Rules are signals, not verdicts. They never change the model label. Weights are summed and capped at
100, then scaled into the 20% rule component of the risk score. Severity thresholds:

- `critical`: risk ≥ 0.90
- `high`: risk ≥ 0.70
- `medium`: otherwise

### ML service — `services/ml_service.py`

- `MLService.instance(...)` returns a process-wide singleton.
- `load()` is protected by a lock and lazily loads `model.joblib` and `metadata.json`.
- `predict_frame` calls `pipeline.predict_proba(features[MODEL_FEATURES])`.
- `predict_one` applies the exported threshold.
- `explain` performs occlusion against the training baseline.
- `info` shapes metadata for the model-performance page.

The service never trains models and never writes to the database.

### Analytics — `services/analytics.py`

SQLAlchemy aggregate queries produce:

- Summary KPIs (counts, fraud rate, value, open alerts, average risk, 24-hour and 7-day windows)
- Daily trends for 7/30/90 days
- Monthly trends for 12 months
- Type, risk-band and review-state distributions
- Recent transactions and open alerts

Amounts are returned as numeric values with `currency: "INR"`. The browser formats them with
`Intl.NumberFormat("en-IN")` and compact crore/lakh units.

### Demo data — `services/demo.py`

- `ensure_users` creates the configured demo admin/analyst if missing
- `seed_demo` selects 1,200 holdout rows (30 fraud, 1,170 genuine) and scores them in bulk
- Demo rows carry `is_demo=True`, `dataset_step` and `actual_label`
- Demo reviews use PaySim ground truth and are labelled as demo-only
- `replay_transaction` inserts one random holdout row through the normal scoring path
- `_import_model_evaluations` imports the six-model comparison into `model_evaluations`

### Frontend

- `templates/base.html` is the authenticated shell: sidebar, topbar, user menu, toast/confirm
  containers and shared scripts.
- `templates/auth_base.html` is the split-screen authentication shell.
- `static/js/app.js` is the shared runtime: API wrapper with CSRF, money/number/date formatters,
  badges, toasts, confirm dialog, transaction drawer, alert badge and sidebar behaviour.
- One controller per page: `dashboard.js`, `detect.js`, `transactions.js`, `monitoring.js`,
  `alerts.js`, `analytics.js`, `model.js`, `settings.js`, `auth.js`.
- Bootstrap 5.3.3, Bootstrap Icons and Chart.js 4.4.4 are vendored under `static/vendor/`.
- Charts are created from API payloads and destroyed/recreated when filters change.
- The UI is responsive at 1280, 1100, 992, 768 and 480 px breakpoints; below 992 px the sidebar
  becomes an off-canvas drawer with an overlay.

## Data model

```mermaid
erDiagram
    USERS ||--o{ TRANSACTIONS : creates
    USERS ||--o{ AUDIT_LOGS : writes
    TRANSACTIONS ||--|| FRAUD_PREDICTIONS : has
    TRANSACTIONS ||--o| FRAUD_ALERTS : raises
    USERS ||--o{ FRAUD_ALERTS : acknowledges
    USERS ||--o{ TRANSACTIONS : reviews

    USERS {
        int id PK
        string name
        string email UK
        string password_hash
        string role
        bool is_active_flag
        bool email_alerts
        float alert_threshold
        string timezone
        datetime last_login_at
        int failed_login_count
        datetime locked_until
    }

    TRANSACTIONS {
        int id PK
        string txn_ref UK
        int user_id FK
        string txn_type
        numeric amount
        string sender_name
        string sender_account
        string receiver_name
        string receiver_account
        numeric sender_balance_before
        numeric sender_balance_after
        numeric receiver_balance_before
        numeric receiver_balance_after
        string device
        string location
        datetime occurred_at
        bool is_demo
        int dataset_step
        int actual_label
        string review_status
        text review_note
        int reviewed_by FK
        datetime reviewed_at
    }

    FRAUD_PREDICTIONS {
        int id PK
        int transaction_id FK
        float fraud_probability
        float risk_score
        float threshold
        string label
        string model_name
        string model_version
        json reasons
        json rule_flags
        float latency_ms
    }

    FRAUD_ALERTS {
        int id PK
        int transaction_id FK
        string severity
        string title
        text message
        string status
        datetime acknowledged_at
        int acknowledged_by FK
        datetime resolved_at
    }

    MODEL_EVALUATIONS {
        int id PK
        string model_name
        string version
        datetime trained_at
        int dataset_rows
        int fraud_rows
        bool is_active
        json metrics
        json params
        text notes
    }

    AUDIT_LOGS {
        int id PK
        int user_id FK
        string action
        string entity_type
        int entity_id
        json details
        string ip_address
        datetime created_at
    }
```

### Model notes

- `Transaction.prediction` and `Transaction.alert` are one-to-one with cascade delete.
- `Transaction.to_dict()` masks account numbers at serialization time; raw values remain in SQLite
  for scoring and audit.
- `actual_label` is PaySim ground truth for demo rows and is never used as a model feature.
- `review_status` is `unreviewed`, `confirmed_fraud` or `cleared`.
- `AuditLog` is append-only from the application's perspective.

## Scoring sequence

```mermaid
sequenceDiagram
    participant A as Analyst browser
    participant F as Flask API
    participant V as Validator
    participant M as MLService
    participant R as Rules
    participant D as SQLite

    A->>F: POST /api/transactions + CSRF
    F->>V: validate payload
    V-->>F: cleaned fields or field errors
    F->>M: build features + predict
    M-->>F: probability, threshold, label, latency
    F->>R: evaluate rules + history
    R-->>F: flags, risk score, severity
    F->>M: explain (fraud only)
    M-->>F: top feature impacts
    F->>D: transaction + prediction + alert
    F->>D: audit log
    F-->>A: 201 envelope + disclaimer
```

## Design decisions

| Decision | Rationale |
| --- | --- |
| One feature implementation for training and serving | Prevents training/serving skew and keeps the notebook honest. |
| Validation-selected F2 threshold | Missing fraud is more expensive than reviewing a false positive in this demo. |
| Model label + separate risk score | Keeps the statistical decision transparent while letting rules prioritise the queue. |
| Rules never override the model | Avoids hidden deterministic verdicts and keeps evaluation attributable. |
| Occlusion explanations | Model-agnostic, fast enough for request-time use, no extra dependency. |
| Account masking at serialization | Protects sensitive identifiers in every API and CSV path with one implementation. |
| Global CSRF hook | New state-changing routes are protected by default rather than opt-in. |
| Demo data flags | Distinguishes synthetic replay rows and PaySim ground truth from real analyst decisions. |
| Server-rendered shells + JSON API | Simple deployment, fast first paint, easy to test with Flask's test client. |
| SQLite default | Zero-setup local demo; the SQLAlchemy layer allows another database. |
| Vendored frontend assets | No CDN dependency; works offline and satisfies the strict CSP. |

## Error handling

- Validation errors return 422 with a `fields` map.
- Duplicate references return 409.
- Missing resources return 404.
- Unauthenticated API calls return 401; page requests redirect to login.
- CSRF failures return 403 with `csrf_failed`.
- Missing model artifacts return 503 with `model_unavailable`.
- Unexpected scoring errors return 500 and are logged.
- The 500 handler rolls back the SQLAlchemy session.
- JSON requests always receive JSON errors; page requests receive the HTML error page.

## Concurrency and performance

- The Flask development server is single-process; the ML singleton loads once and is reused.
- `MLService.load` uses a lock; prediction itself is read-only and thread-safe for the exported
  pipeline.
- SQLite serialises writes. This is fine for a demo but not for high-concurrency production use.
- Scoring latency is recorded per prediction and shown in the UI. On the demo machine, XGBoost
  inference is typically a few milliseconds; occlusion explanations add several re-scores.
- The live feed polls every 5 seconds and pauses when the tab is hidden.
- CSV export is capped at 5,000 rows; API pagination is capped at 100 rows per page.
- Demo seeding scores 1,200 rows synchronously and may take a few seconds.

## Scaling path

If this were taken beyond a demo:

1. Move to PostgreSQL/MySQL with migrations (Alembic).
2. Put scoring behind a dedicated inference service or batch endpoint.
3. Replace in-process rate limiting with Redis.
4. Add a queue/stream for live transactions instead of polling.
5. Store model artifacts in a registry with versioned rollout and rollback.
6. Add drift, calibration and fairness monitoring.
7. Add role-based authorisation and SSO/MFA.
8. Encrypt sensitive fields at rest and redact logs.
9. Add observability: structured logs, metrics, traces and alerting.
10. Revalidate the model on recent real data and set thresholds from business costs.

## File map

```text
app.py                  application factory, security, CLI
config.py               configuration classes
extensions.py           db, login_manager
models.py               ORM models and serializers
routes/
  auth.py               authentication endpoints
  api.py                JSON API
  pages.py              page shells
  helpers.py            envelope, auth decorators, CSRF, audit
services/
  ml_service.py         model loading, prediction, explanations
  transactions.py       validation, scoring, persistence, review
  rules.py              deterministic signals and risk
  analytics.py          dashboard/analytics queries
  demo.py               PaySim seeding and replay
  currency.py           INR formatting
ml/
  features.py           shared feature engineering
  prepare_data.py       reproducible sampling
  train.py              tuning, comparison, evaluation, export
  artifacts/            model.joblib, metadata.json, tuning.json
data/                   curated sample and dataset metadata
static/                 CSS, JS, vendored libraries, plots
templates/              Jinja shells
tests/                  pytest suite
docs/                   dataset, model card, architecture, API, security, testing
notebooks/              model walkthrough
```
