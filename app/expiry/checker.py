"""
app/expiry/checker.py

Finds bill lines where the medicine expires within the distributor's return
window.  All arithmetic is plain Python (Rule 6) — no LLM.

Logic:
  return_deadline = expiry_date - return_window_days
  If today <= return_deadline  AND  today + return_window_days >= expiry,
  the item is actionable: the pharmacy still has time to return it.
"""

from datetime import date, timedelta


def days_until_expiry(expiry_ym: str, today: date | None = None) -> int:
    """
    Calculate how many days remain until the last day of *expiry_ym*.
    *expiry_ym* must be 'YYYY-MM'.  Returns a negative number if already expired.
    """
    today = today or date.today()
    year, month = int(expiry_ym[:4]), int(expiry_ym[5:7])
    # Last day of the expiry month (approximate: use 1st of next month minus 1 day)
    if month == 12:
        last_day = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    return (last_day - today).days


def is_within_return_window(
    expiry_ym: str,
    return_window_days: int,
    today: date | None = None,
) -> bool:
    """
    Return True if the medicine should be returned now:
      - not yet expired
      - expires within return_window_days from today
    """
    days = days_until_expiry(expiry_ym, today)
    return 0 <= days <= return_window_days


def return_deadline(expiry_ym: str, return_window_days: int) -> date:
    """
    Latest date by which the pharmacy must initiate the return.
    = expiry month end - return_window_days
    """
    year, month = int(expiry_ym[:4]), int(expiry_ym[5:7])
    if month == 12:
        last_day = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    return last_day - timedelta(days=return_window_days)
