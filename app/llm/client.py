"""
app/llm/client.py

Thin wrapper around the google-genai SDK.  All Gemini calls go through here
so that logging (Rule 8), masking (Rule 4) and retry logic (Rule 5) are
applied consistently and never duplicated in callers.
"""

import time

from google import genai
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings
from app.security.masking import mask_pii

# Client is module-level; genai manages its own connection pool.
_client = genai.Client(api_key=settings.GEMINI_API_KEY)


@retry(
    stop=stop_after_attempt(2),     # Rule 5: retry once, then flag for review
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
def call_gemini(prompt: str, purpose: str) -> tuple[str, dict]:
    """
    Send *prompt* to Gemini and return (response_text, log_dict).

    *purpose* is a short label (e.g. "extraction") written to the LLM log
    so we can filter logs by use-case without storing the prompt itself.

    The prompt is masked for PII before sending (Rule 4).
    log_dict contains fields ready to insert into LLMLog (Rule 8).
    """
    masked_prompt = mask_pii(prompt)
    t0 = time.monotonic()

    response = _client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=masked_prompt,
    )

    latency_ms = int((time.monotonic() - t0) * 1000)
    usage = getattr(response, "usage_metadata", None)

    log_dict = {
        "purpose": purpose,
        "latency_ms": latency_ms,
        "input_tokens": getattr(usage, "prompt_token_count", None),
        "output_tokens": getattr(usage, "candidates_token_count", None),
        "estimated_cost_usd": _estimate_cost(
            getattr(usage, "prompt_token_count", 0) or 0,
            getattr(usage, "candidates_token_count", 0) or 0,
        ),
        "success": True,
        "error_message": None,
    }

    return response.text, log_dict


def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """
    Very rough cost estimate for Gemini 1.5 Flash pricing.
    Update rates when Google changes pricing; this is logged, not billed.
    Rates: $0.075 / 1M input tokens, $0.30 / 1M output tokens (as of mid-2024).
    """
    return round(input_tokens * 0.075e-6 + output_tokens * 0.30e-6, 8)
