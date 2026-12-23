"""
app/validation/validator.py

Validates each extracted bill line:
  - expiry can be parsed to YYYY-MM
  - quantity is a positive integer
  - rate is a positive number
  - medicine name is non-empty

Returns a list of (is_valid, notes) tuples — one per line.
No LLM involved: these are deterministic rules (Rule 6).
"""

from app.llm.schemas import ExtractedLine
from app.validation.expiry_normaliser import normalise_expiry


def validate_line(line: ExtractedLine) -> tuple[bool, str]:
    """
    Check one extracted line against business rules.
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
