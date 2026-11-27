"""Indian rupee formatting used across the UI, CSV and explanations."""
from __future__ import annotations

from services.currency import compact_inr, format_inr


def test_format_inr_uses_indian_grouping():
    assert format_inr(0) == "₹0.00"
    assert format_inr(1234) == "₹1,234.00"
    assert format_inr(123456) == "₹1,23,456.00"
    assert format_inr(12345678.9) == "₹1,23,45,678.90"
    assert format_inr(-5000) == "-₹5,000.00"


def test_format_inr_handles_bad_values():
    assert format_inr(None) == "—"
    assert format_inr("not-a-number") == "—"


def test_compact_inr_uses_crore_lakh_and_thousand():
    assert compact_inr(246_200_000) == "₹24.6Cr"
    assert compact_inr(123_456) == "₹1.2L"
    assert compact_inr(1_234) == "₹1.2K"
    assert compact_inr(500) == "₹500"
    assert compact_inr(-5_000) == "-₹5.0K"
