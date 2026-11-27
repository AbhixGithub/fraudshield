# FraudShield

**Real-time payment fraud detection — Flask, SQLite and an explainable XGBoost model trained on PaySim.**

FraudShield is a complete, locally runnable fraud-analytics application. It scores PaySim-style
payments in real time, raises prioritised alerts, explains the model's reasoning, and gives analysts
a dashboard, transaction history, live feed, alert queue, analytics and model-performance view.

> **Demo only — not a production fraud system.** PaySim is a synthetic simulator, not real customer
> data. Every fraud label shown by the application is a statistical model prediction until an analyst
> reviews it. Metrics on the demo dashboard are fraud-enriched and are not production fraud rates.

![FraudShield dashboard](docs/screenshots/dashboard.png)

---

## Contents

- [What it does](#what-it-does)
- [Stack](#stack)
- [Quickstart](#quickstart)
- [Demo accounts](#demo-accounts)
- [Configuration](#configuration)
- [Dataset](#dataset)
- [Model](#model)
- [How a payment is scored](#how-a-payment-is-scored)
- [Currency](#currency)
- [Project layout](#project-layout)
- [API](#api)
- [Testing](#testing)
- [Security](#security)
- [Limitations and responsible use](#limitations-and-responsible-use)
- [Documentation](#documentation)
- [Dataset attribution](#dataset-attribution)

---

## What it does

| Area | Capability |
| --- | --- |
| Authentication | Register, sign in, sign out, change password, scrypt password hashing, CSRF protection, CSRF-token rotation, login rate limiting and temporary account lockout |
| Detection | Score a payment with the deployed XGBoost pipeline, get a fraud probability, threshold, risk score, rule flags and local feature explanations |
| Live monitoring | Polling live feed, pause/resume, fraud-only filter, one-click PaySim replay, live KPIs and alert preview |
| Transactions | Search, filter by status/type/date/amount/risk, sort, paginate, inspect details, export masked CSV, confirm fraud or clear a payment |
| Alerts | Open / acknowledged / resolved views, severity filter, acknowledge and resolve actions, transaction review linkage |
| Analytics | 7/30/90-day trends, monthly view, type distribution, risk distribution, fraud-rate and value KPIs |
| Model performance | Deployed model metadata, six-model comparison, confusion matrices, ROC/PR curves, threshold analysis, feature importance, calibration, evaluation history |
| Profile & settings | Name and preferences, alert threshold, timezone, email-alert toggle, password change |
| Currency | Indian rupee display (`₹`) with Indian digit grouping and compact crore/lakh/thousand notation |
| Demo data | 1,200 PaySim holdout rows, fraud-enriched and clearly flagged `is_demo`, with PaySim ground truth stored separately |
| Auditability | Login, registration, scoring, review, alert actions and profile changes written to an audit log |

## Stack

- **Backend:** Python, Flask 3, Flask-Login, Flask-SQLAlchemy, SQLAlchemy 2
- **Database:** SQLite by default (any SQLAlchemy URL can be configured)
- **ML:** scikit-learn, XGBoost, imbalanced-learn (SMOTE), pandas, NumPy, joblib
- **Frontend:** Jinja templates, vanilla JavaScript, Bootstrap 5.3.3, Bootstrap Icons, Chart.js 4.4.4 (all vendored locally)
- **Evaluation/plots:** scikit-learn metrics, matplotlib, seaborn
- **Tests:** pytest with an in-memory SQLite database

## Quickstart

### 1. Requirements

- Python 3.11 or newer
- Windows, macOS or Linux

### 2. Install

From the `fraudshield` directory:

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

```bash
# macOS / Linux
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set a strong `SECRET_KEY` (and change the demo account passwords if you plan to
share the instance):

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The trained model, evaluation metadata, plots and the curated PaySim sample are already included, so
you do **not** need to retrain before running the app.

### 3. Initialise and seed the demo database

```powershell
python -m flask --app app init-db
python -m flask --app app seed-demo
```

`seed-demo` asks whether to reset existing transactions and evaluations. Answer `n` on a fresh
database. Answer `y` to replace an existing demo dataset. It creates:

- 1,200 PaySim holdout transactions, including 30 fraud rows
- 30 model alerts (12 linked to confirmed-fraud demo reviews, 18 open)
- Six model-evaluation records imported from `ml/artifacts/metadata.json`
- The demo admin and analyst accounts

### 4. Run

```powershell
python -m flask --app app run --host 127.0.0.1 --port 5000 --no-reload
```

Open <http://127.0.0.1:5000>.

> The development server is for local use only. See [Security](#security) before exposing the app.

## Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@fraudshield.io` | `Admin@12345` |
| Analyst | `analyst@fraudshield.io` | `Analyst@12345` |

These accounts are created **only** by `seed-demo`; the application never creates them online.
Change the values in `.env` before the first seed, or change the password from
**Profile & settings → Password & security** afterwards.

## Configuration

Configuration is loaded from `.env` by `config.py`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | `dev-only-change-me` | Flask session signing key. **Required** to be strong in production. |
| `FLASK_ENV` | `development` | Selects `development`, `production` or `testing`. |
| `DATABASE_URL` | `sqlite:///fraudshield.db` | SQLAlchemy database URL. Relative SQLite paths resolve inside `instance/`. |
| `SESSION_COOKIE_SECURE` | `false` | Set `true` behind HTTPS. |
| `DEMO_ADMIN_EMAIL` / `DEMO_ADMIN_PASSWORD` | `admin@fraudshield.io` / `Admin@12345` | Seeded admin account. |
| `DEMO_ANALYST_EMAIL` / `DEMO_ANALYST_PASSWORD` | `analyst@fraudshield.io` / `Analyst@12345` | Seeded analyst account. |
| `RATELIMIT_LOGIN_ATTEMPTS` | `5` | Failed sign-ins before a temporary lockout. |
| `RATELIMIT_LOGIN_WINDOW_SECONDS` | `900` | Lockout and rate-limit window. |

Notes:

- `production` refuses to start if `SECRET_KEY` is missing or still the development default.
- SQLite is the default and is sufficient for a single-process demo. For MySQL/PostgreSQL, install
  the corresponding SQLAlchemy driver and set `DATABASE_URL` accordingly.
- Set `SESSION_COOKIE_SECURE=true` only when the app is served over HTTPS.

## Dataset

The project uses the **PaySim Mobile Money Dataset**, a synthetic financial simulator built from
aggregated real mobile-money logs. The full public dataset has 6,362,620 rows and 8,213 frauds
(0.129%). It is not stored in this repository.

The curated, reproducible sample in `data/paysim_sample.csv.gz` (9.3 MB) contains **329,932 rows**
and **all 8,213 fraud rows**. Genuine rows are randomly subsampled. Splits are time-based:

| Split | Steps | Genuine | Fraud | Fraud rate | Use |
| --- | --- | ---: | ---: | ---: | --- |
| Train | 1–594 | 199,793 | 6,559 | 3.18% | Model fitting |
| Validation | 595–668 | 53,924 | 808 | 1.48% | Threshold selection |
| Test | 669–743 | 68,002 | 846 | 1.23% | Final evaluation |

The training split is intentionally fraud-enriched to help the model learn rare events. The test
split is close to the natural PaySim prevalence, so test metrics are the honest ones to quote.

Reproduce the sample from the public source:

```powershell
python -m ml.prepare_data --download
# optional: delete the ~493 MB source CSV afterwards
python -m ml.prepare_data --delete-source
```

See [docs/DATASET.md](docs/DATASET.md) for the schema, sampling method, demo-data caveats and
attribution.

## Model

Six candidates were trained and compared: Logistic Regression, Logistic Regression with SMOTE,
Decision Tree, Random Forest, XGBoost and Isolation Forest. Hyperparameters were tuned with
randomized search using PR-AUC; the deployed model was selected by **validation F2**, because missed
fraud is more costly than a false review in this demo.

**Deployed model:** XGBoost, version `1.0.0+20261125.1009`, threshold **0.972544**.

Held-out test performance:

| Metric | XGBoost | Random Forest | Decision Tree | LR + SMOTE | Logistic Regression | Isolation Forest |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Precision | 99.76% | 99.76% | 99.53% | 67.37% | 72.23% | 30.30% |
| Recall | 100.00% | 100.00% | 99.41% | 90.54% | 87.00% | 58.27% |
| F1 | 99.88% | 99.88% | 99.47% | 77.26% | 78.93% | 39.87% |
| F2 | 99.95% | 99.95% | 99.43% | 84.72% | 83.58% | 49.19% |
| ROC-AUC | ~1.000 | ~1.000 | 0.99998 | 0.99731 | 0.99667 | 0.93481 |
| PR-AUC | 0.99999 | ~1.000 | 0.99724 | 0.91549 | 0.89189 | 0.32693 |
| Confusion matrix (TN / FP / FN / TP) | 68,000 / 2 / 0 / 846 | 68,000 / 2 / 0 / 846 | 67,998 / 4 / 5 / 841 | 67,631 / 371 / 80 / 766 | 67,719 / 283 / 110 / 736 | 66,868 / 1,134 / 353 / 493 |

The near-perfect scores reflect PaySim's synthetic, highly separable fraud pattern. They should not
be read as expected performance on real payment traffic.

The deployed model uses 18 engineered features covering amount, balances, balance-reconciliation
errors, transaction type, hour, overnight flag, amount-to-balance ratios, sender-account drain,
receiver novelty and merchant flag. Top features by relative importance:

1. `balance_change_orig` (69.8%)
2. `newbalanceOrig` (18.3%)
3. `orig_balance_error` (8.7%)
4. `amount` (0.9%)
5. `dest_balance_error` (0.7%)

See [docs/MODEL_CARD.md](docs/MODEL_CARD.md) for the full card, intended use, explainability method
and limitations.

Retrain (optional):

```powershell
python -m ml.train              # full tuning + training + plots
python -m ml.train --no-tune    # fixed hyperparameters
python -m ml.train --quick      # fast smoke run, not for deployment
```

Artifacts are written to `ml/artifacts/` and plots to `static/plots/`. Retraining replaces the
deployed model, so re-seed or sync model records afterwards if you want the UI history to match.

## How a payment is scored

1. **Validate** the JSON payload: reference format, transaction type, positive amount, two-decimal
   balances, distinct sender/receiver accounts, ISO-8601 timestamp, size limits.
2. **Engineer features** with the same `ml/features.py` implementation used in training, preventing
   training/serving skew.
3. **Score** with the deployed pipeline. `fraud_probability >= threshold` becomes the model label
   (`fraud` / `genuine`).
4. **Evaluate deterministic rules**: high value, account drained, amount above balance, balance
   reconciliation failure, dormant receiver, overnight activity, merchant transfer, velocity,
   repeated amount, new device.
5. **Prioritise** with a composite risk score:
   `risk = 0.8 × model_probability + 0.2 × rule_score`.
   The label still comes only from the model threshold; rules affect queue priority, not the verdict.
6. **Explain fraud predictions** with occlusion: replace one engineered feature at a time with its
   training baseline, re-score, and report the largest probability drops. Genuine predictions skip
   this step to keep latency low. Explanations are model-agnostic and show the actual feature values.
7. **Persist** the transaction, prediction, optional alert and audit entry in one transaction.
8. **Review** by an analyst: confirming fraud resolves the linked alert; clearing records the
   decision. Alerts can also be acknowledged or resolved independently.

## Currency

All monetary values are displayed in **Indian rupees (₹)**:

- `₹1,23,456.78` — Indian digit grouping
- `₹24.6Cr` — compact crore notation
- `₹1.2L` — compact lakh notation
- `₹85,000.00` — plain amount

PaySim does not define a real currency. For this demo the numeric amounts are **treated as INR and
relabelled**; no USD-to-INR conversion or FX rate is applied. CSV exports use an `Amount (INR)`
header and numeric values.

## Project layout

```text
fraudshield/
├── app.py                     # Application factory, security hooks, CLI commands
├── config.py                  # Environment-driven configuration
├── extensions.py              # db and login_manager singletons
├── models.py                  # User, Transaction, FraudPrediction, FraudAlert, ModelEvaluation, AuditLog
├── routes/
│   ├── auth.py                # Register/login/logout/password endpoints
│   ├── api.py                 # Transactions, alerts, analytics, model, profile, demo, health
│   ├── pages.py               # Server-rendered page shells
│   └── helpers.py             # API envelope, auth decorators, CSRF, audit helper
├── services/
│   ├── ml_service.py          # Thread-safe model loading, scoring, occlusion explanations
│   ├── transactions.py        # Validation, scoring, persistence, review workflow
│   ├── rules.py               # Deterministic rule flags and composite risk
│   ├── analytics.py           # Dashboard and analytics aggregations
│   ├── demo.py                # PaySim demo seeding and replay
│   └── currency.py            # INR formatting helpers
├── ml/
│   ├── features.py            # Shared feature engineering
│   ├── prepare_data.py        # Download/sample PaySim reproducibly
│   ├── train.py               # Tune, compare, evaluate, export models and plots
│   └── artifacts/             # model.joblib, metadata.json, tuning.json
├── data/
│   ├── paysim_sample.csv.gz   # Curated PaySim sample
│   └── dataset_metadata.json  # Provenance and split counts
├── static/
│   ├── css/app.css            # Application styles and responsive breakpoints
│   ├── js/                    # Page controllers and shared FS helpers
│   ├── vendor/                # Bootstrap, Bootstrap Icons, Chart.js
│   └── plots/                 # Evaluation plots served to the model page
├── templates/                 # Jinja page shells
├── tests/                     # pytest suite (53 tests)
├── docs/                      # Structure, dataset, model card, architecture, API, security, testing
└── notebooks/                 # PaySim model walkthrough notebook
```

## API

All API responses use a consistent envelope:

```json
{ "ok": true, "data": { }, "meta": { } }
```

```json
{ "ok": false, "error": { "code": "validation_error", "message": "…", "fields": { } } }
```

State-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) require the session CSRF token in the
`X-CSRF-Token` header. The token is available in the page's `<meta name="csrf-token">` tag and from
`GET /api/auth/me`. It rotates on sign-in.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Create an analyst account and sign in |
| `POST` | `/api/auth/login` | Sign in |
| `POST` | `/api/auth/logout` | Sign out |
| `GET` | `/api/auth/me` | Current user and CSRF token |
| `POST` | `/api/auth/change-password` | Change password |
| `POST` | `/api/transactions` | Validate, score and persist a payment |
| `GET` | `/api/transactions` | Paginated, filterable transaction list |
| `GET` | `/api/transactions/<id>` | Transaction detail |
| `POST` | `/api/transactions/<id>/review` | Confirm fraud or clear a payment |
| `GET` | `/api/transactions/export` | Masked CSV export (max 5,000 rows) |
| `GET` | `/api/alerts` | Paginated alerts, status/severity filters |
| `POST` | `/api/alerts/<id>/acknowledge` | Acknowledge an alert |
| `POST` | `/api/alerts/<id>/resolve` | Resolve an alert |
| `GET` | `/api/dashboard` | Dashboard KPIs, trends, recent rows and alerts |
| `GET` | `/api/analytics?days=30` | Analytics payload |
| `GET` | `/api/monitoring/live?since_id=…` | Live feed polling |
| `GET` | `/api/model/performance` | Model metadata, plots and evaluation history |
| `PATCH` | `/api/me` | Update name and preferences |
| `POST` | `/api/demo/replay` | Replay 1–5 PaySim holdout rows |
| `GET` | `/api/health` | Database and model health |

See [docs/API.md](docs/API.md) for query parameters, examples and error codes.

## Testing

```powershell
python -m pytest -q
```

Expected result: **53 passed**. The suite uses an in-memory SQLite database and the real exported
model pipeline, so it exercises actual scoring and persistence rather than mocks. Tests cover:

- Authentication, CSRF rejection, registration validation, duplicate email, password change
- Transaction validation, duplicate references, future timestamps, masking
- Fraud scoring, prediction and alert persistence
- Filters, sorting, pagination, CSV export headers and masking
- Review workflow, alert acknowledgement/resolution, permissions
- Partial profile updates and validation
- INR formatting, page routing, security headers, health, model metadata, analytics currency
- JSON 404s and HTML 404s

See [docs/TESTING.md](docs/TESTING.md) for the fixture design, manual QA checklist and troubleshooting.

## Security

Implemented:

- scrypt password hashing (`werkzeug.security`)
- CSRF token validation on every state-changing request
- CSRF token rotation on login and registration
- Login rate limiting and temporary account lockout after repeated failures
- `HttpOnly`, `SameSite=Lax` session cookies; optional `Secure` flag
- CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, referrer and permissions policies
- Server-side validation and SQLAlchemy parameterised queries
- Account numbers masked in every API response and CSV export
- 2 MB request-body limit
- Audit logging of sensitive actions
- Production config refuses the default secret key

Not included: MFA, email verification, password reset by email, per-role endpoint enforcement,
encryption at rest, external rate-limit storage, or a hardened production WSGI/HTTPS setup. The
`admin`/`analyst` role field is stored and displayed but role-specific authorisation is not yet
enforced. See [docs/SECURITY.md](docs/SECURITY.md) for the threat model and deployment checklist.

## Limitations and responsible use

- **Synthetic data.** PaySim is a simulator. Near-perfect test metrics are a property of the
  synthetic fraud pattern, not evidence of real-world accuracy.
- **Model outputs are not fraud verdicts.** Every alert says so. A human analyst must review before
  any customer action.
- **Fraud labels are limited.** PaySim labels only `TRANSFER` and `CASH_OUT` fraud; other types are
  treated as genuine, which can bias the model.
- **No temporal drift handling.** The threshold and calibration are fixed at training time and must
  be re-validated on recent data before production use.
- **Demo reviews are not real.** Seeded confirmed/cleared states use PaySim ground truth and are
  labelled as demo-only.
- **Currency is presentational.** INR amounts are relabelled PaySim units, not converted funds.
- **Not for real-money decisions.** Do not use this project to block payments, deny service, or make
  adverse-action decisions without legal, compliance and model-risk review.

## License

Copyright © 2026 Abhishek Prasad. **All rights reserved.**

This project is proprietary. No permission is granted to use, copy, modify, or distribute the code,
model artifacts, documentation, or assets without prior written permission. See [LICENSE](LICENSE).

Third-party libraries and the PaySim dataset remain under their respective licenses.

## Documentation

- [Project structure](docs/PROJECT_STRUCTURE.md)
- [Dataset notes](docs/DATASET.md)
- [Model card](docs/MODEL_CARD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Security](docs/SECURITY.md)
- [Testing and QA](docs/TESTING.md)
- [Notebook walkthrough](notebooks/paysim_fraud_model_walkthrough.ipynb)

## Dataset attribution

The PaySim dataset was introduced in:

> E. A. Lopez-Rojas, M. Elmir, and S. Axelsson. “PaySim: A financial mobile money simulator for fraud
> detection.” In *28th European Modeling and Simulation Symposium (EMSS)*, 2016.

Public source used for this project:
<https://huggingface.co/datasets/theman10/paysim>

Refer to the upstream dataset page for its current license and terms. This repository contains a
derived, sampled copy for demonstration and research use. No real customer records are included.
