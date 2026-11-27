# Project structure — end to end

This is the detailed map of FraudShield: every meaningful directory, how a browser request travels
through Flask, and how the offline training pipeline connects to the live scoring service.

For design rationale and trade-offs see [ARCHITECTURE.md](ARCHITECTURE.md). For endpoint payloads see
[API.md](API.md). This page is the structural reference.

---

## 1. Runtime at a glance

| Piece | Choice |
| --- | --- |
| Web framework | Flask 3 application factory + blueprints |
| Database | SQLite via Flask-SQLAlchemy (`instance/fraudshield.db`) |
| Auth | Flask-Login, scrypt password hashes, CSRF token per session |
| Model | XGBoost pipeline exported with joblib |
| Explainability | Model-agnostic occlusion against a training baseline |
| Frontend | Jinja templates, vanilla JS, vendored Bootstrap 5, Chart.js, Bootstrap Icons |
| Tests | pytest against in-memory SQLite + the real exported model |
| Training | Offline scripts in `ml/`, never executed inside a web request |

```text
                         ┌──────────────────────────────────────────────┐
                         │                Browser                       │
                         │  Jinja HTML + app.js + page-specific JS      │
                         └───────────────┬──────────────────────────────┘
                                         │ HTML / fetch(JSON)
                                         v
┌────────────────────────────────────────────────────────────────────────────┐
│ Flask app factory (app.py)                                                 │
│  config.py · extensions.py · security headers · CSRF · error handling      │
│                                                                            │
│  pages_bp        auth_bp                  api_bp                          │
│  HTML shells     /api/auth/*              /api/*                           │
│      │               │                        │                            │
│      v               v                        v                            │
│  templates/      session + User         services/ layer                   │
│                                          ├── transactions.py              │
│                                          ├── rules.py                     │
│                                          ├── analytics.py                 │
│                                          ├── demo.py                      │
│                                          └── ml_service.py                │
│                                                    │                       │
│                                          ┌─────────┴─────────┐             │
│                                          v                   v             │
│                                   SQLAlchemy ORM       model.joblib        │
│                                          │             metadata.json      │
│                                          v                                 │
│                                   instance/fraudshield.db                  │
└────────────────────────────────────────────────────────────────────────────┘

Offline:  data/paysim_sample.csv.gz ──> ml/train.py ──> ml/artifacts/* ──> app startup
```

---

## 2. Full annotated directory tree

