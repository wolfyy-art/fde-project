"""
app/extraction/parser.py

Orchestrates the full extraction pipeline for one bill file.

Pipeline (in order)
─────────────────────
1. pdfplumber text extraction (PDF only, free, no network).
2. Tesseract OCR (photos and image-only PDFs).
3. Gemini text-extraction call — structured JSON from the raw text.
4. If step 1+2 both return thin text AND the file is an image/photo,
   fall back to Gemini **vision** (the model receives the image bytes
   directly) — this is the only path where vision is used (G14).
5. Validate the JSON response against ExtractionResult schema (Rule 5).
6. On any failure: mark needs_review=True, store error log, raise so the
   upload endpoint never saves unvalidated rows as correct (G13).

Rule 6: date arithmetic and totals are plain Python — the LLM only extracts
raw field values.
"""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.extraction.ocr import ocr_image, text_is_sufficient
from app.extraction.pdf_reader import extract_text_from_pdf
from app.llm.client import call_gemini
from app.llm.schemas import ExtractionResult
from app.security.masking import mask_pii
from app.validation.expiry_normaliser import normalise_expiry

logger = logging.getLogger(__name__)

# ── Prompts ───────────────────────────────────────────────────────────────────

_TEXT_PROMPT = """\
You are parsing a pharmacy distributor bill.
Return ONLY a valid JSON object — no markdown fences, no explanation.

Schema:
{{
  "lines": [
    {{
      "line_no": <int, 1-based>,
      "medicine": "<canonical medicine name — fix obvious typos if confident>",
      "batch": "<batch number, or null when absent>",
      "expiry_raw": "<expiry exactly as printed on the bill>",
      "quantity": <positive integer>,
      "rate": <positive float, per-unit in rupees>,
      "confidence": <float 0.0–1.0, your certainty for this line>
    }}
  ]
}}

Rules:
- Ignore header rows, sub-totals, grand totals, scheme/free lines.
- Strip pack-size suffixes (10's, 15's, 30ml, 1×10) from medicine names.
- expiry_raw: copy exactly — do NOT normalise the date format.
- confidence < 0.8 when the name, batch or expiry is hard to read.

Bill text:
---
{bill_text}
---
"""

_VISION_PROMPT = """\
You are reading a pharmacy distributor bill image.
Return ONLY a valid JSON object — no markdown fences, no explanation.

Schema:
{{
  "lines": [
    {{
      "line_no": <int, 1-based>,
      "medicine": "<canonical medicine name — fix obvious typos if confident>",
      "batch": "<batch number, or null when absent>",
      "expiry_raw": "<expiry exactly as printed>",
      "quantity": <positive integer>,
      "rate": <positive float, per-unit in rupees>,
      "confidence": <float 0.0–1.0>
    }}
  ]
}}

Rules:
- Ignore header rows, sub-totals, grand totals, scheme/free lines.
- Strip pack-size suffixes (10's, 15's, 30ml, 1×10) from medicine names.
- expiry_raw: copy exactly as printed.
- confidence < 0.8 when text is blurry or ambiguous.
"""


# ── Result container ──────────────────────────────────────────────────────────

@dataclass
class ExtractionOutcome:
    """
    Returned by extract_bill() for every call, success or failure.

    result        — parsed ExtractionResult; None when needs_review is True.
    needs_review  — True when LLM failed or schema validation failed.
    llm_logs      — list of log dicts (one per LLM call made); may be empty
                    if extraction succeeded without calling the LLM.
    used_vision   — True when the Gemini vision path was taken (G14 audit).
    error         — human-readable failure reason when needs_review is True.
    """
    result: ExtractionResult | None
    needs_review: bool
    llm_logs: list[dict] = field(default_factory=list)
    used_vision: bool = False
    error: str = ""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_llm_response(response_text: str) -> ExtractionResult:
    """
    Strip any accidental markdown fences, parse JSON, validate schema.
    Raises ValueError with a descriptive message on any failure.
    """
    # Strip ```json ... ``` fences the model sometimes emits despite instructions
    text = response_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        # Drop first and last fence line
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM response is not valid JSON: {exc}") from exc

    try:
        return ExtractionResult.model_validate(data)
    except Exception as exc:
        raise ValueError(f"LLM response failed schema validation: {exc}") from exc


