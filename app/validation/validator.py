"""
app/validation/validator.py

Validates each extracted bill line using deterministic Python rules (Rule 6):
  - medicine name is non-empty
  - expiry can be parsed to valid YYYY-MM
  - expiry >= bill_date month when bill_date is known (G17)
  - quantity is a positive integer
  - rate is a positive number
  - quantity * rate <= max_line_total_rs sanity check (G16)
  - confidence >= confidence_threshold when provided (G18)

No LLM involved.
"""

from __future__ import annotations

from app.config import settings
from app.llm.schemas import ExtractedLine
from app.validation.expiry_normaliser import normalise_expiry


def _extract_ym(date_str: str | None) -> str | None:
    """Extract YYYY-MM prefix from an ISO date string (YYYY-MM-DD or YYYY-MM)."""
    if not date_str:
        return None
    s = date_str.strip()
    if len(s) >= 7 and s[4] == "-" and s[:4].isdigit() and s[5:7].isdigit():
        return s[:7]
    return normalise_expiry(s)


def validate_line(line: ExtractedLine) -> tuple[bool, str]:
    """
    Check one extracted line against core structural rules.
    Returns (True, "") on success or (False, human-readable reason) on failure.
    """
    issues: list[str] = []

    if not line.medicine or not line.medicine.strip():
        issues.append("missing medicine name")

    normalised = normalise_expiry(line.expiry_raw)
    if normalised is None:
        issues.append(f"unrecognised expiry format: '{line.expiry_raw}'")

    if line.quantity is None or line.quantity <= 0:
        issues.append(f"invalid quantity: {line.quantity}")

    if line.rate is None or line.rate <= 0:
        issues.append(f"invalid rate: {line.rate}")

    if issues:
        return False, "; ".join(issues)
    return True, ""


def validate_line_with_guardrails(
    *,
    medicine: str | None,
    batch: str | None,
    expiry_raw: str | None,
    expiry: str | None,
    quantity: int | None,
    rate: float | None,
    confidence: float | None = None,
    bill_date: str | None = None,
    confidence_threshold: float | None = None,
    max_line_total_rs: float | None = None,
) -> tuple[bool, bool, str | None]:
    """
    Run all deterministic business validation checks for a BillLine.

    Returns ``(is_valid, flagged, flag_reason)``:
      - ``is_valid`` is False when a hard constraint fails (missing medicine,
        invalid/unparseable expiry, non-positive quantity or rate).
      - ``flagged`` is True when either a hard constraint fails OR a soft
        review guardrail triggers (low confidence, expiry before bill date,
        suspiciously high line total, or missing batch number).
    """
    threshold = (
        settings.CONFIDENCE_THRESHOLD
        if confidence_threshold is None
        else confidence_threshold
    )
    max_total = (
        settings.MAX_LINE_TOTAL_RS
        if max_line_total_rs is None
        else max_line_total_rs
    )

    hard_issues: list[str] = []
    review_flags: list[str] = []

    if not medicine or not medicine.strip():
        hard_issues.append("missing medicine name")

    norm_exp = expiry if expiry is not None else (normalise_expiry(expiry_raw) if expiry_raw else None)
    if norm_exp is None:
        hard_issues.append(f"invalid or missing expiry date: '{expiry_raw or ''}'")

    if quantity is None or quantity <= 0:
        hard_issues.append(f"invalid quantity: {quantity}")

    if rate is None or rate <= 0:
        hard_issues.append(f"invalid rate: {rate}")

    # G16: quantity * rate sanity check
    if quantity is not None and quantity > 0 and rate is not None and rate > 0:
        line_total = quantity * rate
        if line_total > max_total:
            review_flags.append(
                f"high line total Rs {line_total:,.2f} exceeds sanity limit Rs {max_total:,.2f}"
            )

    # G17: expiry must not be earlier than bill_date month
    bill_ym = _extract_ym(bill_date)
    if norm_exp is not None and bill_ym is not None and norm_exp < bill_ym:
        review_flags.append(f"expiry {norm_exp} precedes bill date {bill_ym}")

    # G18: low LLM confidence
    if confidence is not None and confidence < threshold:
        review_flags.append(f"low confidence ({confidence:.2f} < {threshold:.2f})")

    # Missing batch warning (never fabricate a batch number)
    if not batch or not batch.strip():
        review_flags.append("missing batch number")

    is_valid = len(hard_issues) == 0
    all_notes = hard_issues + review_flags
    flagged = len(all_notes) > 0
    reason = "; ".join(all_notes) if all_notes else None
    return is_valid, flagged, reason