```text
fraudshield/
│
├── app.py                         # Application factory, security hooks, template filters,
│                                  # error handlers, CLI commands, ML singleton bootstrap
├── config.py                      # Config / Development / Production / Testing classes
├── extensions.py                  # Shared db = SQLAlchemy() and login_manager = LoginManager()
├── models.py                      # 6 ORM models, relationships, serializers, account masking
├── requirements.txt               # Runtime + training + test dependencies
├── .env.example                   # Template for local environment variables
├── .env                           # Local secrets and demo credentials (not committed)
├── .gitignore
├── README.md                      # Product overview, setup, metrics, API summary
│
├── routes/                        # HTTP layer
│   ├── pages.py                   # 11 server-rendered page routes; login_required guards
│   ├── auth.py                    # 5 auth endpoints, password policy, lockout, CSRF rotation
│   ├── api.py                     # 15 JSON endpoints for data, actions and exports
│   └── helpers.py                 # JSON envelope, API auth decorators, CSRF, audit helper
│
├── services/                      # Domain logic, independent of HTTP and templates
│   ├── ml_service.py              # Thread-safe model singleton, scoring, occlusion explanations
│   ├── transactions.py            # Validation, feature mapping, scoring, persistence, review
│   ├── rules.py                   # 12 deterministic signals + composite risk + severity
│   ├── analytics.py               # Dashboard and analytics SQL aggregations
│   ├── demo.py                    # Demo users, PaySim holdout seeding, live replay
│   └── currency.py                # Indian digit grouping and crore/lakh formatting
│
├── ml/                            # Offline data + model pipeline
│   ├── features.py                # Shared 18-feature engineering; used by train and serving
│   ├── prepare_data.py            # Download PaySim, scan, build the curated gzip sample
│   ├── train.py                   # Preprocess, tune, compare 6 models, evaluate, export
│   ├── train_log.txt              # Captured training output from the shipped run
│   └── artifacts/
│       ├── model.joblib           # Deployed pipeline + threshold + baseline + version
│       ├── metadata.json          # Metrics, comparison, split, importance, environment
│       ├── tuning.json            # Randomized-search results
│       └── plots/                 # PNGs: comparison, confusion, ROC/PR, calibration, etc.
│
├── data/
│   ├── paysim_sample.csv.gz       # Curated 329,932-row sample, all 8,213 frauds retained
│   └── dataset_metadata.json      # Source counts, sampling fractions, split steps
│
├── templates/                     # Jinja page shells (markup only; data comes from the API)
│   ├── base.html                  # Shared authenticated layout: sidebar, topbar, CSRF meta,
│   │                              # toast stack, modal, shared script includes
│   ├── auth_base.html             # Shared split-screen login/register layout
│   ├── login.html                 # Sign-in form
│   ├── register.html              # Account-creation form
│   ├── dashboard.html             # KPI cards, trend chart, recent transactions, open alerts
│   ├── detect.html                # Scoring form, result ring, explanations, rule flags
│   ├── transactions.html          # Filter bar, paginated table, review modal, CSV link
│   ├── monitoring.html            # Live feed, replay button, stream statistics
│   ├── alerts.html                # Alert queue, severity/status filters, actions
│   ├── analytics.html             # Date-range analytics charts and INR breakdowns
│   ├── model.html                 # Model card, metrics, six-model table, plots, dataset info
│   ├── settings.html              # Profile, preferences, password, session controls
│   └── 404.html                   # Shared HTML error page (400/403/404/500)
│
├── static/
│   ├── css/app.css                # Design system, layout, components, responsive breakpoints
│   ├── img/favicon.svg
│   ├── js/
│   │   ├── app.js                 # Shared runtime: fetch + CSRF, INR/date formatters, toasts,
│   │   │                          # sidebar, logout, transaction table/modal, review actions
│   │   ├── auth.js                # Login/register form handling
│   │   ├── dashboard.js           # KPIs, trend/type charts, recent rows, alert list
│   │   ├── detect.js              # Score form, result rendering, explanations, rules
│   │   ├── transactions.js        # Filters, pagination, sorting, CSV export
│   │   ├── monitoring.js          # Polling live feed, replay, auto-refresh
│   │   ├── alerts.js              # Alert filters, acknowledge/resolve actions
│   │   ├── analytics.js           # Range selector, charts, tables
│   │   ├── model.js               # Model metadata, comparison bars, plots
│   │   └── settings.js            # Profile PATCH, password change, logout
│   ├── plots/                     # Copies of training plots served to the model page
│   └── vendor/                    # Bootstrap 5.3.3, Chart.js 4.4.4, Bootstrap Icons, fonts
│
├── tests/                         # 53 pytest tests
│   ├── conftest.py                # App fixture, in-memory DB, users, login, payload helpers
│   ├── test_auth.py               # Login, CSRF, registration, password change, logout
│   ├── test_transactions.py       # Scoring, explanations, validation, filters, export, review
│   ├── test_alerts.py             # Acknowledge/resolve, filters, auth
│   ├── test_profile.py            # PATCH merge semantics, validation, timezone
│   ├── test_currency.py           # INR grouping and compact units
│   └── test_pages_and_model.py    # Page matrix, headers, health, model metadata, 404s
│
├── docs/
│   ├── PROJECT_STRUCTURE.md       # This file
│   ├── ARCHITECTURE.md            # Components, request lifecycle, data model, decisions
│   ├── API.md                     # Request/response reference and error codes
│   ├── DATASET.md                 # PaySim provenance, sampling, split, demo caveats
│   ├── MODEL_CARD.md              # Intended use, metrics, explainability, limitations
│   ├── SECURITY.md                # Threat model, controls, deployment checklist
│   ├── TESTING.md                 # Suite layout, fixtures, manual QA, troubleshooting
│   └── screenshots/dashboard.png
│
├── notebooks/
│   └── paysim_fraud_model_walkthrough.ipynb
│                                  # Reproducible EDA, split, scoring, comparison, explanation
│
└── instance/                      # Runtime only, gitignored
    └── fraudshield.db             # SQLite database (demo users, transactions, alerts, audits)
```