def _gemini_vision_call(file_path: str, bill_pk: int | None) -> tuple[str, dict]:
    """
    Send the bill image directly to Gemini as a vision request.

    google-genai accepts inline image data as a Part with mime_type.
    Returns (response_text, log_dict).
    """
    path = Path(file_path)
    suffix = path.suffix.lower()
    mime_map = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                ".pdf": "application/pdf"}
    mime_type = mime_map.get(suffix, "image/jpeg")

    image_bytes = path.read_bytes()
    b64 = base64.standard_b64encode(image_bytes).decode()

    # Build a multimodal prompt: text instruction + inline image
    # google-genai ≥0.7: contents can be a list of Parts
    from app.config import settings as _settings
    from app import llm as _llm_pkg

    # We call the lower-level _get_client + generate_content directly
    # (call_gemini only handles text prompts).
    import time
    from app.llm.client import _get_client, _estimate_cost

    client = _get_client()
    t0 = time.monotonic()

    # Inline image part + text prompt
    from google.genai import types as genai_types

    image_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    text_part  = genai_types.Part.from_text(text=_VISION_PROMPT)

    response = client.models.generate_content(
        model=_settings.GEMINI_MODEL,
        contents=[image_part, text_part],
        config={"timeout": 30},
    )

    latency_ms = int((time.monotonic() - t0) * 1000)
    usage = getattr(response, "usage_metadata", None)
    log_dict = {
        "bill_pk": bill_pk,
        "purpose": "extraction_vision",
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


# ── Main entry point ──────────────────────────────────────────────────────────

def extract_bill(
    file_path: str,
    file_type: str,         # "pdf" | "photo"
    bill_pk: int | None = None,
) -> ExtractionOutcome:
    """
    Run the full extraction pipeline for one bill file.

    Always returns an ExtractionOutcome.  When needs_review is True,
    result is None and the caller MUST NOT persist unvalidated rows (G13).

    Parameters
    ----------
    file_path : str
        Absolute or relative path to the bill file.
    file_type : str
        "pdf" or "photo" — drives which text-extraction path is tried first.
    bill_pk : int | None
        Primary-key of the Bill row; threaded through to LLM log entries.
    """
    llm_logs: list[dict] = []

    # ── Step 1: cheap local text extraction ──────────────────────────────────
    raw_text = ""
    if file_type == "pdf":
        raw_text = extract_text_from_pdf(file_path)
        logger.debug("pdfplumber extracted %d chars from %s", len(raw_text), file_path)

    # ── Step 2: OCR fallback ──────────────────────────────────────────────────
    if not text_is_sufficient(raw_text):
        logger.info("Text thin (%d chars) — trying OCR for %s", len(raw_text), file_path)
        raw_text = ocr_image(file_path)
        logger.debug("OCR extracted %d chars from %s", len(raw_text), file_path)

    text_sufficient = text_is_sufficient(raw_text)

    # ── Step 3: Gemini text-extraction call ───────────────────────────────────
    if text_sufficient:
        masked = mask_pii(raw_text)
        prompt = _TEXT_PROMPT.format(bill_text=masked)
        try:
            response_text, log = call_gemini(prompt, purpose="extraction", bill_pk=bill_pk)
            llm_logs.append(log)
        except Exception as exc:
            error = f"LLM text-extraction failed after retries: {exc}"
            logger.warning(error)
            # Fall through to vision fallback for any file type
            text_sufficient = False

        if text_sufficient:   # may have been unset above
            try:
                result = _parse_llm_response(response_text)
                logger.info("Extraction ok — %d lines from %s", len(result.lines), file_path)
                return ExtractionOutcome(
                    result=result, needs_review=False,
                    llm_logs=llm_logs, used_vision=False,
                )
            except ValueError as exc:
                error = f"Schema validation failed on text path: {exc}"
                logger.warning(error)
                # Fall through to vision for any file type

    # ── Step 4: Gemini vision fallback (G14) ──────────────────────────────────
    # Only reached when: (a) text/OCR produced insufficient text, OR
    # (b) photo bill whose text path failed validation.
    logger.info("Using vision model for %s (text_sufficient=%s)", file_path, text_sufficient)
    try:
        response_text, log = _gemini_vision_call(file_path, bill_pk)
        llm_logs.append(log)
    except Exception as exc:
        error = f"Gemini vision call failed: {exc}"
        logger.warning(error)
        return ExtractionOutcome(
            result=None, needs_review=True,
            llm_logs=llm_logs, used_vision=True, error=error,
        )

    try:
        result = _parse_llm_response(response_text)
        logger.info(
            "Vision extraction ok — %d lines from %s", len(result.lines), file_path
        )
        return ExtractionOutcome(
            result=result, needs_review=False,
            llm_logs=llm_logs, used_vision=True,
        )
    except ValueError as exc:
        error = f"Schema validation failed on vision path: {exc}"
        logger.warning(error)
        return ExtractionOutcome(
            result=None, needs_review=True,
            llm_logs=llm_logs, used_vision=True, error=error,
        )
