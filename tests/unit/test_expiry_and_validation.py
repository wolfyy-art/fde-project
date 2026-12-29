"""Unit tests for expiry normaliser, expiry window checker, validation guardrails, and metadata."""

from datetime import date

from app.claims.drafter import build_fallback_draft_text, compute_claim_totals
from app.expiry.checker import (
    classify_expiry_status,
    days_until_expiry,
    is_within_return_window,
    return_deadline,
)
from app.extraction.parser import extract_invoice_metadata
from app.validation.expiry_normaliser import normalise_expiry
from app.validation.validator import validate_line_with_guardrails


class TestExpiryNormaliserEdgeCases:
    def test_rejects_invalid_month_13(self):
        assert normalise_expiry("13/27") is None
        assert normalise_expiry("2027-13") is None
        assert normalise_expiry("00/2027") is None

    def test_accepts_all_five_valid_formats(self):
        for raw in ("03/27", "03/2027", "Mar-27", "MAR 2027", "2027-03"):
            assert normalise_expiry(raw) == "2027-03"


class TestExpiryChecker:
    def test_within_return_window(self):
        today = date(2026, 12, 10)
        assert days_until_expiry("2026-12", today=today) == 21
        assert is_within_return_window("2026-12", 30, today=today) is True
        assert classify_expiry_status("2026-12", 30, today=today) == "within_return_window"

    def test_outside_return_window(self):
        today = date(2026, 12, 1)
        assert is_within_return_window("2027-06", 30, today=today) is False
        assert classify_expiry_status("2027-06", 30, today=today) == "ok"

    def test_expired_medicine(self):
        today = date(2026, 12, 1)
        assert days_until_expiry("2026-10", today=today) < 0
        assert is_within_return_window("2026-10", 60, today=today) is False
        assert classify_expiry_status("2026-10", 60, today=today) == "expired"

    def test_invalid_expiry_status(self):
        assert classify_expiry_status("BAD-DATE", 30) == "invalid"

    def test_return_deadline_math(self):
        assert return_deadline("2027-03", 30) == date(2027, 3, 1)


class TestValidationGuardrails:
    def test_g16_high_line_total_flagged(self):
        is_valid, flagged, reason = validate_line_with_guardrails(
            medicine="Expensive Drug",
            batch="B1",
            expiry_raw="2027-05",
            expiry="2027-05",
            quantity=1000,
            rate=1000.0,
            confidence=0.95,
            max_line_total_rs=500000.0,
        )
        assert is_valid is True
        assert flagged is True
        assert "exceeds sanity limit" in (reason or "")

    def test_g17_expiry_before_bill_date_flagged(self):
        is_valid, flagged, reason = validate_line_with_guardrails(
            medicine="Paracetamol",
            batch="B1",
            expiry_raw="2025-12",
            expiry="2025-12",
            quantity=5,
            rate=20.0,
            confidence=0.95,
            bill_date="2026-02-19",
        )
        assert is_valid is True
        assert flagged is True
        assert "precedes bill date" in (reason or "")

    def test_g18_low_confidence_flagged(self):
        is_valid, flagged, reason = validate_line_with_guardrails(
            medicine="Amoxicillin",
            batch="B2",
            expiry_raw="2027-06",
            expiry="2027-06",
            quantity=10,
            rate=50.0,
            confidence=0.55,
            confidence_threshold=0.8,
        )
        assert is_valid is True
        assert flagged is True
        assert "low confidence" in (reason or "")

    def test_missing_expiry_and_invalid_qty_fail(self):
        is_valid, flagged, reason = validate_line_with_guardrails(
            medicine="Ibuprofen",
            batch="B3",
            expiry_raw="13/99",
            expiry=None,
            quantity=-5,
            rate=10.0,
        )
        assert is_valid is False
        assert flagged is True
        assert "invalid or missing expiry" in (reason or "")
        assert "invalid quantity" in (reason or "")


class TestInvoiceMetadataAndFallbackDraft:
    def test_extracts_invoice_number_and_date(self):
        sample = "METRO DRUG HOUSE\nInvoice No: ME-6913 Date: 19-02-2026\n"
        meta = extract_invoice_metadata(sample)
        assert meta["invoice_number"] == "ME-6913"
        assert meta["invoice_date"] == "2026-02-19"

    def test_fallback_draft_uses_python_totals(self):
        items = [
            {"medicine": "Metformin", "batch": "M1", "expiry": "2027-01", "quantity": 4, "rate": 25.5},
            {"medicine": "Losartan", "batch": "L2", "expiry": "2027-01", "quantity": 2, "rate": 100.0},
        ]
        count, total = compute_claim_totals(items)
        assert count == 2
        assert total == 302.0
        draft = build_fallback_draft_text("Metro Drug House", items, 30)
        assert draft.total_items == 2
        assert draft.total_value == 302.0
        assert "Rs 302.00" in draft.claim_text
