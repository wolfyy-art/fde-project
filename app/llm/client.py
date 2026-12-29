"""
app/llm/client.py

Thin wrapper around the google-genai SDK.  Every Gemini call goes through
here so that masking (Rule 4), retries (Rule 5), timeouts, and audit logging
(Rule 8) are applied exactly once.

Design decisions
─────────────────
Lazy & injectable client
  `_client` is created on first use, not at import time.  Tests may pass an
  explicit `client=` object or patch `_get_client` without needing a real key.

Timeout
  google-genai ≥ 0.7 configures timeouts via `http_options=HttpOptions(timeout=ms)`
  on `GenerateContentConfig`, NOT a top-level `timeout` field.

Retry (Rule 5)
  tenacity retries once (stop_after_attempt=2) with short exponential back-off.

Error logging
  When a call fails, the error `log_dict` is attached to the raised exception
  as `exc.llm_log` so callers can always persist it in `llm_logs`. Raw prompt
  and response texts are NEVER included in `log_dict` (Rule 8).
"""

from __future__ import annotations

import logging
import time
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

from app.security.masking import mask_pii

logger = logging.getLogger(__name__)

# ── Lazy client ───────────────────────────────────────────────────────────────

_client: Any = None
LLM_TIMEOUT_SECONDS = 30


def _get_client() -> Any:
    """
    Return (and lazily create) the google-genai Client.

    Creating the client here, not at module level, means:
    - Tests that mock this function don't need a real API key.
    - Importing app.llm.client never makes a network call.
    """
    global _client
    if _client is None:
        from google import genai

        from app.config import settings

        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


def reset_client() -> None:
    """Reset the cached client (useful in tests)."""
    global _client
    _client = None


# ── Cost estimate ─────────────────────────────────────────────────────────────

def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """
    Rough estimate for logging (USD). Not billed; update when pricing changes.
    """
    return round(input_tokens * 0.10e-6 + output_tokens * 0.40e-6, 8)


def _build_config(
    timeout_seconds: int,
    response_mime_type: str | None = None,
    response_schema: Any = None,
) -> dict[str, Any]:
    """
    Build a GenerateContentConfig-compatible dict for google-genai.
    Uses `http_options={"timeout": ms}` because GenerateContentConfig does not
    accept a top-level `timeout` keyword.
    """
    cfg: dict[str, Any] = {
        "http_options": {"timeout": int(timeout_seconds * 1000)},
    }
    if response_mime_type:
        cfg["response_mime_type"] = response_mime_type
    if response_schema is not None:
        cfg["response_schema"] = response_schema
    return cfg


# ── Core call ─────────────────────────────────────────────────────────────────

@retry(
    stop=stop_after_attempt(2),  # attempt 1 + 1 retry
    wait=wait_exponential(multiplier=1, min=1, max=5),
    reraise=True,
)
def _call_once(
    masked_prompt: str,
    model: str,
    *,
    timeout_seconds: int = LLM_TIMEOUT_SECONDS,
    response_mime_type: str | None = None,
    response_schema: Any = None,
    client: Any = None,
) -> tuple[str, int, int | None, int | None]:
    """
    Single call to Gemini text endpoint.
    Returns (response_text, latency_ms, input_tokens, output_tokens).
    """
    active_client = client if client is not None else _get_client()
    t0 = time.monotonic()
    config = _build_config(
        timeout_seconds=timeout_seconds,
        response_mime_type=response_mime_type,
        response_schema=response_schema,
    )
    response = active_client.models.generate_content(
        model=model,
        contents=masked_prompt,
        config=config,
    )
    latency_ms = int((time.monotonic() - t0) * 1000)
    usage = getattr(response, "usage_metadata", None)
    return (
        response.text or "",
        latency_ms,
        getattr(usage, "prompt_token_count", None),
        getattr(usage, "candidates_token_count", None),
    )


