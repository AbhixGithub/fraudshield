# Model card — FraudShield XGBoost

## Model details

| Field | Value |
| --- | --- |
| Model name | XGBoost |
| Model key | `xgboost` |
| Version | `1.0.0+20261125.1009` |
| Trained at | 2026-11-25T10:09:15Z |
| Deployed artifact | `ml/artifacts/model.joblib` |
| Metadata | `ml/artifacts/metadata.json` |
| Task | Binary classification: genuine vs. predicted fraud |
| Decision threshold | **0.9725440740585327** |
| Decision rule | `fraud_probability >= threshold` → predicted fraud |
| Training time | 102.6 seconds (all six candidates, tuning, evaluation and plots) |
| Environment | Python 3.14.6, scikit-learn 1.9.1, XGBoost 3.4.1, pandas 3.0.5, NumPy 2.5.1 |

### Pipeline

```text
Raw payment
  → feature engineering (ml/features.py)
  → median imputation + StandardScaler for numeric features
  → most-frequent imputation + one-hot encoding for transaction type
  → XGBClassifier
  → fraud probability
  → threshold comparison
```

The exported `model.joblib` contains the fitted preprocessing pipeline, the fitted classifier, the
feature list, the training baseline used for explanations, the model version and the threshold.

### XGBoost hyperparameters

| Parameter | Value |
| --- | --- |
| `n_estimators` | 350 |
| `max_depth` | 8 |
| `learning_rate` | 0.05 |
| `subsample` | 1.0 |
| `colsample_bytree` | 1.0 |
| `min_child_weight` | 5 |
| `reg_lambda` | 1.0 |
| `scale_pos_weight` | negative / positive ratio from the training split |
| `objective` | `binary:logistic` |
| `eval_metric` | `aucpr` |
| `tree_method` | `hist` |
| `random_state` | 42 |

Hyperparameters were selected with `RandomizedSearchCV` (8 candidates, 3-fold stratified CV,
scoring = average precision / PR-AUC) on a tuning sample that keeps all training frauds and a genuine
subsample capped at 80,000 rows. The final model was refit on the full training split.

### Features

The model uses 18 engineered features:

| Feature | Description |
| --- | --- |
| `type` | Transaction type (`CASH_IN`, `CASH_OUT`, `DEBIT`, `PAYMENT`, `TRANSFER`) |
| `amount` | Transaction amount |
| `log_amount` | `log1p(amount)` |
| `oldbalanceOrg` | Sender opening balance |
| `newbalanceOrig` | Sender closing balance |
| `oldbalanceDest` | Receiver opening balance |
| `newbalanceDest` | Receiver closing balance |
| `hour` | Hour of day derived from the PaySim step |
| `is_night` | 1 when hour < 6 |
| `amount_ratio_orig` | Amount / (sender opening balance + 1), capped at 1000 |
| `amount_ratio_dest` | Amount / (receiver opening balance + 1), capped at 1000 |
| `orig_balance_error` | `oldbalanceOrg - amount - newbalanceOrig` |
| `dest_balance_error` | `oldbalanceDest + amount - newbalanceDest` |
| `balance_change_orig` | `newbalanceOrig - oldbalanceOrg` |
| `balance_change_dest` | `newbalanceDest - oldbalanceDest` |
| `sender_emptied` | 1 when the sender closes at zero with a non-zero opening balance |
| `receiver_new` | 1 when the receiver opening balance is zero |
| `is_merchant` | 1 when the receiver ID starts with `M` |

The same `build_features` function is used for training and inference, so the feature definitions
cannot drift between the notebook, training script and Flask service.

## Intended use

FraudShield is intended for:

- Demonstrating an end-to-end fraud-detection workflow
- Comparing classical and gradient-boosted models on PaySim
- Teaching model evaluation under class imbalance (precision, recall, F1, F2, PR-AUC, ROC-AUC,
  confusion matrices, calibration)
- Showing how model scores can be combined with deterministic rules and human review
- Local experimentation and coursework