---

## 3. Layer-by-layer

### 3.1 Bootstrap and configuration

**`app.py`** — `create_app(config_name)` is the single entry point.

1. Loads the chosen config class, creates `instance/`, initialises SQLAlchemy and Flask-Login.
2. Registers the ML singleton in `app.extensions["ml_service"]`. The artifact loads lazily on first
   use, so importing the app does not depend on the model file.
3. Registers three blueprints: `pages`, `auth`, `api`.
4. Installs a global **CSRF check** for `POST`/`PUT`/`PATCH`/`DELETE` (header `X-CSRF-Token` or form
   field), returning a JSON `csrf_failed` error when invalid.
5. Adds security headers: CSP, `X-Frame-Options: DENY`, `nosniff`, referrer policy, permissions
   policy, `no-store` on API/auth pages, optional HSTS when secure cookies are enabled.
6. Exposes template globals (`csrf_token`, app name, demo credentials, year) and filters
   (`money`, `compact_money`, `pct`, `dt`).
7. Provides HTML/JSON-aware error handlers and returns a rollback on 500.
8. Defines CLI commands and runs `db.create_all()` on startup.

**CLI commands**

| Command | Purpose |
| --- | --- |
| `flask init-db` | Create all tables |
| `flask seed-demo` | Seed demo users, 1,200 PaySim transactions, alerts, evaluations |
| `flask create-admin` | Interactive admin creation with password validation |
| `flask sync-model-records` | Re-import six evaluation rows from `metadata.json` |

**`config.py`** — environment-driven settings: secret key, database URL, cookie flags, upload cap,
artifact paths, demo credentials, login lockout thresholds, and three config classes (development,
production, testing). Production refuses the default secret key.

**`extensions.py`** — one shared `db` object and one `LoginManager`, avoiding circular imports.

### 3.2 HTTP layer

#### Page routes — `routes/pages.py` (`pages_bp`)

| Method | Path | Guard | Renders |
| --- | --- | --- | --- |
| GET | `/` | — | Redirect to dashboard or login |
| GET | `/login` | guest only | `login.html` |
| GET | `/register` | guest only | `register.html` |
| GET | `/dashboard` | login | `dashboard.html` |
| GET | `/detect` | login | `detect.html` |
| GET | `/transactions` | login | `transactions.html` |
| GET | `/monitoring` | login | `monitoring.html` |
| GET | `/alerts` | login | `alerts.html` |
| GET | `/analytics` | login | `analytics.html` |
| GET | `/model-performance` | login | `model.html` |
| GET | `/settings` | login | `settings.html` |

Templates are shells. Every data panel calls the JSON API, so the same endpoints serve the UI,
tests and external clients.

#### Auth routes — `routes/auth.py` (`auth_bp`, prefix `/api/auth`)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/login` | Email/password sign-in, lockout check, session + CSRF rotation, audit |
| POST | `/register` | Validation, duplicate check, analyst account, auto-login |
| POST | `/logout` | Audit, logout, clear session |
| GET | `/me` | Current user + current CSRF token |
| POST | `/change-password` | Verify current password, enforce policy, rehash |

Security details: scrypt hashes, per-IP+email failure window, per-user `failed_login_count` and
`locked_until`, constant-time dummy hash for unknown emails, 10-character mixed-case password policy.

#### JSON API — `routes/api.py` (`api_bp`, prefix `/api`)

