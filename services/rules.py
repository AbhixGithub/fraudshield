"""Deterministic business rules that complement the ML probability.

Rules are *signals*, not fraud verdicts. They are displayed to analysts and
contribute a small amount to the prioritisation score, but the Genuine /
Suspicious label always comes from the calibrated model threshold.
"""
from __future__ import annotations

from typing import Any

from ml.features import TRANSACTION_TYPES
from services.currency import format_inr


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def evaluate_rules(tx: dict, history: dict | None = None) -> list[dict]:
    history = history or {}
    flags: list[dict] = []
    amount = _num(tx.get("amount"))
    before = _num(tx.get("sender_balance_before"))
    after = _num(tx.get("sender_balance_after"))
    receiver_before = _num(tx.get("receiver_balance_before"))
    txn_type = str(tx.get("type", "")).upper()
    hour = int(tx.get("hour", 12))

    def add(code: str, label: str, description: str, weight: int) -> None:
        flags.append(
            {
                "code": code,
                "label": label,
                "description": description,
                "weight": weight,
            }
        )

    if amount >= 200_000:
        add(
            "HIGH_VALUE",
            "High-value transaction",
            f"Amount of {format_inr(amount)} is above the {format_inr(200_000, 0)} monitoring threshold.",
            25,
        )
    elif amount >= 50_000:
        add(
            "ELEVATED_VALUE",
            "Elevated transaction value",
            f"Amount of {format_inr(amount)} is in the elevated-value band.",
            10,
        )

    if before > 0 and after == 0 and amount > 0:
        add(
            "ACCOUNT_DRAINED",
            "Sender account emptied",
            "The transaction leaves the sender account with a zero balance.",
            22,
        )

    if before > 0 and amount > before * 1.001:
        add(
            "OVERDRAFT",
            "Amount exceeds sender balance",
            f"Transfer amount exceeds the recorded opening balance by {format_inr(amount - before)}.",
            20,
        )

    orig_error = abs(before - amount - after)
    tolerance = max(1.0, amount * 0.01)
    if orig_error > tolerance:
        add(
            "BALANCE_MISMATCH",
            "Balance reconciliation failure",
            f"Sender balances do not reconcile with the amount (gap {format_inr(orig_error)}).",
            25,
        )

    if receiver_before == 0 and amount >= 50_000:
        add(
            "NEW_RECEIVER",
            "High value to dormant receiver",
            "Receiver account had a zero opening balance before this high-value credit.",
            12,
        )

    if hour < 6 and amount >= 50_000:
        add(
            "NIGHT_HIGH_VALUE",
            "Overnight high-value activity",
            f"Transaction occurred at {hour:02d}:00, outside normal business hours.",
            10,
        )

    if txn_type == "TRANSFER" and tx.get("receiver_is_merchant"):
        add(
            "MERCHANT_TRANSFER",
            "Transfer to merchant account",
            "A TRANSFER was directed to an account flagged as a merchant.",
            12,
        )

    if txn_type not in TRANSACTION_TYPES:
        add(
            "UNKNOWN_TYPE",
            "Unrecognised transaction type",
            "The transaction type is not part of the PaySim taxonomy.",
            15,
        )

    if history.get("sender_tx_10m", 0) >= 3:
        add(
            "HIGH_VELOCITY",
            "High transaction velocity",
            f"{history['sender_tx_10m']} transactions from this sender in the last 10 minutes.",
            18,
        )

    if history.get("repeated_amount_10m", 0) >= 1:
        add(
            "REPEATED_AMOUNT",
            "Repeated identical amount",
            "The same sender submitted an identical amount to the same receiver within 10 minutes.",
            15,
        )

    if history.get("new_device") and history.get("sender_tx_10m", 0) > 0:
        add(
            "NEW_DEVICE",
            "New device for known sender",
            "This device has not previously been seen for the sender account.",
            8,
        )

    return flags


def rule_component(flags: list[dict]) -> float:
    """Return a 0-100 rule score with diminishing returns."""
    if not flags:
        return 0.0
    total = sum(int(flag.get("weight", 0)) for flag in flags)
    return float(min(100, total))


def composite_risk(probability: float, flags: list[dict]) -> float:
    """Blend model probability (80%) with rule evidence (20%) for prioritisation."""
    rules = rule_component(flags) / 100.0
    return round(max(0.0, min(1.0, 0.8 * float(probability) + 0.2 * rules)), 6)


def severity_for(risk_score: float) -> str:
    if risk_score >= 0.90:
        return "critical"
    if risk_score >= 0.70:
        return "high"
    return "medium"