It is **not** intended for:

- Blocking real payments or denying service to real customers
- Credit, lending, onboarding or other adverse-action decisions
- Production fraud operations without revalidation, monitoring and governance
- Any dataset other than PaySim-style synthetic data without retraining and validation

## Training data

| Item | Value |
| --- | --- |
| Dataset | PaySim Mobile Money Dataset (synthetic) |
| Source rows | 6,362,620 |
| Curated sample rows | 329,932 |
| Sample fraud rows | 8,213 |
| Training rows | 206,352 |
| Training fraud rows | 6,559 |
| Training fraud rate | 3.178% |
| Validation rows | 54,732 (808 fraud, 1.476%) |
| Test rows | 68,848 (846 fraud, 1.229%) |
| Split strategy | Time-based on `step` |
| Train steps | 1–594 |
| Validation steps | 595–668 |
| Test steps | 669–743 |

The training split is intentionally fraud-enriched; the test split is close to natural PaySim
prevalence. All fraud rows in the source are retained. See [DATASET.md](DATASET.md).

## Evaluation

Metrics are computed on the held-out test split at each model's validation-selected threshold.
Selection uses **validation F2** (recall weighted twice as heavily as precision), with test PR-AUC as
a tie-breaker.

### Six-model comparison

| Model | Threshold | Precision | Recall | F1 | F2 | ROC-AUC | PR-AUC | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **XGBoost** | 0.9725 | **99.76%** | **100.00%** | **99.88%** | **99.95%** | **~1.00000** | **0.99999** | **68,000 / 2 / 0 / 846** |
| Random Forest | 0.4711 | 99.76% | 100.00% | 99.88% | 99.95% | ~1.00000 | ~1.00000 | 68,000 / 2 / 0 / 846 |
| Decision Tree | 0.9986 | 99.53% | 99.41% | 99.47% | 99.43% | 0.99998 | 0.99724 | 67,998 / 4 / 5 / 841 |
| Logistic Regression + SMOTE | 0.6963 | 67.37% | 90.54% | 77.26% | 84.72% | 0.99731 | 0.91549 | 67,631 / 371 / 80 / 766 |
| Logistic Regression | 0.9038 | 72.23% | 87.00% | 78.93% | 83.58% | 0.99667 | 0.89189 | 67,719 / 283 / 110 / 736 |
| Isolation Forest | 0.4657 | 30.30% | 58.27% | 39.87% | 49.19% | 0.93481 | 0.32693 | 66,868 / 1,134 / 353 / 493 |

Isolation Forest is an unsupervised benchmark trained only on genuine rows. It is reported for
comparison but is not deployable in this application because its precision is too low for an alert
queue.

### Deployed XGBoost metrics

| Metric | Value |
| --- | ---: |
| Accuracy | 99.9971% |
| Precision | 99.7642% |
| Recall | 100.0000% |
| F1 | 99.8819% |
| F2 | 99.9527% |
| ROC-AUC | 0.99999983 |
| PR-AUC | 0.99998597 |
| Brier score | 0.00003686 |
| Predicted frauds | 848 |
| Actual frauds | 846 |
| True negatives | 68,000 |
| False positives | 2 |
| False negatives | 0 |
| True positives | 846 |

These numbers are **not** evidence of real-world performance. PaySim's fraud pattern is synthetic and
highly separable; the near-perfect result is a property of the simulator.

### Feature importance

Top features by relative importance in the exported model:

| Rank | Feature | Importance |
| ---: | --- | ---: |
| 1 | `balance_change_orig` | 69.77% |
| 2 | `newbalanceOrig` | 18.33% |
| 3 | `orig_balance_error` | 8.71% |
| 4 | `amount` | 0.92% |
| 5 | `dest_balance_error` | 0.69% |
| 6 | `oldbalanceOrg` | 0.54% |
| 7 | `is_merchant` | 0.29% |
| 8 | `type_CASH_IN` | 0.12% |
| 9 | `amount_ratio_dest` | 0.10% |
| 10 | `balance_change_dest` | 0.10% |