All routes except `/api/health` require a signed-in user. CSRF is required for writes.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/transactions` | Paginated, filterable, sortable transaction list |
| GET | `/transactions/export` | CSV export of the current filter (masked accounts) |
| GET | `/transactions/<id>` | Full detail with prediction, reasons, rules, alert |
| POST | `/transactions` | Validate, score, persist, alert, explain |
| POST | `/transactions/<id>/review` | Confirm fraud or clear; resolves linked alert |
| GET | `/dashboard` | KPI summary, trends, type mix, recent rows, open alerts |
| GET | `/analytics` | Date-range totals, daily/monthly series, risk bands |
| GET | `/monitoring/live` | Incremental live feed (`since_id`) |
| GET | `/alerts` | Filter by status/severity, paginated |
| POST | `/alerts/<id>/acknowledge` | Move open alert to acknowledged |
| POST | `/alerts/<id>/resolve` | Resolve alert |
| GET | `/model/performance` | Active model, comparison, metrics, importance, dataset |
| PATCH | `/me` | Update name, avatar colour, preferences (partial merge) |
| POST | `/demo/replay` | Insert one random PaySim holdout row through the live scorer |
| GET | `/health` | Public DB/model readiness probe |

Every JSON response uses `{ "ok": true, "data": ..., "meta": ... }` or
`{ "ok": false, "error": { "code", "message", "fields"? } }`.

`routes/helpers.py` implements the envelope, `api_login_required`, `admin_required`, CSRF token
generation/validation, and the audit writer. `admin_required` exists but role-specific authorisation
is not currently applied to routes; the role is stored and displayed.

### 3.3 Domain services

| Module | Responsibilities | Called by |
| --- | --- | --- |
| `services/transactions.py` | Field validation, ISO timestamp parsing, history lookup, feature mapping, scoring, persistence, alert creation, review workflow | `api.py`, `demo.py` |
| `services/rules.py` | Twelve deterministic signals, rule score, composite risk (80% model / 20% rules), severity mapping | `transactions.py`, `demo.py` |
| `services/ml_service.py` | Process-wide thread-safe singleton, lazy artifact load, version checks, batch/single scoring, occlusion explanations | `transactions.py`, `demo.py`, app startup |
| `services/analytics.py` | Summary, daily/monthly trends, type and risk distributions, recent rows, open alerts, model payload, dashboard bundle | `api.py` |
| `services/demo.py` | Seed demo users, select fraud-enriched PaySim holdout rows, score them, create review states/alerts, import evaluations, replay one live row | CLI, `api.py` |
| `services/currency.py` | `format_inr` (Indian grouping, 2 decimals) and `compact_inr` (Cr/L/K) | templates, API messages, rules, demo |

**Transaction validation** covers reference format/uniqueness, PaySim type, positive amount, at most
two decimals, bounded balances, 2–120 character names, account format, email/device/location length,
and timestamps no more than five minutes in the future or one year in the past.

**Rules** (weights in points): high value 25, elevated value 10, account drained 22, overdraft 20,
balance mismatch 25, dormant receiver 12, overnight high value 10, merchant transfer 12, unknown type
15, velocity 18, repeated amount 15, new device 8. They raise queue priority; the `fraud`/`genuine`
label still comes only from the model threshold.

### 3.4 Persistence model

```text
users 1 ────< transactions >──── 1 fraud_predictions
  │                │
  │                └──────────── 1 fraud_alerts
  │
  └──< audit_logs

model_evaluations   (standalone snapshot of the six trained candidates)
```

| Table | Key fields | Notes |
| --- | --- | --- |
| `users` | email (unique), password_hash, role, active flag, preferences, failed count, locked_until | Flask-Login `UserMixin`; scrypt |
| `transactions` | txn_ref (unique), user_id, type, amount, sender/receiver names+accounts, four balances, device/location, occurred_at, is_demo, dataset_step, actual_label, review_status/note/by/at | Raw account numbers stored; serializers mask them |
| `fraud_predictions` | transaction_id (unique), probability, risk_score, threshold, label, model name/version, reasons JSON, rule_flags JSON, latency | 1:1 with transaction, cascade delete |
| `fraud_alerts` | transaction_id (unique), severity, title, message, status, acknowledge/resolve fields | 1:1; created only when predicted fraud |
| `model_evaluations` | model_name, version, trained_at, dataset/fraud rows, is_active, metrics JSON, params JSON, notes | Six rows imported from metadata |
| `audit_logs` | user_id, action, entity_type/id, details JSON, ip_address, created_at | Login, scoring, review, seed events |

Timestamps are naive UTC because SQLite stores them that way. Symmetric `to_dict()` serializers live
on the models; `mask_account()` masks account identifiers before they leave the server.

### 3.5 ML pipeline

```text
PaySim CSV (6,362,620 rows, 8,213 frauds)
        │
        ▼  ml/prepare_data.py
data/paysim_sample.csv.gz (329,932 rows; all frauds kept)
data/dataset_metadata.json
        │
        ▼  ml/train.py
