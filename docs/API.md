# API reference

FraudShield exposes a small JSON API under `/api`. The web UI is a client of the same API, so every
screen can be reproduced with HTTP requests.

- Base URL (local): `http://127.0.0.1:5000`
- Content type: `application/json` for request bodies
- Authentication: Flask session cookie, created by `POST /api/auth/login`
- CSRF: required on every `POST`, `PUT`, `PATCH` and `DELETE`
- Timestamps: UTC ISO-8601 (`2026-11-26T02:15:00`)
- Money: numeric values; the browser formats them as INR. Field names and CSV headers state the
  currency explicitly.

## Contents

- [Response envelope](#response-envelope)
- [Authentication and CSRF](#authentication-and-csrf)
- [Errors](#errors)
- [Auth endpoints](#auth-endpoints)
- [Transaction endpoints](#transaction-endpoints)
- [Dashboard and monitoring](#dashboard-and-monitoring)
- [Alert endpoints](#alert-endpoints)
- [Model endpoints](#model-endpoints)
- [Profile endpoints](#profile-endpoints)
- [Demo and health](#demo-and-health)
- [End-to-end example](#end-to-end-example)

## Response envelope

Success:

```json
{
  "ok": true,
  "data": { },
  "meta": { "page": 1, "per_page": 15, "total": 1200, "pages": 80 }
}
```

`meta` is present on paginated collections. Failure:

```json
{
  "ok": false,
  "error": {
    "code": "validation_error",
    "message": "Please correct the highlighted fields.",
    "fields": { "amount": "Amount must be greater than zero." }
  }
}
```

`fields` is present for validation errors and maps a request field to a human-readable message.
Always check `ok` rather than only the HTTP status.

## Authentication and CSRF

FraudShield uses session cookies, not bearer tokens. The flow is:

1. `GET /login` (or any page) to establish a session and obtain a CSRF token.
2. Read the token from `<meta name="csrf-token" content="…">` or from `GET /api/auth/me`.
3. Send the token in the `X-CSRF-Token` header on every state-changing request.
4. Send cookies with `credentials: "same-origin"` in browser `fetch` calls.

The token rotates on sign-in and registration. After login, use the token returned by the login
response or reload the page and read the new meta tag. A request without a valid token returns
`403 csrf_failed`, even if the user is signed in.

Browser example:

```js
const token = document.querySelector('meta[name="csrf-token"]').content;
const response = await fetch("/api/transactions", {
  method: "POST",
  headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
  credentials: "same-origin",
  body: JSON.stringify(payload),
});
```

Session details:

- Signed, HttpOnly session cookie, `SameSite=Lax`, 8-hour lifetime.
- `SESSION_COOKIE_SECURE=true` adds `Secure` and HSTS.
- Five failed sign-ins for the same IP + email within 15 minutes return `429 rate_limited`.
- Repeated failures also lock the account for the configured window and return `423 locked`.

## Errors

| HTTP | `error.code` | Meaning |
| ---: | --- | --- |
| 400 | `bad_request` | Malformed HTTP request |
| 401 | `unauthenticated` | No valid session |
| 401 | `invalid_credentials` | Wrong email or password |
| 403 | `csrf_failed` | Missing or expired CSRF token |
| 403 | `account_disabled` | Account deactivated |
| 403 | `forbidden` | Role check failed (reserved; roles are display-only today) |
| 404 | `not_found` | Resource or route does not exist |
| 409 | `email_exists` | Registration email already used |
| 409 | `already_resolved` | Alert was already resolved |
| 409 | `validation_error` | Duplicate transaction reference |
| 413 | `payload_too_large` | Body over 2 MB |
| 422 | `validation_error` | Field validation failed; see `fields` |
| 423 | `locked` | Account temporarily locked |
| 429 | `rate_limited` | Too many failed sign-ins from this IP + email |
| 500 | `scoring_failed` | Unexpected model scoring failure |
| 500 | `server_error` | Unhandled server error; session rolled back |
| 503 | `model_unavailable` | Model artifact missing or not loadable |

API routes always return JSON, including 404s. Page routes return the HTML error page.

## Auth endpoints

### `POST /api/auth/register`

Creates an analyst account and signs it in.

| Field | Type | Rules |
| --- | --- | --- |
| `name` | string | 2–80 characters |
| `email` | string | Valid email, max 255 characters, case-insensitive uniqueness |
| `password` | string | Min 10 chars, upper, lower, digit and symbol |
| `confirm_password` | string | Must equal `password` |

```json
{
  "name": "Asha Rao",
  "email": "asha@example.com",
  "password": "StrongPass!123",
  "confirm_password": "StrongPass!123"
}
```

`201`:

```json
{
  "ok": true,
  "data": {
    "user": { "id": 4, "name": "Asha Rao", "email": "asha@example.com", "role": "analyst" },
    "csrf_token": "…"
  }
}
```

### `POST /api/auth/login`

```json
{ "email": "admin@fraudshield.io", "password": "Admin@12345" }
```

`200` returns `data.user` and a fresh `data.csrf_token`. Failed attempts return `401
invalid_credentials` without revealing whether the email exists.

### `POST /api/auth/logout`

Requires a session and CSRF. Clears the session and returns `{ "message": "Signed out." }`.

### `GET /api/auth/me`

Returns the current user and the active CSRF token:

```json
{
  "ok": true,
  "data": {
    "user": {
      "id": 1,
      "name": "Demo Admin",
      "email": "admin@fraudshield.io",
      "role": "admin",
      "email_alerts": true,
      "alert_threshold": 0.7,
      "timezone": "Asia/Kolkata"
    },
    "csrf_token": "…"
  }
}
```

### `POST /api/auth/change-password`

| Field | Type |
| --- | --- |
| `current_password` | string |
| `new_password` | string, same strength rules as registration |
| `confirm_password` | string |

New password must differ from the current one. Returns `{ "message": "Password updated." }`.

## Transaction endpoints

### `GET /api/transactions`

Paginated, filterable, sortable transaction list. Accounts are masked in every row.

| Query parameter | Type | Default | Notes |
| --- | --- | --- | --- |
| `status` | enum | `all` | `all`, `fraud`, `genuine`, `confirmed`, `cleared`, `pending` |
| `type` | enum | all | `CASH_IN`, `CASH_OUT`, `DEBIT`, `PAYMENT`, `TRANSFER`, or `ALL` |
| `review_status` | enum | — | `unreviewed`, `confirmed_fraud`, `cleared` |
| `date_from` | date | — | `YYYY-MM-DD`, inclusive from 00:00 |
| `date_to` | date | — | `YYYY-MM-DD`, inclusive to 23:59:59 |
| `min_amount` | number | — | Minimum transaction amount |
| `max_amount` | number | — | Maximum transaction amount |
| `risk_min` | number | — | Minimum risk score as a percentage, 0–100 |
| `q` | string | — | Search reference, sender/receiver name or account |
| `sort` | enum | `newest` | `newest`, `oldest`, `amount_desc`, `amount_asc`, `risk_desc` |
| `page` | integer | `1` | Starts at 1 |
| `per_page` | integer | `15` | Clamped to 5–100 |

`fraud` means the model predicted fraud; `confirmed` means an analyst confirmed it. `pending`
means predicted fraud with no review yet.

```http
GET /api/transactions?status=fraud&type=TRANSFER&risk_min=80&sort=risk_desc&page=1&per_page=5
```

```json
{
  "ok": true,
  "data": [
    {
      "id": 1200,
      "txn_ref": "PS-0001200",
      "type": "TRANSFER",
      "amount": 181000.0,
      "sender_name": "PaySim customer",
      "sender_account": "•••••••• 4471",
      "receiver_name": "PaySim customer",
      "receiver_account": "•••••••• 8890",
      "occurred_at": "2026-11-25T22:14:00",
      "is_demo": true,
      "actual_label": 1,
      "review_status": "unreviewed",
      "prediction": {
        "fraud_probability": 0.99998,
        "risk_score": 0.94,
        "threshold": 0.972544,
        "label": "fraud",
        "model_name": "XGBoost",
        "model_version": "1.0.0+20261125.1009",
        "reasons": [
          {
            "feature": "balance_change_orig",
            "label": "Sender balance change",
            "value": -181000.0,
            "display_value": "-₹1,81,000.00",
            "impact": 0.42,
            "direction": "increases_risk",
            "explanation": "The sender's balance changed by -₹1,81,000.00."
          }
        ],
        "rule_flags": [
          { "code": "ACCOUNT_DRAINED", "label": "Sender account emptied", "weight": 22 }
        ],
        "latency_ms": 7.2
      },
      "alert": {
        "id": 30,
        "severity": "critical",
        "status": "open",
        "title": "Predicted fraud: TRANSFER of ₹1,81,000.00"
      }
    }
  ],
  "meta": { "page": 1, "per_page": 5, "total": 30, "pages": 6 }
}
```

The exact fields inside `prediction` and `alert` follow the serializers in `models.py`. `reasons`
contains at most six items (four increasing risk, up to two reducing risk) for fraud predictions and
is empty for genuine predictions.

### `GET /api/transactions/<id>`

Returns one transaction with full prediction, alert and review fields, plus:

```json
{ "dataset_ground_truth": "fraud" }
```

`dataset_ground_truth` is `fraud`, `genuine` or `null` (non-demo rows). It is PaySim ground truth,
not an analyst decision, and is never used as a model feature.

### `GET /api/transactions/export`

CSV export of the filtered list, capped at **5,000 rows**. Accepts the same filters as the list
endpoint. The file is UTF-8 with a BOM, uses `Amount (INR)` as the amount header and masks account
numbers.

Columns:

```text
Transaction ID, Occurred at (UTC), Type, Amount (INR), Sender, Sender account,
Receiver, Receiver account, Prediction, Fraud probability, Risk score,
Review status, Dataset label, Model
```

### `POST /api/transactions`

Validates, scores and persists a payment. Requires CSRF. Returns `201` on success.

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `txn_ref` | string | no | 6–64 chars, `A–Z a–z 0–9 . _ -`; generated when omitted; must be unique |
| `type` | enum | yes | `CASH_IN`, `CASH_OUT`, `DEBIT`, `PAYMENT`, `TRANSFER` |
| `amount` | number | yes | > 0, ≤ 1,000,000,000, max 2 decimals |
| `sender_name` | string | yes | 2–120 characters |
| `sender_account` | string | yes | 3–64 chars, letters/numbers/`.`/`-`/`_`/`@` |
| `receiver_name` | string | yes | 2–120 characters |
| `receiver_account` | string | yes | Same rules; must differ from sender |
| `sender_balance_before` | number | yes | 0–1e12, max 2 decimals |
| `sender_balance_after` | number | yes | 0–1e12, max 2 decimals |
| `receiver_balance_before` | number | yes | 0–1e12, max 2 decimals |
| `receiver_balance_after` | number | yes | 0–1e12, max 2 decimals |
| `occurred_at` | string | no | ISO-8601; defaults to now; not > 5 min future or > 365 days past |
| `device` | string | no | Max 80 characters |
| `location` | string | no | Max 120 characters |
| `receiver_is_merchant` | boolean | no | Marks the receiver as an `M…` merchant for the model |

```json
{
  "txn_ref": "PAY-2026-0042",
  "type": "TRANSFER",
  "amount": 85000.00,
  "sender_name": "Ravi Kumar",
  "sender_account": "ACC-SENDER-1001",
  "receiver_name": "Orion Holdings",
  "receiver_account": "ACC-RECEIVER-9001",
  "sender_balance_before": 85000.00,
  "sender_balance_after": 0.00,
  "receiver_balance_before": 0.00,
  "receiver_balance_after": 12000.00,
  "device": "unrecognised-device",
  "location": "Mumbai",
  "occurred_at": "2026-11-26T02:15:00+05:30"
}
```

`201`:

```json
{
  "ok": true,
  "data": {
    "transaction": {
      "id": 1201,
      "txn_ref": "PAY-2026-0042",
      "amount": 85000.0,
      "sender_account": "•••••••• 1001",
      "review_status": "unreviewed",
      "prediction": {
        "fraud_probability": 0.999978,
        "risk_score": 0.908,
        "threshold": 0.9725440740585327,
        "label": "fraud",
        "model_name": "XGBoost",
        "model_version": "1.0.0+20261125.1009",
        "reasons": [ ],
        "rule_flags": [ ]
      },
      "alert": { "severity": "critical", "status": "open" }
    },
    "model": {
      "name": "XGBoost",
      "version": "1.0.0+20261125.1009",
      "threshold": 0.9725440740585327
    },
    "disclaimer": "This label is a statistical model prediction, not a confirmed fraud. A human analyst must review it."
  }
}
```

The `risk_score` combines model probability (80%) and deterministic rule weight (20%). The `label`
comes only from `fraud_probability >= threshold`.

### `POST /api/transactions/<id>/review`

Records an analyst decision. Confirming or clearing also resolves the linked alert.

```json
{ "review_status": "confirmed_fraud", "note": "Customer confirmed the transfer was not authorised." }
```

| Field | Rules |
| --- | --- |
| `review_status` | `confirmed_fraud` or `cleared` |
| `note` | Optional, max 2,000 characters |

Returns `{ "transaction": { … } }`. Repeating the same decision is idempotent. Not-found returns
`404`; invalid status returns `422`.

## Dashboard and monitoring

### `GET /api/dashboard`

Returns the dashboard payload plus demo metadata and deployed-model summary.

```json
{
  "ok": true,
  "data": {
    "summary": {
      "total_transactions": 1200,
      "genuine_transactions": 1170,
      "fraud_transactions": 30,
      "fraud_rate": 2.5,
      "total_amount": 246000000.0,
      "fraud_amount": 51000000.0,
      "confirmed_frauds": 12,
      "cleared_transactions": 30,
      "pending_review": 18,
      "open_alerts": 18,
      "critical_alerts": 12,
      "avg_risk_score": 21.0,
      "last_24h": 41,
      "last_24h_fraud": 2,
      "last_7d": 280,
      "growth_7d": 4.2,
      "currency": "INR"
    },
    "trends": {
      "labels": ["Oct 28", "Oct 29"],
      "total": [40, 42],
      "fraud": [2, 1],
      "genuine": [38, 41],
      "amount": [7100000.0, 8200000.0],
      "fraud_amount": [900000.0, 181000.0]
    },
    "monthly": {
      "labels": ["Jun 2026", "Jul 2026"],
      "total": [0, 0],
      "fraud": [0, 0],
      "amount": [0, 0]
    },
    "types": [
      { "type": "TRANSFER", "total": 400, "fraud": 20, "amount": 120000000.0,
        "fraud_amount": 40000000.0, "fraud_rate": 5.0 }
    ],
    "risk": {
      "labels": ["0-20", "20-40", "40-60", "60-80", "80-100"],
      "counts": [1050, 60, 40, 20, 30]
    },
    "alerts": [ { "id": 30, "severity": "critical", "title": "Predicted fraud: …" } ],
    "recent": [ { "id": 1200, "txn_ref": "PS-0001200", "amount": 181000.0 } ],
    "generated_at": "2026-11-26T05:59:04",
    "demo": {
      "enabled": true,
      "rows": 1200,
      "note": "Dashboard includes a fraud-enriched sample of PaySim holdout transactions…"
    },
    "model": {
      "name": "XGBoost",
      "version": "1.0.0+20261125.1009",
      "threshold": 0.9725440740585327,
      "metrics": { "precision": 0.9976415, "recall": 1.0, "f1": 0.9988194 },
      "trained_at": "2026-11-25T10:09:15Z"
    }
  }
}
```

`summary.avg_risk_score` is a percentage (0–100). `trends` always covers 30 days; `monthly` covers
6 months. `risk.counts` buckets every prediction into 20-point bands. The demo note appears whenever
at least one `is_demo` transaction exists. `model` is `null` if the artifact cannot be loaded.

### `GET /api/analytics?days=30`

Returns `summary`, `daily` (for `days`), `monthly` (12 months), `types`, `risk`, open alerts,
recent transactions and `generated_at`. `days` defaults to 30; a non-numeric value also falls back
to 30.

### `GET /api/monitoring/live?since_id=1200`

Returns up to 25 transactions newer than `since_id` in ascending order, or the latest 25 when
`since_id` is absent/0. Used by the polling live feed.

```json
{
  "ok": true,
  "data": [ { "id": 1201, "txn_ref": "REPLAY-925521DD", "prediction": { }, "alert": null } ],
  "meta": {
    "latest_id": 1201,
    "server_time": "2026-11-26T05:59:04"
  }
}
```

Poll roughly every 5 seconds and pass the highest seen id as `since_id`. The monitoring page pauses
polling while the tab is hidden.

## Alert endpoints

### `GET /api/alerts`

| Query parameter | Type | Default | Notes |
| --- | --- | --- | --- |
| `status` | enum | `all` | `all`, `open`, `acknowledged`, `resolved` |
| `severity` | enum | all | `critical`, `high`, `medium` |
| `page` | integer | `1` | |
| `per_page` | integer | `20` | Clamped to 5–100 |

Alerts are ordered newest first. Each alert embeds its transaction, including the prediction.

```json
{
  "ok": true,
  "data": [
    {
      "id": 30,
      "transaction_id": 1183,
      "severity": "critical",
      "status": "open",
      "title": "Predicted fraud: CASH_OUT of ₹4,50,000.00",
      "message": "The model assigned a 99.9% fraud probability (threshold 97.3%). Primary signal: Sender account emptied. This is a model prediction and requires analyst review.",
      "acknowledged_at": null,
      "resolved_at": null,
      "transaction": { "id": 1183, "txn_ref": "PS-0001183", "prediction": { } }
    }
  ],
  "meta": { "page": 1, "per_page": 20, "total": 18, "pages": 1 }
}
```

### `POST /api/alerts/<id>/acknowledge`

Marks an open alert as acknowledged and records the analyst and timestamp. Returns `409
already_resolved` if the alert is resolved.

### `POST /api/alerts/<id>/resolve`

Marks an alert resolved. If it was never acknowledged, the resolver is also recorded as the
acknowledger. Returns `409 already_resolved` for repeat calls. Both actions require CSRF.

## Model endpoints

### `GET /api/model/performance`

```json
{
  "ok": true,
  "data": {
    "model": {
      "name": "XGBoost",
      "model_key": "xgboost",
      "version": "1.0.0+20261125.1009",
      "threshold": 0.9725440740585327,
      "trained_at": "2026-11-25T10:09:15Z",
      "metrics": {
        "accuracy": 0.99997095,
        "precision": 0.9976415,
        "recall": 1.0,
        "f1": 0.9988194,
        "f2": 0.9995274,
        "roc_auc": 0.99999983,
        "pr_auc": 0.99998597,
        "brier": 0.00003686
      },
      "confusion_matrix": { "tn": 68000, "fp": 2, "fn": 0, "tp": 846 },
      "dataset": {
        "source_rows": 6362620,
        "sample_rows": 329932,
        "sample_frauds": 8213,
        "split_counts": {
          "train": { "rows": 206352, "fraud": 6559 },
          "validation": { "rows": 54732, "fraud": 808 },
          "test": { "rows": 68848, "fraud": 846 }
        }
      },
      "split": {
        "strategy": "time-based",
        "train_steps": [1, 594],
        "val_steps": [595, 668],
        "test_steps": [669, 743],
        "train_rows": 206352,
        "val_rows": 54732,
        "test_rows": 68848
      },
      "feature_importance": [
        { "feature": "balance_change_orig", "importance": 0.69765 },
        { "feature": "newbalanceOrig", "importance": 0.18331 }
      ],
      "comparison": [
        { "key": "xgboost", "name": "XGBoost", "threshold": 0.972544, "test": { "precision": 0.9976415 } }
      ],
      "limitations": [ "Trained on synthetic PaySim data…" ],
      "environment": { "python": "3.14.6", "scikit_learn": "1.9.1" },
      "training_seconds": 102.6
    },
    "plots": {
      "model_comparison": "/static/plots/model_comparison.png?v=1.0.0+20261125.1009",
      "confusion_matrices": "/static/plots/confusion_matrices.png?v=…",
      "roc_pr_curves": "/static/plots/roc_pr_curves.png?v=…",
      "threshold_analysis": "/static/plots/threshold_analysis.png?v=…",
      "feature_importance": "/static/plots/feature_importance.png?v=…",
      "calibration": "/static/plots/calibration.png?v=…"
    },
    "history": {
      "evaluations": [
        { "model_name": "XGBoost", "is_active": true, "metrics": { } }
      ],
      "active": { "model_name": "XGBoost", "is_active": true }
    }
  }
}
```

`model.dataset.split_counts` and `model.split` describe the same time split in different shapes.
`model.comparison` is the six-candidate table used by the UI. A missing plot path is `null`.
`history.evaluations` is ordered newest first and is empty until demo data or
`flask sync-model-records` imports records; `history.active` is `null` when none is flagged active.
If the artifact cannot load, the endpoint returns `503 model_unavailable`.

## Profile endpoints

### `PATCH /api/me`

Partial update of the signed-in user. Omitted fields keep their current values.

```json
{
  "name": "Asha Rao",
  "preferences": {
    "email_alerts": false,
    "alert_threshold": 0.8,
    "timezone": "Asia/Kolkata"
  }
}
```

| Field | Rules |
| --- | --- |
| `name` | 2–80 characters |
| `preferences.email_alerts` | Boolean |
| `preferences.alert_threshold` | Number between 0 and 1 |
| `preferences.timezone` | Max 64 characters |

Validation failures return `422` with field keys `name`, `alert_threshold`. Returns the updated
`user`. Audit log records `profile.updated`.

## Demo and health

### `POST /api/demo/replay`

Inserts one to five random PaySim holdout rows through the normal scoring path. Rows are marked
`is_demo=True` and keep their PaySim ground truth in `actual_label`. Count is clamped to 1–5.

```json
{ "count": 2 }
```

Returns `201` with an array of transaction objects.

### `GET /api/health`

Public. Checks the database and model artifact.

```json
{
  "ok": true,
  "data": {
    "status": "healthy",
    "database": true,
    "model": true,
    "model_version": "1.0.0+20261125.1009",
    "time": "2026-11-26T05:59:04"
  }
}
```

Returns `503` with `"status": "degraded"` if either dependency fails. The endpoint never exposes
credentials or file paths.

## End-to-end example

Using the Python `requests` library against a running local server:

```python
import requests

base = "http://127.0.0.1:5000"
s = requests.Session()

# 1. Establish a session and read the CSRF token from the login page meta tag.
page = s.get(f"{base}/login")
token = page.text.split('name="csrf-token" content="')[1].split('"')[0]

# 2. Sign in. The session rotates its CSRF token.
login = s.post(
    f"{base}/api/auth/login",
    json={"email": "admin@fraudshield.io", "password": "Admin@12345"},
    headers={"X-CSRF-Token": token},
)
login.raise_for_status()
token = login.json()["data"]["csrf_token"]

# 3. Score a payment.
payload = {
    "txn_ref": "API-DEMO-001",
    "type": "TRANSFER",
    "amount": 85000,
    "sender_name": "Ravi Kumar",
    "sender_account": "ACC-SENDER-1001",
    "receiver_name": "Orion Holdings",
    "receiver_account": "ACC-RECEIVER-9001",
    "sender_balance_before": 85000,
    "sender_balance_after": 0,
    "receiver_balance_before": 0,
    "receiver_balance_after": 12000,
    "device": "unrecognised-device",
    "location": "Mumbai",
}
created = s.post(
    f"{base}/api/transactions",
    json=payload,
    headers={"X-CSRF-Token": token},
)
created.raise_for_status()
transaction = created.json()["data"]["transaction"]
print(transaction["prediction"]["label"], transaction["prediction"]["fraud_probability"])

# 4. Confirm fraud in the review workflow.
if transaction["prediction"]["label"] == "fraud":
    review = s.post(
        f"{base}/api/transactions/{transaction['id']}/review",
        json={"review_status": "confirmed_fraud", "note": "Verified in API example."},
        headers={"X-CSRF-Token": token},
    )
    review.raise_for_status()
```

For a production integration, use a real authentication mechanism rather than the demo session
flow, and never embed demo credentials in client code.
