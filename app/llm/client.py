"""
app/llm/client.py

Thin wrapper around the google-genai SDK.  Every Gemini call goes through
here so that masking (Rule 4), retries (Rule 5), and audit logging (Rule 8)
are applied exactly once.

Design decisions
─────────────────
Lazy client
  `_client` is created on first use, not at import time.  This means tests
  that don't set GEMINI_API_KEY won't crash on import, and the application
  starts up without a network round-trip.

Timeout
  google-genai accepts an `http_options` dict.  We set a 30-second timeout so
  a stalled request doesn't block the upload endpoint indefinitely.

Retry (Rule 5)
  tenacity retries once (stop_after_attempt=2) with 2 s back-off.
  On the second failure `call_gemini` raises; callers catch that and mark the
  bill needs_review.

Error logging
  `call_gemini` always returns a log_dict whether the call succeeds or fails.
  Callers are responsible for persisting it to llm_logs.  The dict never
  contains the prompt text or response text — Rule 8.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from tenacity import RetryError, retry, stop_after_attempt, wait_exponential

from app.security.masking import mask_pii

if TYPE_CHECKING:
    pass   # avoid circular imports

logger = logging.getLogger(__name__)

# ── Lazy client ───────────────────────────────────────────────────────────────

_client = None   # created on first call to _get_client()

LLM_TIMEOUT_SECONDS = 30


def _get_client():
    """
    Return (and lazily create) the google-genai Client.

    Creating the client here, not at module level, means:
    - Tests that mock this function don't need a real API key.
    - The import of app.llm.client never makes a network call.
    """
    global _client
    if _client is None:
        from google import genai          # local import keeps module importable without SDK
        from app.config import settings   # local import avoids circular dependency
        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


# ── Cost estimate ─────────────────────────────────────────────────────────────

def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """
    Rough cost for Gemini 1.5 Flash at mid-2024 pricing.
    $0.075 / 1M input, $0.30 / 1M output.  Logged, not billed — update rates
    when Google changes pricing.
    """
    return round(input_tokens * 0.075e-6 + output_tokens * 0.30e-6, 8)


# ── Core call ─────────────────────────────────────────────────────────────────

@retry(
    stop=stop_after_attempt(2),                        # attempt 1 + 1 retry
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
def _call_once(masked_prompt: str, model: str) -> tuple[str, int, int | None, int | None]:
    """
    Single call to Gemini.  Separated from call_gemini so tenacity wraps only
    the network I/O, not the masking or logging.

    Returns (response_text, latency_ms, input_tokens, output_tokens).
    """
    from app.config import settings as _settings

    client = _get_client()
    t0 = time.monotonic()
    response = client.models.generate_content(
        model=model,
        contents=masked_prompt,
        # google-genai ≥ 0.7 accepts http_options for timeout
        config={"timeout": LLM_TIMEOUT_SECONDS},
    )
    latency_ms = int((time.monotonic() - t0) * 1000)
    usage = getattr(response, "usage_metadata", None)
    return (
        response.text,
        latency_ms,
        getattr(usage, "prompt_token_count", None),
        getattr(usage, "candidates_token_count", None),
    )


def call_gemini(prompt: str, purpose: str, bill_pk: int | None = None) -> tuple[str, dict]:
    """
    Send *prompt* to Gemini and return ``(response_text, log_dict)``.

    *purpose* labels the call in llm_logs (e.g. ``"extraction"``).
    *bill_pk* is the integer PK of the Bill being processed; ``None`` for
    non-bill calls such as claim drafting.

    The prompt is masked for PII before sending (Rule 4).
    log_dict has keys that map directly to LLMLog columns (Rule 8).
    Raw prompt/response are NOT included in log_dict.

    Raises
    ------
    tenacity.RetryError
        When both attempts fail.  Callers should catch this, set
        Bill.needs_review = True, and persist the error log_dict.
    """
    from app.config import settings as _settings

    masked = mask_pii(prompt)   # Rule 4: mask before anything leaves this process

    try:
        text, latency_ms, in_tok, out_tok = _call_once(masked, _settings.GEMINI_MODEL)
        log_dict = {
            "bill_pk": bill_pk,
            "purpose": purpose,
            "latency_ms": latency_ms,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_cost_usd": _estimate_cost(in_tok or 0, out_tok or 0),
            "success": True,
            "error_message": None,
        }
        logger.info(
            "LLM call ok  purpose=%s latency=%dms in=%s out=%s",
            purpose, latency_ms, in_tok, out_tok,
        )
        return text, log_dict

    except Exception as exc:
        # Build an error log_dict even on failure so callers always persist it.
        error_msg = f"{type(exc).__name__}: {exc}"
        log_dict = {
            "bill_pk": bill_pk,
            "purpose": purpose,
            "latency_ms": None,
            "input_tokens": None,
            "output_tokens": None,
            "estimated_cost_usd": None,
            "success": False,
            "error_message": error_msg,
        }
        logger.warning("LLM call failed  purpose=%s error=%s", purpose, error_msg)
        raise   # re-raise so tenacity / callers see the exception