shared ml/features.py → 18 features
        │
        ├── time split: train ≤594, validation 595–668, test >668
        ├── preprocess: median impute + scale numeric; mode impute + one-hot type
        ├── candidates: LR, LR+SMOTE, Decision Tree, Random Forest, XGBoost, Isolation Forest
        ├── threshold: maximise validation F2
        ├── evaluate once on test: P/R/F1/F2, ROC-AUC, PR-AUC, confusion matrix
        └── export: model.joblib, metadata.json, tuning.json, plots
        │
        ▼
services/ml_service.py loads the artifact at runtime
```

**The 18 features**

| Group | Features |
| --- | --- |
| Amount | `amount`, `log_amount` |
| Balances | `oldbalanceOrg`, `newbalanceOrig`, `oldbalanceDest`, `newbalanceDest` |
| Time | `hour` (step % 24), `is_night` |
| Ratios | `amount_ratio_orig`, `amount_ratio_dest` |
| Reconciliation | `orig_balance_error`, `dest_balance_error` |
| Changes | `balance_change_orig`, `balance_change_dest` |
| Flags | `sender_emptied`, `receiver_new`, `is_merchant` |
| Categorical | `type` |

`build_features()` and `payload_to_raw_frame()` are the single source of truth for training and
serving, which prevents training/serving skew. The deployed XGBoost threshold is `0.972544...`,
selected on validation F2.

**Artifact contents:** fitted preprocessing pipeline, classifier, feature list, threshold, model
name/key, version and per-feature baseline used by occlusion. `metadata.json` holds the comparison,
split counts, importances, environment and limitations.

**Notebook** `notebooks/paysim_fraud_model_walkthrough.ipynb` reads the same sample and artifact,
reproduces the split and metrics, shows the comparison table and importances, and generates a local
occlusion explanation through `MLService.explain`.

### 3.6 Frontend

`templates/base.html` provides the authenticated shell: fixed sidebar, mobile overlay, topbar, user
chip, alert badge, CSRF `<meta>` tag, toast container and transaction-detail modal. `auth_base.html`
provides the split-screen auth shell.

| Page | Template | JavaScript | Main API calls |
| --- | --- | --- | --- |
| Dashboard | `dashboard.html` | `dashboard.js` | `/api/dashboard` |
| Detect | `detect.html` | `detect.js` | `POST /api/transactions` |
| Transactions | `transactions.html` | `transactions.js` | `/api/transactions`, `/export` |
| Monitoring | `monitoring.html` | `monitoring.js` | `/api/monitoring/live`, `/api/demo/replay` |
| Alerts | `alerts.html` | `alerts.js` | `/api/alerts`, acknowledge/resolve |
| Analytics | `analytics.html` | `analytics.js` | `/api/analytics?days=` |
| Model | `model.html` | `model.js` | `/api/model/performance` |
| Settings | `settings.html` | `settings.js` | `/api/me`, `/api/auth/change-password` |
| Login/Register | `login.html`, `register.html` | `auth.js` | `/api/auth/login`, `/register` |

`static/js/app.js` is the shared runtime:

- `api()` adds JSON headers, attaches `X-CSRF-Token` on writes, redirects to login on 401, and throws
  a structured `ApiError` with field errors.
- INR formatters mirror the server's grouping and compact crore/lakh/thousand units.
- Helpers for dates, risk levels, badges, toasts, confirm dialogs, field errors, sidebar, logout,
  transaction tables, detail modal and review actions.

`static/css/app.css` holds the design tokens, component styles and breakpoints at
1280/1100/992/768/480 px. Bootstrap, Chart.js and icon fonts are vendored under `static/vendor/` so
the app runs without a CDN.

---

## 4. End-to-end flows

### 4.1 Sign in

```text
GET /login
  → pages.login → auth_base.html
  → app.js reads <meta name="csrf-token">
POST /api/auth/login  (X-CSRF-Token)
  → global CSRF check → auth.login
  → rate/lock checks → scrypt verify
  → login_user → rotate CSRF token → audit + last_login
  → { user, csrf_token }
  → auth.js stores new token and redirects to /dashboard
