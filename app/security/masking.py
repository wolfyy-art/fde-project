"""
app/security/masking.py

Masks PII (phone numbers, GSTINs, licence numbers) before text is sent to
an LLM or written to a log.  Rule 4 requires this everywhere.

Patterns are conservative: they catch the synthetic data formats and the most
common real-world formats without accidentally redacting medicine names.
"""

import re

# ── Compiled patterns ─────────────────────────────────────────────────────────

# Indian GSTIN: 15-char alphanumeric starting with 2 digits
_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}Z[A-Z\d]\b", re.IGNORECASE)

# Synthetic GSTIN used in this project (00SYNTHxxxxA1Z0)
_SYNTH_GSTIN_RE = re.compile(r"\b00SYNTH\d{4}[A-Z]\dZ\d\b", re.IGNORECASE)

# Indian mobile / landline: 10 digits, optionally space-separated as 5+5 or +91 prefix
_PHONE_RE = re.compile(
    r"(?<!\d)(\+91[-\s]?)?[6-9]\d{4}[-\s]?\d{5}(?!\d)"
)

# Synthetic phone in this project: 99999 NNNNN
_SYNTH_PHONE_RE = re.compile(r"\b99999\s\d{5}\b")

# Drug licence numbers: common formats like DL-MH-123456 or MH/12/345
_DL_RE = re.compile(r"\bDL[-/]?[A-Z]{2}[-/]?\d{4,8}\b", re.IGNORECASE)


def mask_pii(text: str) -> str:
    """
    Replace phone numbers, GSTINs and licence numbers with placeholder tokens.
    Returns the masked string; never raises.
    """
    text = _SYNTH_GSTIN_RE.sub("[GSTIN]", text)
    text = _GSTIN_RE.sub("[GSTIN]", text)
    text = _SYNTH_PHONE_RE.sub("[PHONE]", text)
    text = _PHONE_RE.sub("[PHONE]", text)
    text = _DL_RE.sub("[LICENCE]", text)
    return text
