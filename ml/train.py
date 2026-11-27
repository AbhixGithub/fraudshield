"""Train, tune, evaluate and export the fraud detection models.

Usage (from the ``fraudshield`` directory):

    python -m ml.train
    python -m ml.train --quick          # smaller grids for a fast smoke run
    python -m ml.train --no-tune        # default hyperparameters only

Artifacts written to ``ml/artifacts``:
    model.joblib     deployed pipeline + threshold
    metadata.json    metrics, comparison table, baselines, feature importance
    plots/*.png      evaluation charts copied to static/plots
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import sklearn
import xgboost
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline as ImbPipeline
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    fbeta_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier

from ml.features import (
    CATEGORICAL_FEATURES,
    FEATURE_LABELS,
    MODEL_FEATURES,
    NUMERIC_FEATURES,
    build_features,
)

warnings.filterwarnings("ignore", category=FutureWarning)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = BASE_DIR / "data" / "paysim_sample.csv.gz"
DATASET_META_PATH = BASE_DIR / "data" / "dataset_metadata.json"
ARTIFACT_DIR = BASE_DIR / "ml" / "artifacts"
PLOT_DIR = ARTIFACT_DIR / "plots"
STATIC_PLOT_DIR = BASE_DIR / "static" / "plots"
VERSION = "1.0.0"
TUNING_CACHE = ARTIFACT_DIR / "tuning.json"

RANDOM_STATE = 42
sns.set_theme(style="whitegrid", context="notebook")
COLORS = {
    "Logistic Regression": "#6366F1",
    "Logistic Regression (SMOTE)": "#8B5CF6",
    "Decision Tree": "#F59E0B",
    "Random Forest": "#10B981",
    "XGBoost": "#EF4444",
    "Isolation Forest": "#64748B",
}


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def build_preprocessor() -> ColumnTransformer:
    numeric = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            (
                "onehot",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False, dtype=np.float64),
            ),
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("num", numeric, NUMERIC_FEATURES),
            ("cat", categorical, CATEGORICAL_FEATURES),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )


def load_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    if not DATA_PATH.exists():
        raise FileNotFoundError(
            f"{DATA_PATH} not found. Run `python -m ml.prepare_data --download` first."
        )
    log(f"Loading {DATA_PATH.name} ...")
    raw = pd.read_csv(DATA_PATH)
    required = {"step", "type", "amount", "isFraud"}
    missing = required - set(raw.columns)
    if missing:
        raise ValueError(f"Dataset is missing required columns: {sorted(missing)}")

    dataset_meta = {}
    if DATASET_META_PATH.exists():
        dataset_meta = json.loads(DATASET_META_PATH.read_text(encoding="utf-8"))

    raw = raw.dropna(subset=["isFraud"]).copy()
    raw["isFraud"] = raw["isFraud"].astype(int)
    raw = raw.sort_values("step").reset_index(drop=True)

    train_cut = int(dataset_meta.get("split_steps", {}).get("train_max", int(raw["step"].max() * 0.80)))
    val_cut = int(dataset_meta.get("split_steps", {}).get("val_max", int(raw["step"].max() * 0.90)))

    train_raw = raw[raw["step"] <= train_cut].copy()
    val_raw = raw[(raw["step"] > train_cut) & (raw["step"] <= val_cut)].copy()
    test_raw = raw[raw["step"] > val_cut].copy()

    # Guard against pathological time splits: fall back to stratified 80/10/10.
    split_strategy = "time-based"
    if min(train_raw["isFraud"].sum(), val_raw["isFraud"].sum(), test_raw["isFraud"].sum()) < 30:
        from sklearn.model_selection import train_test_split

        log("Time split has too few frauds in a window; falling back to stratified split.")
        train_raw, temp = train_test_split(
            raw, test_size=0.20, stratify=raw["isFraud"], random_state=RANDOM_STATE
        )
        val_raw, test_raw = train_test_split(
            temp, test_size=0.50, stratify=temp["isFraud"], random_state=RANDOM_STATE
        )
        split_strategy = "stratified"

    for name, part in [("train", train_raw), ("validation", val_raw), ("test", test_raw)]:
        log(
            f"{name:>10}: {len(part):>8,} rows | {int(part['isFraud'].sum()):>6,} fraud "
            f"({part['isFraud'].mean():.3%})"
        )

    dataset_meta["split_strategy"] = split_strategy
    dataset_meta["train_rows"] = int(len(train_raw))
    dataset_meta["val_rows"] = int(len(val_raw))
    dataset_meta["test_rows"] = int(len(test_raw))
    dataset_meta["train_fraud"] = int(train_raw["isFraud"].sum())
    dataset_meta["val_fraud"] = int(val_raw["isFraud"].sum())
    dataset_meta["test_fraud"] = int(test_raw["isFraud"].sum())
    return train_raw, val_raw, test_raw, raw, dataset_meta


def feature_frames(raw: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    return build_features(raw), raw["isFraud"].to_numpy(dtype=int)


def fit_pipeline(preprocessor, classifier) -> Pipeline:
    return Pipeline(steps=[("preprocess", preprocessor), ("classifier", classifier)])


def fit_smote_pipeline(preprocessor, classifier) -> ImbPipeline:
    return ImbPipeline(
        steps=[
            ("preprocess", preprocessor),
            ("smote", SMOTE(random_state=RANDOM_STATE, sampling_strategy=0.3)),
            ("classifier", classifier),
        ]
    )


def positive_scores(pipeline, X: pd.DataFrame) -> np.ndarray:
    if hasattr(pipeline, "predict_proba"):
        return pipeline.predict_proba(X)[:, 1]
    # Isolation Forest: higher decision_function = more normal.
    decision = pipeline.decision_function(X)
    return 1.0 / (1.0 + np.exp(decision * 4.0))


def choose_threshold(y_true: np.ndarray, scores: np.ndarray, beta: float = 2.0) -> dict:
    """Pick the probability threshold that maximises F-beta on validation data."""
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    # precision/recall have one more element than thresholds
    precision, recall = precision[:-1], recall[:-1]
    fbeta = (1 + beta**2) * precision * recall / np.maximum(
        beta**2 * precision + recall, 1e-12
    )
    fbeta = np.nan_to_num(fbeta)
    best_idx = int(np.argmax(fbeta))
    best_threshold = float(np.clip(thresholds[best_idx], 0.001, 0.999))
    return {
        "threshold": best_threshold,
        "validation_f2": float(fbeta[best_idx]),
        "validation_precision": float(precision[best_idx]),
        "validation_recall": float(recall[best_idx]),
    }


def metrics_at(y_true: np.ndarray, scores: np.ndarray, threshold: float) -> dict:
    preds = (scores >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, preds, labels=[0, 1]).ravel()
    precision = precision_score(y_true, preds, zero_division=0)
    recall = recall_score(y_true, preds, zero_division=0)
    f1 = f1_score(y_true, preds, zero_division=0)
    f2 = fbeta_score(y_true, preds, beta=2, zero_division=0)
    return {
        "threshold": float(threshold),
        "accuracy": float(accuracy_score(y_true, preds)),
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "f2": float(f2),
        "roc_auc": float(roc_auc_score(y_true, scores)),
        "pr_auc": float(average_precision_score(y_true, scores)),
        "brier": float(brier_score_loss(y_true, np.clip(scores, 0, 1))),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "predicted_fraud": int(preds.sum()),
        "support_fraud": int(y_true.sum()),
        "support_total": int(len(y_true)),
    }


def tune_model(name: str, pipeline, param_distributions: dict, X_tune, y_tune, quick: bool):
    candidates = 3 if quick else 8
    cv = StratifiedKFold(n_splits=3, shuffle=True, random_state=RANDOM_STATE)
    search = RandomizedSearchCV(
        pipeline,
        param_distributions=param_distributions,
        n_iter=candidates,
        scoring="average_precision",
        cv=cv,
        random_state=RANDOM_STATE,
        n_jobs=1,
        refit=False,
        verbose=0,
    )
    log(f"  tuning {name} ({candidates} candidates x 3 folds, {len(X_tune):,} rows)...")
    search.fit(X_tune, y_tune)
    log(f"  best {name} PR-AUC {search.best_score_:.4f} | {search.best_params_}")
    return search.best_params_


def train_all(quick: bool = False, tune: bool = True) -> dict:
    started = time.time()
    train_raw, val_raw, test_raw, all_raw, dataset_meta = load_data()
    X_train, y_train = feature_frames(train_raw)
    X_val, y_val = feature_frames(val_raw)
    X_test, y_test = feature_frames(test_raw)

    if quick:
        log("Quick mode: reducing training rows (smoke test only).")
        train_raw = train_raw.sample(
            n=min(len(train_raw), 60_000), random_state=RANDOM_STATE, stratify=None
        )
        X_train, y_train = feature_frames(train_raw)
        val_raw = val_raw.sample(n=min(len(val_raw), 30_000), random_state=RANDOM_STATE)
        X_val, y_val = feature_frames(val_raw)

    # Tuning sample: keep all frauds + a genuine subsample.
    tune_max = 80_000
    if len(train_raw) > tune_max:
        fraud_part = train_raw[train_raw["isFraud"] == 1]
        genuine_part = train_raw[train_raw["isFraud"] == 0].sample(
            n=max(1000, tune_max - len(fraud_part)), random_state=RANDOM_STATE
        )
        tune_raw = pd.concat([fraud_part, genuine_part]).sample(frac=1, random_state=RANDOM_STATE)
    else:
        tune_raw = train_raw
    X_tune, y_tune = feature_frames(tune_raw)

    pos = max(1, int(y_train.sum()))
    neg = max(1, int((y_train == 0).sum()))
    scale_pos_weight = neg / pos
    log(f"Training fraud rate {y_train.mean():.3%} | scale_pos_weight={scale_pos_weight:.1f}")

    preprocessor = build_preprocessor()

    specs = {
        "logistic_regression": {
            "name": "Logistic Regression",
            "factory": lambda params: fit_pipeline(
                build_preprocessor(),
                LogisticRegression(
                    **params,
                    class_weight="balanced",
                    max_iter=2000,
                    solver="lbfgs",
                    random_state=RANDOM_STATE,
                    n_jobs=-1,
                ),
            ),
            "params": {"classifier__C": [0.1, 1.0, 10.0]},
        },
        "logistic_regression_smote": {
            "name": "Logistic Regression (SMOTE)",
            "factory": lambda params: fit_smote_pipeline(
                build_preprocessor(),
                LogisticRegression(
                    **params,
                    max_iter=2000,
                    solver="lbfgs",
                    random_state=RANDOM_STATE,
                    n_jobs=-1,
                ),
            ),
            "params": {},
        },
        "decision_tree": {
            "name": "Decision Tree",
            "factory": lambda params: fit_pipeline(
                build_preprocessor(),
                DecisionTreeClassifier(
                    **params,
                    class_weight="balanced",
                    random_state=RANDOM_STATE,
                ),
            ),
            "params": {
                "classifier__max_depth": [6, 10, 14, 20],
                "classifier__min_samples_leaf": [5, 20, 50, 100],
                "classifier__criterion": ["gini", "entropy"],
            },
        },
        "random_forest": {
            "name": "Random Forest",
            "factory": lambda params: fit_pipeline(
                build_preprocessor(),
                RandomForestClassifier(
                    **params,
                    n_estimators=300,
                    class_weight="balanced_subsample",
                    random_state=RANDOM_STATE,
                    n_jobs=-1,
                ),
            ),
            "params": {
                "classifier__max_depth": [12, 20, None],
                "classifier__min_samples_leaf": [1, 3, 8],
                "classifier__max_features": ["sqrt", 0.5],
            },
        },
        "xgboost": {
            "name": "XGBoost",
            "factory": lambda params: fit_pipeline(
                build_preprocessor(),
                XGBClassifier(
                    **params,
                    n_estimators=350,
                    objective="binary:logistic",
                    eval_metric="aucpr",
                    tree_method="hist",
                    scale_pos_weight=scale_pos_weight,
                    random_state=RANDOM_STATE,
                    n_jobs=-1,
                ),
            ),
            "params": {
                "classifier__max_depth": [4, 6, 8],
                "classifier__learning_rate": [0.03, 0.05, 0.1],
                "classifier__subsample": [0.8, 1.0],
                "classifier__colsample_bytree": [0.8, 1.0],
                "classifier__min_child_weight": [1, 5],
                "classifier__reg_lambda": [1.0, 5.0],
            },
        },
    }

    tuned_params: dict[str, dict] = {}
    if tune:
        cached: dict[str, dict] = {}
        if TUNING_CACHE.exists():
            try:
                cached = json.loads(TUNING_CACHE.read_text(encoding="utf-8"))
                log(f"Loaded tuning cache with {len(cached)} models from {TUNING_CACHE.name}")
            except json.JSONDecodeError:
                cached = {}
        log("Hyperparameter tuning (selection metric: PR-AUC / average precision)")
        for key, spec in specs.items():
            if key == "logistic_regression_smote":
                continue
            if key in cached:
                tuned_params[key] = cached[key]
                log(f"  reusing tuned {spec['name']}: {cached[key]}")
                continue
            tuned_params[key] = tune_model(
                spec["name"], spec["factory"]({}), spec["params"], X_tune, y_tune, quick
            )
            cached[key] = tuned_params[key]
            ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
            TUNING_CACHE.write_text(json.dumps(cached, indent=2), encoding="utf-8")
    else:
        tuned_params = {
            "logistic_regression": {"classifier__C": 1.0},
            "decision_tree": {
                "classifier__max_depth": 12,
                "classifier__min_samples_leaf": 20,
                "classifier__criterion": "entropy",
            },
            "random_forest": {
                "classifier__max_depth": 20,
                "classifier__min_samples_leaf": 1,
                "classifier__max_features": "sqrt",
            },
            "xgboost": {
                "classifier__max_depth": 6,
                "classifier__learning_rate": 0.05,
                "classifier__subsample": 0.9,
                "classifier__colsample_bytree": 0.9,
                "classifier__min_child_weight": 1,
                "classifier__reg_lambda": 1.0,
            },
        }

    log("Training final models on the full training split...")
    pipelines: dict[str, Pipeline] = {}
    timings: dict[str, float] = {}

    for key, spec in specs.items():
        # RandomizedSearchCV uses pipeline-prefixed keys; the factories build the
        # classifier directly, so strip the "classifier__" prefix before fitting.
        params = {
            name.replace("classifier__", ""): value
            for name, value in tuned_params.get(key, {}).items()
        }
        t0 = time.time()
        pipeline = spec["factory"](params)
        if key == "isolation_forest":
            pipeline.fit(X_train[y_train == 0])
        else:
            pipeline.fit(X_train, y_train)
        pipelines[key] = pipeline
        timings[key] = round(time.time() - t0, 2)
        log(f"  {spec['name']} trained in {timings[key]:.1f}s")

    # Unsupervised benchmark trained only on genuine transactions.
    t0 = time.time()
    iso = fit_pipeline(
        build_preprocessor(),
        IsolationForest(
            n_estimators=300,
            contamination=min(0.01, max(0.001, float(y_train.mean()))),
            random_state=RANDOM_STATE,
            n_jobs=-1,
        ),
    )
    iso.fit(X_train[y_train == 0])
    pipelines["isolation_forest"] = iso
    timings["isolation_forest"] = round(time.time() - t0, 2)
    log(f"  Isolation Forest trained in {timings['isolation_forest']:.1f}s")

    comparison = []
    test_scores: dict[str, np.ndarray] = {}
    val_scores: dict[str, np.ndarray] = {}

    for key, pipeline in pipelines.items():
        name = specs.get(key, {"name": "Isolation Forest"})["name"]
        val_score = positive_scores(pipeline, X_val)
        test_score = positive_scores(pipeline, X_test)
        val_scores[key] = val_score
        test_scores[key] = test_score
        chosen = choose_threshold(y_val, val_score)
        threshold = chosen["threshold"] if key != "isolation_forest" else chosen["threshold"]
        test_at_threshold = metrics_at(y_test, test_score, threshold)
        test_at_half = metrics_at(y_test, test_score, 0.5)
        comparison.append(
            {
                "key": key,
                "name": name,
                "params": tuned_params.get(key, {}),
                "threshold": threshold,
                "threshold_strategy": "max validation F2" if key != "isolation_forest" else "max validation F2 (anomaly score)",
                "validation": chosen,
                "test": test_at_threshold,
                "test_at_0_5": test_at_half,
                "train_seconds": timings.get(key, 0),
                "deployable": key != "isolation_forest",
            }
        )
        log(
            f"  {name:<28} thr={threshold:.3f} | test P={test_at_threshold['precision']:.3f} "
            f"R={test_at_threshold['recall']:.3f} F1={test_at_threshold['f1']:.3f} "
            f"PR-AUC={test_at_threshold['pr_auc']:.4f} ROC-AUC={test_at_threshold['roc_auc']:.4f}"
        )

    deployable = [c for c in comparison if c["deployable"]]
    best = max(deployable, key=lambda c: (c["validation"]["validation_f2"], c["test"]["pr_auc"]))
    log(f"Selected best model: {best['name']} (validation F2 {best['validation']['validation_f2']:.4f})")
    best_pipeline = pipelines[best["key"]]
    best_threshold = best["threshold"]

    # Raw-feature baselines for local explanations.
    raw_features = build_features(train_raw)
    baseline = {}
    for col in MODEL_FEATURES:
        if col == "type":
            baseline[col] = str(raw_features[col].mode().iloc[0])
        else:
            baseline[col] = float(raw_features[col].median())
    feature_importance = compute_feature_importance(
        best_pipeline, X_test, y_test, best["name"]
    )

    version = f"{VERSION}+{datetime.now(timezone.utc).strftime('%Y%m%d.%H%M')}"
    metadata = {
        "version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "model_name": best["name"],
        "model_key": best["key"],
        "threshold": best_threshold,
        "decision_rule": f"fraud_probability >= {best_threshold:.4f} -> suspicious",
        "features": MODEL_FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "baseline": baseline,
        "feature_importance": feature_importance,
        "comparison": comparison,
        "best": best,
        "dataset": dataset_meta,
        "split": {
            "strategy": dataset_meta.get("split_strategy", "time-based"),
            "train_steps": [int(train_raw["step"].min()), int(train_raw["step"].max())],
            "val_steps": [int(val_raw["step"].min()), int(val_raw["step"].max())],
            "test_steps": [int(test_raw["step"].min()), int(test_raw["step"].max())],
            "train_rows": int(len(train_raw)),
            "val_rows": int(len(val_raw)),
            "test_rows": int(len(test_raw)),
        },
        "environment": {
            "python": platform.python_version(),
            "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "platform": platform.platform(),
        },
        "training_seconds": round(time.time() - started, 1),
        "limitations": [
            "PaySim is a synthetic simulator, not real customer data.",
            "Fraud labels only exist for TRANSFER and CASH_OUT transactions.",
            "The training split is fraud-enriched; the test split is closer to natural prevalence.",
            "Probability calibration should be re-validated before production use.",
        ],
    }

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    STATIC_PLOT_DIR.mkdir(parents=True, exist_ok=True)

    plot_comparison(comparison)
    plot_confusion_matrices(comparison)
    plot_curves(y_test, test_scores, comparison)
    plot_threshold_curve(y_test, test_scores[best["key"]], best_threshold, best["name"])
    plot_feature_importance(feature_importance)
    plot_calibration(y_test, test_scores[best["key"]], best["name"])

    for plot in PLOT_DIR.glob("*.png"):
        shutil.copy2(plot, STATIC_PLOT_DIR / plot.name)

    joblib.dump(
        {
            "pipeline": best_pipeline,
            "model_name": best["name"],
            "model_key": best["key"],
            "version": version,
            "threshold": best_threshold,
            "features": MODEL_FEATURES,
            "baseline": baseline,
        },
        ARTIFACT_DIR / "model.joblib",
        compress=3,
    )
    (ARTIFACT_DIR / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    log(f"Artifacts saved to {ARTIFACT_DIR}")
    log(f"Total training time: {metadata['training_seconds']}s")
    return metadata


def compute_feature_importance(pipeline, X_test, y_test, model_name: str) -> list[dict]:
    """Return transformed-feature importances for tree models or |coef| for linear models."""
    try:
        preprocessor = pipeline.named_steps["preprocess"]
        classifier = pipeline.named_steps["classifier"]
        names = list(preprocessor.get_feature_names_out())
        if hasattr(classifier, "feature_importances_"):
            values = np.asarray(classifier.feature_importances_, dtype=float)
        elif hasattr(classifier, "coef_"):
            values = np.abs(np.asarray(classifier.coef_).ravel())
        else:
            return []
        total = values.sum() or 1.0
        pairs = sorted(zip(names, values / total), key=lambda item: item[1], reverse=True)
        return [{"feature": name, "importance": round(float(value), 5)} for name, value in pairs[:20]]
    except Exception as exc:  # pragma: no cover - defensive
        log(f"Feature importance unavailable for {model_name}: {exc}")
        return []


def _save(fig, filename: str) -> None:
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(PLOT_DIR / filename, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    log(f"  saved plots/{filename}")


def plot_comparison(comparison: list[dict]) -> None:
    names = [c["name"] for c in comparison]
    metrics = ["precision", "recall", "f1", "roc_auc", "pr_auc"]
    labels = ["Precision", "Recall", "F1", "ROC-AUC", "PR-AUC"]
    x = np.arange(len(names))
    width = 0.15
    fig, ax = plt.subplots(figsize=(13, 5.5))
    for i, (metric, label) in enumerate(zip(metrics, labels)):
        values = [c["test"][metric] for c in comparison]
        ax.bar(x + (i - 2) * width, values, width, label=label)
    ax.set_xticks(x)
    ax.set_xticklabels([n.replace(" (SMOTE)", "\n(SMOTE)") for n in names], fontsize=9)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Score")
    ax.set_title("Model comparison on held-out test set")
    ax.legend(ncol=5, loc="lower center", bbox_to_anchor=(0.5, -0.22), frameon=False)
    _save(fig, "model_comparison.png")


def plot_confusion_matrices(comparison: list[dict]) -> None:
    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    for ax, item in zip(axes.ravel(), comparison):
        cm = item["test"]["confusion_matrix"]
        matrix = np.array([[cm["tn"], cm["fp"]], [cm["fn"], cm["tp"]]])
        sns.heatmap(
            matrix,
            annot=True,
            fmt=",d",
            cmap="Blues",
            cbar=False,
            ax=ax,
            xticklabels=["Genuine", "Fraud"],
            yticklabels=["Genuine", "Fraud"],
        )
        ax.set_title(item["name"])
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual")
    for ax in axes.ravel()[len(comparison) :]:
        ax.axis("off")
    _save(fig, "confusion_matrices.png")


def plot_curves(y_test, test_scores: dict[str, np.ndarray], comparison: list[dict]) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))
    for item in comparison:
        name = item["name"]
        scores = test_scores[item["key"]]
        color = COLORS.get(name)
        fpr, tpr, _ = roc_curve(y_test, scores)
        ax1.plot(fpr, tpr, label=f"{name} ({item['test']['roc_auc']:.3f})", color=color, lw=1.8)
        precision, recall, _ = precision_recall_curve(y_test, scores)
        ax2.plot(
            recall,
            precision,
            label=f"{name} ({item['test']['pr_auc']:.3f})",
            color=color,
            lw=1.8,
        )
    ax1.plot([0, 1], [0, 1], "k--", lw=1, alpha=0.5)
    ax1.set_xlabel("False positive rate")
    ax1.set_ylabel("True positive rate")
    ax1.set_title("ROC curves")
    ax1.legend(fontsize=8, loc="lower right")
    ax2.set_xlabel("Recall")
    ax2.set_ylabel("Precision")
    ax2.set_title("Precision-recall curves")
    ax2.legend(fontsize=8, loc="lower left")
    _save(fig, "roc_pr_curves.png")


def plot_threshold_curve(y_test, scores, chosen_threshold: float, model_name: str) -> None:
    precision, recall, thresholds = precision_recall_curve(y_test, scores)
    precision, recall = precision[:-1], recall[:-1]
    f2 = 5 * precision * recall / np.maximum(4 * precision + recall, 1e-12)
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(thresholds, precision, label="Precision", color="#6366F1")
    ax.plot(thresholds, recall, label="Recall", color="#EF4444")
    ax.plot(thresholds, f2, label="F2", color="#10B981")
    ax.axvline(chosen_threshold, color="#111827", linestyle="--", label=f"Chosen = {chosen_threshold:.3f}")
    ax.set_xlabel("Decision threshold")
    ax.set_ylabel("Score")
    ax.set_title(f"Threshold analysis - {model_name}")
    ax.legend()
    _save(fig, "threshold_analysis.png")


def plot_feature_importance(importance: list[dict]) -> None:
    if not importance:
        return
    top = importance[:15][::-1]
    labels = [item["feature"] for item in top]
    values = [item["importance"] for item in top]
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.barh(labels, values, color="#6366F1")
    ax.set_xlabel("Relative importance")
    ax.set_title("Model feature importance")
    _save(fig, "feature_importance.png")


def plot_calibration(y_test, scores, model_name: str) -> None:
    from sklearn.calibration import calibration_curve

    prob_true, prob_pred = calibration_curve(y_test, scores, n_bins=10, strategy="quantile")
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    ax.plot(prob_pred, prob_true, marker="o", label=model_name, color="#6366F1")
    ax.plot([0, 1], [0, 1], "k--", label="Perfectly calibrated")
    ax.set_xlabel("Mean predicted probability")
    ax.set_ylabel("Observed fraud rate")
    ax.set_title("Calibration curve (test set)")
    ax.legend()
    _save(fig, "calibration.png")


def main() -> int:
    parser = argparse.ArgumentParser(description="Train the FraudShield models")
    parser.add_argument("--quick", action="store_true", help="Small grids / subsample for smoke testing")
    parser.add_argument("--no-tune", action="store_true", help="Skip randomized hyperparameter search")
    args = parser.parse_args()
    try:
        train_all(quick=args.quick, tune=not args.no_tune)
    except Exception as exc:  # pragma: no cover
        log(f"Training failed: {exc}")
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
