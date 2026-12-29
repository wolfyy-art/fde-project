"""
app/validation/expiry_normaliser.py

Converts expiry formats found in pharmacy bills to canonical YYYY-MM.
All date logic lives here in plain Python — never in the LLM (Rule 6).

Formats handled:
  style 0: 03/27        (MM/YY)
  style 1: 03/2027      (MM/YYYY)
  style 2: Mar-27       (Mon-YY)
  style 3: MAR 2027     (MON YYYY)
  style 4: 2027-03      (YYYY-MM)
"""

import re

_MONTH_MAP = {
    "jan": 1,  "feb": 2,  "mar": 3,  "apr": 4,
    "may": 5,  "jun": 6,  "jul": 7,  "aug": 8,
    "sep": 9,  "oct": 10, "nov": 11, "dec": 12,
}

# Patterns ordered from most-specific to least-specific
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # 2027-03  (style 4)
    (re.compile(r"^(\d{4})-(\d{2})$"), "YYYY-MM"),
    # 03/2027  (style 1)
    (re.compile(r"^(\d{1,2})/(\d{4})$"), "MM/YYYY"),
    # MAR 2027 or Mar-2027  (style 3 / variant)
    (re.compile(r"^([A-Za-z]{3})[\s-](\d{4})$"), "MON-YYYY"),
    # Mar-27   (style 2)
    (re.compile(r"^([A-Za-z]{3})[\s-](\d{2})$"), "MON-YY"),
    # 03/27    (style 0)
    (re.compile(r"^(\d{1,2})/(\d{2})$"), "MM/YY"),
]


def _valid_ym(year: int, month: int) -> str | None:
    if 1 <= month <= 12 and 2000 <= year <= 2099:
        return f"{year:04d}-{month:02d}"
    return None


def normalise_expiry(raw: str) -> str | None:
    """
    Parse *raw* expiry string and return 'YYYY-MM', or None if unrecognised
    or out of valid calendar bounds (month 1..12, year 2000..2099).
    Two-digit years are interpreted as 20xx.
    """
    if not raw or not isinstance(raw, str):
        return None
    raw = raw.strip()
    for pattern, fmt in _PATTERNS:
        m = pattern.match(raw)
        if not m:
            continue
        a, b = m.group(1), m.group(2)
        if fmt == "YYYY-MM":
            return _valid_ym(int(a), int(b))
        if fmt == "MM/YYYY":
            return _valid_ym(int(b), int(a))
        if fmt == "MON-YYYY":
            month_num = _MONTH_MAP.get(a.lower())
            if month_num:
                return _valid_ym(int(b), month_num)
        if fmt == "MON-YY":
            month_num = _MONTH_MAP.get(a.lower())
            if month_num:
                return _valid_ym(2000 + int(b), month_num)
        if fmt == "MM/YY":
            return _valid_ym(2000 + int(b), int(a))
    return None
