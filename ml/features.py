"""Feature engineering shared by model training and real-time inference.

Keeping a single implementation prevents training/serving skew.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

TRANSACTION_TYPES = ["CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"]

RAW_COLUMNS = [
    "step",
    "type",
    "amount",
    "oldbalanceOrg",
    "newbalanceOrig",
    "oldbalanceDest",
    "newbalanceDest",
]

CATEGORICAL_FEATURES = ["type"]

NUMERIC_FEATURES = [
    "amount",
    "log_amount",
    "oldbalanceOrg",
    "newbalanceOrig",
    "oldbalanceDest",
    "newbalanceDest",
    "hour",
    "is_night",
    "amount_ratio_orig",
    "amount_ratio_dest",
    "orig_balance_error",
    "dest_balance_error",
    "balance_change_orig",
    "balance_change_dest",
    "sender_emptied",
    "receiver_new",
    "is_merchant",
]

MODEL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES

FEATURE_LABELS = {
    "type": "Transaction type",
    "amount": "Transaction amount",
    "log_amount": "Transaction amount (log scale)",
    "oldbalanceOrg": "Sender opening balance",
    "newbalanceOrig": "Sender closing balance",
    "oldbalanceDest": "Receiver opening balance",
    "newbalanceDest": "Receiver closing balance",
    "hour": "Hour of day",
    "is_night": "Overnight transaction",
    "amount_ratio_orig": "Amount vs. sender balance",
    "amount_ratio_dest": "Amount vs. receiver balance",
    "orig_balance_error": "Sender balance inconsistency",
    "dest_balance_error": "Receiver balance inconsistency",
    "balance_change_orig": "Sender balance change",
    "balance_change_dest": "Receiver balance change",
    "sender_emptied": "Sender account emptied",
    "receiver_new": "Receiver had zero balance",
    "is_merchant": "Receiver is a merchant",
}


def _as_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").astype("float64")


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Convert raw PaySim-style rows into the model feature frame.

    The function accepts a DataFrame with the raw PaySim column names. Missing
    optional columns (``nameDest``/``nameOrig``) are tolerated so the same code
    works for API payloads.
    """
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=MODEL_FEATURES)

    frame = df.copy()
    for col in ["step", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]:
        if col not in frame.columns:
            frame[col] = 0
        frame[col] = _as_float(frame[col])

    if "type" not in frame.columns:
        frame["type"] = "PAYMENT"
    frame["type"] = frame["type"].astype(str).str.upper().str.strip()
    frame.loc[~frame["type"].isin(TRANSACTION_TYPES), "type"] = "PAYMENT"

    if "nameDest" not in frame.columns:
        frame["nameDest"] = "C000000000"

    amount = frame["amount"].clip(lower=0)
    old_orig = frame["oldbalanceOrg"].clip(lower=0)
    new_orig = frame["newbalanceOrig"].clip(lower=0)
    old_dest = frame["oldbalanceDest"].clip(lower=0)
    new_dest = frame["newbalanceDest"].clip(lower=0)
    step = frame["step"].fillna(0).clip(lower=0)

    out = pd.DataFrame(index=frame.index)
    out["type"] = frame["type"]
    out["amount"] = amount
    out["log_amount"] = np.log1p(amount)
    out["oldbalanceOrg"] = old_orig
    out["newbalanceOrig"] = new_orig
    out["oldbalanceDest"] = old_dest
    out["newbalanceDest"] = new_dest
    out["hour"] = (step % 24).astype(int)
    out["is_night"] = (out["hour"] < 6).astype(int)
    out["amount_ratio_orig"] = (amount / (old_orig + 1.0)).clip(upper=1000)
    out["amount_ratio_dest"] = (amount / (old_dest + 1.0)).clip(upper=1000)
    # A correctly recorded transaction should satisfy:
    #   oldbalanceOrg - amount == newbalanceOrig
    #   oldbalanceDest + amount == newbalanceDest
    # Deviations are powerful fraud indicators in PaySim.
    out["orig_balance_error"] = old_orig - amount - new_orig
    out["dest_balance_error"] = old_dest + amount - new_dest
    out["balance_change_orig"] = new_orig - old_orig
    out["balance_change_dest"] = new_dest - old_dest
    out["sender_emptied"] = ((new_orig == 0) & (old_orig > 0)).astype(int)
    out["receiver_new"] = (old_dest == 0).astype(int)
    out["is_merchant"] = frame["nameDest"].astype(str).str.startswith("M").astype(int)

    return out[MODEL_FEATURES]


def payload_to_raw_frame(payload: dict[str, Any], occurred_at=None) -> pd.DataFrame:
    """Map an API transaction payload onto the raw PaySim schema."""
    hour = 12
    step = 0
    if occurred_at is not None:
        hour = int(occurred_at.hour)
        step = int(occurred_at.timestamp() // 3600) % (30 * 24)

    receiver_account = str(payload.get("receiver_account", ""))
    sender_account = str(payload.get("sender_account", ""))
    # The PaySim model was trained with merchant IDs prefixed by M. The UI
    # accepts any account label; preserve an explicit merchant flag if present.
    if payload.get("receiver_is_merchant"):
        name_dest = "M" + receiver_account
    else:
        name_dest = receiver_account

    return pd.DataFrame(
        [
            {
                "step": payload.get("step", step if step else hour),
                "type": payload.get("type", "PAYMENT"),
                "amount": payload.get("amount", 0),
                "oldbalanceOrg": payload.get("sender_balance_before", 0),
                "newbalanceOrig": payload.get("sender_balance_after", 0),
                "oldbalanceDest": payload.get("receiver_balance_before", 0),
                "newbalanceDest": payload.get("receiver_balance_after", 0),
                "nameOrig": sender_account,
                "nameDest": name_dest,
            }
        ]
    )


def raw_from_transaction(tx) -> pd.DataFrame:
    """Build a raw feature frame from a stored Transaction row."""
    return pd.DataFrame(
        [
            {
                "step": tx.dataset_step if tx.dataset_step is not None else int(tx.occurred_at.hour),
                "type": tx.txn_type,
                "amount": float(tx.amount),
                "oldbalanceOrg": float(tx.sender_balance_before),
                "newbalanceOrig": float(tx.sender_balance_after),
                "oldbalanceDest": float(tx.receiver_balance_before),
                "newbalanceDest": float(tx.receiver_balance_after),
                "nameOrig": tx.sender_account,
                "nameDest": tx.receiver_account,
            }
        ]
    )
