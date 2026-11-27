"""Model loading, real-time scoring and model-agnostic local explanations."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from ml.features import FEATURE_LABELS, MODEL_FEATURES, build_features
from services.currency import format_inr


class ModelNotReady(RuntimeError):
    """Raised when model artifacts are missing or cannot be loaded."""


def _fmt_value(feature: str, value: Any) -> str:
    if feature == "type":
        return str(value)
    if feature in {"is_night", "sender_emptied", "receiver_new", "is_merchant"}:
        return "yes" if float(value) >= 1 else "no"
    if feature == "hour":
        return f"{int(value):02d}:00"
    if feature in {"amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest", "balance_change_orig", "balance_change_dest", "orig_balance_error", "dest_balance_error"}:
        return format_inr(value)
    if feature in {"amount_ratio_orig", "amount_ratio_dest"}:
        return f"{float(value):.2f}x"
    return f"{float(value):,.4f}"


def _explain_feature(feature: str, value: Any, impact: float) -> str:
    if feature == "type":
        return f"The transaction type is {value}, a category associated with this risk level."
    if feature == "amount":
        return f"The transaction amount is {_fmt_value(feature, value)}."
    if feature == "log_amount":
        return "The amount is large relative to the model's learned distribution."
    if feature == "oldbalanceOrg":
        return f"The sender's opening balance was {_fmt_value(feature, value)}."
    if feature == "newbalanceOrig":
        return f"The sender's closing balance was {_fmt_value(feature, value)}."
    if feature == "oldbalanceDest":
        return f"The receiver's opening balance was {_fmt_value(feature, value)}."
    if feature == "newbalanceDest":
        return f"The receiver's closing balance was {_fmt_value(feature, value)}."
    if feature == "amount_ratio_orig":
        return f"The amount equals {_fmt_value(feature, value)} the sender's opening balance."
    if feature == "amount_ratio_dest":
        return f"The amount equals {_fmt_value(feature, value)} the receiver's opening balance."
    if feature in {"orig_balance_error", "dest_balance_error"}:
        party = "sender" if feature == "orig_balance_error" else "receiver"
        if abs(float(value)) < 0.01:
            return f"The {party}'s balances reconcile exactly with the amount."
        return (
            f"The {party}'s balances are off by {format_inr(abs(float(value)))} "
            "relative to the amount."
        )
    if feature == "balance_change_orig":
        return f"The sender's balance changed by {_fmt_value(feature, value)}."
    if feature == "balance_change_dest":
        return f"The receiver's balance changed by {_fmt_value(feature, value)}."
    if feature == "sender_emptied":
        return "The transaction empties the sender's account." if value else "The sender account retains a balance."
    if feature == "receiver_new":
        return "The receiver had a zero opening balance." if value else "The receiver had an existing balance."
    if feature == "is_merchant":
        return "The receiver is a merchant account." if value else "The receiver is not a merchant account."
    if feature == "is_night":
        return "The transaction occurred overnight (00:00-05:59)." if value else "The transaction occurred during daytime hours."
    if feature == "hour":
        return f"The transaction occurred at {_fmt_value(feature, value)}."
    return f"{FEATURE_LABELS.get(feature, feature)} was {_fmt_value(feature, value)}."


class MLService:
    """Thread-safe singleton wrapper around the exported sklearn pipeline."""

    _instance: "MLService | None" = None
    _lock = threading.Lock()

    def __init__(self, model_path: Path, metadata_path: Path):
        self.model_path = Path(model_path)
        self.metadata_path = Path(metadata_path)
        self._bundle: dict | None = None
        self._metadata: dict | None = None
        self._load_lock = threading.Lock()

    @classmethod
    def instance(cls, model_path: Path, metadata_path: Path) -> "MLService":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(model_path, metadata_path)
            return cls._instance

    def load(self, force: bool = False) -> None:
        with self._load_lock:
            if self._bundle is not None and not force:
                return
            if not self.model_path.exists() or not self.metadata_path.exists():
                raise ModelNotReady(
                    "Model artifacts are missing. Run `python -m ml.train` before using detection."
                )
            try:
                self._bundle = joblib.load(self.model_path)
                self._metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
            except Exception as exc:  # pragma: no cover - corrupt artifact path
                raise ModelNotReady(f"Could not load model artifacts: {exc}") from exc

    @property
    def loaded(self) -> bool:
        return self._bundle is not None

    @property
    def bundle(self) -> dict:
        self.load()
        assert self._bundle is not None
        return self._bundle

    @property
    def metadata(self) -> dict:
        self.load()
        assert self._metadata is not None
        return self._metadata

    def _pipeline(self):
        return self.bundle["pipeline"]

    def predict_frame(self, features: pd.DataFrame) -> tuple[np.ndarray, float]:
        pipeline = self._pipeline()
        started = time.perf_counter()
        if len(features) == 0:
            return np.array([]), 0.0
        probabilities = pipeline.predict_proba(features[MODEL_FEATURES])[:, 1]
        latency_ms = (time.perf_counter() - started) * 1000
        return probabilities, latency_ms

    def predict_one(self, features: pd.DataFrame) -> dict:
        probabilities, latency_ms = self.predict_frame(features)
        probability = float(probabilities[0])
        threshold = float(self.bundle.get("threshold", self.metadata.get("threshold", 0.5)))
        return {
            "fraud_probability": probability,
            "threshold": threshold,
            "label": "fraud" if probability >= threshold else "genuine",
            "latency_ms": latency_ms,
            "model_name": self.bundle.get("model_name", "Unknown"),
            "model_version": self.bundle.get("version", "unknown"),
        }

    def explain(self, features: pd.DataFrame, probability: float, top_n: int = 4) -> list[dict]:
        """Occlusion-based local explanation over the model's engineered features.

        For each feature we replace its value with the training baseline and
        measure the drop in fraud probability. This is model-agnostic, honest
        about what the deployed pipeline actually uses, and fast enough for
        real-time requests.
        """
        pipeline = self._pipeline()
        baseline = self.bundle.get("baseline") or self.metadata.get("baseline") or {}
        row = features.iloc[[0]].copy()
        impacts: list[dict] = []
        for feature in MODEL_FEATURES:
            if feature not in row.columns:
                continue
            original = row[feature].iloc[0]
            perturbed = row.copy()
            perturbed[feature] = baseline.get(feature, 0)
            alt_probability = float(pipeline.predict_proba(perturbed[MODEL_FEATURES])[0, 1])
            impact = probability - alt_probability
            if abs(impact) < 0.0005:
                continue
            impacts.append(
                {
                    "feature": feature,
                    "label": FEATURE_LABELS.get(feature, feature),
                    "value": str(original) if feature == "type" else float(original),
                    "display_value": _fmt_value(feature, original),
                    "impact": round(impact, 6),
                    "direction": "increases_risk" if impact > 0 else "reduces_risk",
                    "explanation": _explain_feature(feature, original, impact),
                }
            )

        increases = sorted(
            [item for item in impacts if item["direction"] == "increases_risk"],
            key=lambda item: item["impact"],
            reverse=True,
        )[:top_n]
        reduces = sorted(
            [item for item in impacts if item["direction"] == "reduces_risk"],
            key=lambda item: item["impact"],
        )[:2]
        if not increases:
            increases = sorted(impacts, key=lambda item: abs(item["impact"]), reverse=True)[:top_n]
        return increases + reduces

    def info(self) -> dict:
        meta = self.metadata
        best = meta.get("best", {})
        test = best.get("test", {})
        return {
            "name": meta.get("model_name"),
            "model_key": meta.get("model_key") or best.get("key"),
            "version": meta.get("version"),
            "threshold": meta.get("threshold"),
            "trained_at": meta.get("trained_at"),
            "metrics": {
                key: test.get(key)
                for key in ("accuracy", "precision", "recall", "f1", "f2", "roc_auc", "pr_auc", "brier")
            },
            "confusion_matrix": test.get("confusion_matrix"),
            "dataset": meta.get("dataset", {}),
            "split": meta.get("split", {}),
            "feature_importance": meta.get("feature_importance", []),
            "limitations": meta.get("limitations", []),
            "comparison": meta.get("comparison", []),
            "environment": meta.get("environment", {}),
            "training_seconds": meta.get("training_seconds"),
        }