```

Subsequent writes reuse the rotated token from the page meta tag.

### 4.2 Score a payment

```text
detect.js submit
  → POST /api/transactions (JSON + CSRF)
  → api.score_transaction → api_login_required
  → transactions.validate_transaction
  → payload_to_raw_frame → build_features (18 features)
  → MLService.predict_one → probability + label + latency
  → evaluate_rules → rule flags
  → composite_risk = 0.8 × probability + 0.2 × rule_score
  → if label == "fraud": MLService.explain (occlusion) + create FraudAlert
  → commit Transaction + FraudPrediction + FraudAlert, then audit entry
  → { transaction, prediction, alert }
  → detect.js renders probability ring, verdict, reasons, rule chips
```

If the probability is below `0.972544`, the row is persisted as genuine, reasons are empty, and no
alert is created.

### 4.3 Review an alert / transaction

```text
Alerts or Transactions UI
  → POST /api/transactions/<id>/review  { review_status, note }
  → review_transaction updates status/note/reviewer/time
  → linked alert becomes resolved (and acknowledged if needed)
  → audit entry
  → dashboard/alert counts refresh on next fetch
```

### 4.4 Dashboard and analytics

```text
GET /dashboard (HTML shell)
  → dashboard.js → GET /api/dashboard
  → analytics.dashboard_payload
      ├── summary (counts, fraud rate, amounts in INR)
      ├── daily trends
      ├── type distribution
      ├── risk distribution
      ├── recent transactions
      └── open alerts
  → KPI cards, Chart.js charts and tables render
```

`/api/analytics?days=7|30|90` returns the date-range variant used by the analytics page.

### 4.5 Seed and replay demo data

```text
flask seed-demo
  → ensure admin/analyst users
  → load curated sample + metadata
  → select fraud-enriched holdout rows (step > 668)
  → score each through create_transaction
  → mark is_demo, store actual_label, set demo review states from ground truth
  → create alerts for predicted fraud
  → import six ModelEvaluation rows
  → one audit entry + commit

POST /api/demo/replay
  → pick one random holdout row
  → map to API payload → normal scoring/persistence path
```

Demo review states use PaySim ground truth and are explicitly labelled as demo-only. The live
scoring path never receives the ground-truth label.

### 4.6 Train and deploy a new model

```text
python -m ml.prepare_data --download   # optional; rebuild sample
python -m ml.train                     # tune, compare, evaluate, export
  → ml/artifacts/model.joblib + metadata.json + tuning.json
  → ml/artifacts/plots/*.png + static/plots/*.png
restart Flask                          # MLService singleton reloads artifact
flask sync-model-records               # refresh ModelEvaluation rows
```

There is no migration framework: schema creation uses `db.create_all()`. A schema change requires a
migration strategy before production use.

---

## 5. Where to change what

| Goal | Files to touch |
| --- | --- |
| Change model inputs | `ml/features.py` → retrain → restart |
| Change model/threshold | `ml/train.py` or retrain config → artifacts → restart |
| Change decision rules/weights | `services/rules.py` |
| Change validation limits | `services/transactions.py` |
| Change scoring/persistence order | `services/transactions.py`, `services/ml_service.py` |
| Add an API endpoint | `routes/api.py` + `docs/API.md` + JS caller |
| Add a page | `routes/pages.py`, template, page JS, `base.html` nav |
| Change dashboard queries | `services/analytics.py` |
| Change seed/replay behaviour | `services/demo.py` |
| Change styling/responsive rules | `static/css/app.css` |
| Change shared fetch/format helpers | `static/js/app.js` |
| Add tests | `tests/` (fixtures in `conftest.py`) |
| Change configuration | `config.py`, `.env`, `.env.example` |

---

## 6. Structural boundaries

- `services/` never imports `routes/` or templates; HTTP concerns stay in `routes/`.
- `ml/features.py` is the only place feature definitions live; training and serving import it.
- Templates contain no business logic; data arrives through the JSON API.
- The model is loaded once per process and guarded by a lock; training is offline.
- SQLite is a single-writer demo database. Moving to PostgreSQL/MySQL requires checking `Numeric`,
  JSON and timestamp behaviour, plus a real migration tool.
- Login throttling is in-process memory; multiple workers need a shared store.
- `admin_required` is available but not applied; all authenticated users currently share data access.
- Predictions are decision support only. PaySim is synthetic, INR is presentational, and every alert
  requires human review.