def call_gemini(
    prompt: str,
    purpose: str,
    bill_pk: int | None = None,
    *,
    response_mime_type: str | None = None,
    response_schema: Any = None,
    client: Any = None,
) -> tuple[str, dict[str, Any]]:
    """
    Send *prompt* to Gemini and return ``(response_text, log_dict)``.

    The prompt is masked for PII before sending (Rule 4).
    On failure, attaches ``exc.llm_log = log_dict`` before re-raising so
    callers always persist failed attempts in ``llm_logs`` (Rule 8).
    """
    from app.config import settings as _settings

    masked = mask_pii(prompt)  # Rule 4: mask before anything leaves this process

    try:
        if response_mime_type is None and response_schema is None and client is None:
            text, latency_ms, in_tok, out_tok = _call_once(
                masked,
                _settings.GEMINI_MODEL,
            )
        else:
            text, latency_ms, in_tok, out_tok = _call_once(
                masked,
                _settings.GEMINI_MODEL,
                timeout_seconds=_settings.LLM_TIMEOUT_SECONDS,
                response_mime_type=response_mime_type,
                response_schema=response_schema,
                client=client,
            )
        log_dict: dict[str, Any] = {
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
            "LLM call ok purpose=%s model=%s latency=%dms in=%s out=%s",
            purpose, _settings.GEMINI_MODEL, latency_ms, in_tok, out_tok,
        )
        return text, log_dict

    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"
        log_dict = {
            "bill_pk": bill_pk,
            "purpose": purpose,
            "latency_ms": None,
            "input_tokens": None,
            "output_tokens": None,
            "estimated_cost_usd": None,
            "success": False,
            "error_message": error_msg[:500],
        }
        # Attach so callers can persist the failed call audit record
        try:
            exc.llm_log = log_dict  # type: ignore[attr-defined]
        except Exception:
            pass
        logger.warning("LLM call failed purpose=%s error=%s", purpose, error_msg[:200])
        raise


def call_gemini_vision(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    purpose: str = "extraction_vision",
    bill_pk: int | None = None,
    *,
    client: Any = None,
) -> tuple[str, dict[str, Any]]:
    """
    Send inline image/PDF bytes + prompt to Gemini multimodal endpoint.
    Returns ``(response_text, log_dict)`` and attaches ``exc.llm_log`` on failure.
    """
    from app.config import settings as _settings

    active_client = client if client is not None else _get_client()
    t0 = time.monotonic()

    try:
        from google.genai import types as genai_types

        media_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
        text_part = genai_types.Part.from_text(text=prompt)
        config = _build_config(
            timeout_seconds=_settings.LLM_TIMEOUT_SECONDS,
            response_mime_type="application/json",
        )
        response = active_client.models.generate_content(
            model=_settings.GEMINI_MODEL,
            contents=[media_part, text_part],
            config=config,
        )
        latency_ms = int((time.monotonic() - t0) * 1000)
        usage = getattr(response, "usage_metadata", None)
        in_tok = getattr(usage, "prompt_token_count", None)
        out_tok = getattr(usage, "candidates_token_count", None)
        log_dict: dict[str, Any] = {
            "bill_pk": bill_pk,
            "purpose": purpose,
            "latency_ms": latency_ms,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_cost_usd": _estimate_cost(in_tok or 0, out_tok or 0),
            "success": True,
            "error_message": None,
        }
        return response.text or "", log_dict

    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"
        log_dict = {
            "bill_pk": bill_pk,
            "purpose": purpose,
            "latency_ms": None,
            "input_tokens": None,
            "output_tokens": None,
            "estimated_cost_usd": None,
            "success": False,
            "error_message": error_msg[:500],
        }
        try:
            exc.llm_log = log_dict  # type: ignore[attr-defined]
        except Exception:
            pass
        logger.warning("LLM vision call failed purpose=%s error=%s", purpose, error_msg[:200])
        raise