Feature importance is computed from the transformed feature space. One-hot transaction types appear
as separate `type_*` columns. Importance describes the model, not causality.

## Explainability

Every fraud prediction stores a list of local explanations. The method is **occlusion**:

1. Score the transaction.
2. For each engineered feature, replace that feature with its training baseline (median for numeric
   features, mode for transaction type).
3. Re-score and measure the change in fraud probability.
4. Report the top four features that increase risk and up to two that reduce risk.
5. Render the feature value and a plain-language sentence, with amounts in INR.

This is model-agnostic and avoids claiming SHAP-style additive guarantees. It has known limitations:

- Correlated features can split or mask each other's impact.
- The baseline is a dataset statistic, not a counterfactual customer state.
- Explanations describe model behaviour, not causal reasons for fraud.
- The explanation list is truncated for readability; it is not a complete attribution.

## Risk score and alerts

The model label is determined only by the probability threshold. For queue prioritisation,
FraudShield computes:

```text
risk_score = 0.8 × fraud_probability + 0.2 × min(100, sum(rule_weights)) / 100
```

Rule signals include high value, sender account drained, amount above balance, balance
reconciliation failure, dormant receiver, overnight activity, merchant transfer, high velocity,
repeated amount and new device. Rules never override the model label.

Alert severity:

| Risk score | Severity |
| --- | --- |
| ≥ 0.90 | Critical |
| ≥ 0.70 | High |
| < 0.70 | Medium |

## Limitations

- **Synthetic data.** PaySim is not real customer data. Metrics are optimistic.
- **Label coverage.** Fraud labels exist only for `TRANSFER` and `CASH_OUT`.
- **Temporal drift.** The model and threshold are fixed at training time; revalidate on recent data.
- **Calibration.** The Brier score is very low on PaySim, but probability calibration is not
  guaranteed on other populations. Recalibrate before using probabilities operationally.
- **No fairness audit.** PaySim has no demographic attributes, so fairness across protected groups
  cannot be assessed.
- **No adversarial robustness testing.** The model has not been stress-tested against deliberate
  evasion or data poisoning.
- **Threshold trade-off.** The F2-selected threshold prioritises recall. In a real deployment, the
  threshold should be chosen from the business cost of false positives versus missed fraud.
- **Demo reviews.** Seeded confirmed/cleared states use PaySim ground truth, not investigator
  decisions.

## Ethical and operational notes

- Treat every output as a **signal requiring human review**, not a verdict.
- Do not take adverse action against a customer based solely on this model.
- Keep an audit trail of model version, threshold, input features and analyst decisions.
- Monitor precision/recall drift, alert volume and false-positive cost after deployment.
- Provide a appeal or review path for affected customers in any real deployment.
- Protect transaction data at rest and in transit; this demo stores data in local SQLite.

## Reproducing the model

```powershell
# From the fraudshield directory
python -m ml.train
```

Outputs:

- `ml/artifacts/model.joblib` — deployed pipeline and threshold
- `ml/artifacts/metadata.json` — metrics, comparison, split metadata, feature importance
- `ml/artifacts/tuning.json` — cached hyperparameters
- `ml/artifacts/plots/*.png` — evaluation plots
- `static/plots/*.png` — copies served by the model-performance page

Useful options:

```powershell
python -m ml.train --no-tune   # fixed hyperparameters, no randomized search
python -m ml.train --quick     # subsampled smoke run; do not deploy the result
```

After retraining, restart the Flask app so the singleton model service reloads the new artifact. If
you want the model-evaluation history in the UI to match, run `flask sync-model-records` or reseed
the demo data.

## Citation

> E. A. Lopez-Rojas, M. Elmir, and S. Axelsson. “PaySim: A financial mobile money simulator for fraud
> detection.” In *28th European Modeling and Simulation Symposium (EMSS)*, 2016.

Dataset mirror: <https://huggingface.co/datasets/theman10/paysim>
