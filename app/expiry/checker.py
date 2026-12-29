"""
app/expiry/checker.py

Finds bill lines where the medicine expires within the distributor's return
window.  All arithmetic is plain Python (Rule 6) — no LLM.

Definitions:
  - expiry_date: last calendar day of the canonical YYYY-MM expiry month.
  - days_until_expiry: (expiry_date - today).days (negative if already expired).
  - return_deadline: expiry_date - return_window_days.
  - is_within_return_window: 0 <= days_until_expiry <= return_window_days
    (not yet expired, and expiring within the next return_window_days).
"""

from datetime import date, timedelta

from app.validation.expiry_normaliser import normalise_expiry


def _last_day_of_month(expiry_ym: str) -> date:
    """Return the last calendar day for a canonical 'YYYY-MM' string."""
    year, month = int(expiry_ym[:4]), int(expiry_ym[5:7])
    if month == 12:
        return date(year + 1, 1, 1) - timedelta(days=1)
    return date(year, month + 1, 1) - timedelta(days=1)


def days_until_expiry(expiry_ym: str, today: date | None = None) -> int:
    """
    Calculate how many days remain until the last day of *expiry_ym*.
    *expiry_ym* must be 'YYYY-MM'.  Returns a negative number if already expired.
    """
    today = today or date.today()
    return (_last_day_of_month(expiry_ym) - today).days


def is_within_return_window(
    expiry_ym: str,
    return_window_days: int,
    today: date | None = None,
) -> bool:
    """
    Return True if the medicine is not yet expired and expires within
    *return_window_days* from *today*.
    """
    days = days_until_expiry(expiry_ym, today)
    return 0 <= days <= return_window_days


def return_deadline(expiry_ym: str, return_window_days: int) -> date:
    """
    Latest date by which the pharmacy should initiate the return.
    = expiry month end - return_window_days
    """
    return _last_day_of_month(expiry_ym) - timedelta(days=return_window_days)


def classify_expiry_status(
    expiry_raw_or_ym: str | None,
    return_window_days: int,
    today: date | None = None,
) -> str:
    """
    Classify an expiry string into one of:
      - "invalid"              : unparseable expiry
      - "expired"              : already past end of expiry month
      - "within_return_window" : 0 <= days_until_expiry <= return_window_days
      - "ok"                   : expires after return window
    """
    norm = normalise_expiry(expiry_raw_or_ym) if expiry_raw_or_ym else None
    if norm is None:
        return "invalid"
    days = days_until_expiry(norm, today=today)
    if days < 0:
        return "expired"
    if days <= return_window_days:
        return "within_return_window"
    return "ok"
