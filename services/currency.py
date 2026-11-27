"""Indian rupee formatting helpers shared by the API, templates and UI text."""
from __future__ import annotations


def _group_indian(digits: str) -> str:
    """Group an integer string using the Indian lakh/crore convention."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    parts.append(tail)
    return ",".join(parts)


def format_inr(value, decimals: int = 2) -> str:
    """Format a numeric amount as rupees, e.g. ``₹12,34,567.89``."""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    sign = "-" if amount < 0 else ""
    formatted = f"{abs(amount):.{decimals}f}"
    integer, _, fraction = formatted.partition(".")
    grouped = _group_indian(integer)
    if decimals:
        return f"{sign}₹{grouped}.{fraction}"
    return f"{sign}₹{grouped}"


def compact_inr(value) -> str:
    """Compact rupee amount using crore/lakh/thousand units."""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    absolute = abs(amount)
    sign = "-" if amount < 0 else ""
    for threshold, suffix in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if absolute >= threshold:
            return f"{sign}₹{absolute / threshold:,.1f}{suffix}"
    return f"{sign}₹{absolute:,.0f}"
