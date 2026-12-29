"""
app/extraction/parser.py

Orchestrates the full extraction pipeline for one bill file.

Pipeline (in order)
─────────────────────
1. pdfplumber text extraction (PDF only, free, no network).
2. Tesseract OCR with preprocessing (photos and image-only PDFs).
3. Deterministic invoice metadata extraction (invoice number, date).
4. Gemini text-extraction call — structured JSON from the masked raw text.
5. Vision fallback (G14) when text/OCR is insufficient or text extraction fails.
6. Validate JSON response against ExtractionResult schema (Rule 5).
7. On any failure: return ExtractionOutcome(needs_review=True) so unvalidated
   rows are never saved as correct (G13).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.extraction.ocr import ocr_image, text_is_sufficient
from app.extraction.pdf_reader import extract_text_from_pdf
from app.llm.client import call_gemini, call_gemini_vision
from app.llm.schemas import ExtractionResult
from app.security.masking import mask_pii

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
- Never invent expiry dates, batch numbers, or medicine names.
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
- Never invent expiry dates, batch numbers, or medicine names.
- expiry_raw: copy exactly as printed.
- confidence < 0.8 when text is blurry or ambiguous.
"""

# ── Deterministic invoice metadata regexes ────────────────────────────────────

_INVOICE_NO_RE = re.compile(
    r"(?:invoice|inv|bill)\s*(?:no|num|number|#)?\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,30})",
    re.IGNORECASE,
)
_INVOICE_DATE_RE = re.compile(
    r"(?:date|dated)\s*[:.\-]?\s*(\d{2}[-/]\d{2}[-/]\d{4}|\d{4}[-/]\d{2}[-/]\d{2})",
    re.IGNORECASE,
)


def extract_invoice_metadata(raw_text: str) -> dict[str, str | None]:
    """
    Extract invoice_number and invoice_date (ISO YYYY-MM-DD when parseable)
    from raw bill text using deterministic regexes.
    """
    invoice_number: str | None = None
    invoice_date: str | None = None

    m_inv = _INVOICE_NO_RE.search(raw_text or "")
    if m_inv:
        candidate = m_inv.group(1).strip()
        if candidate.lower() not in {"date", "no", "number"}:
            invoice_number = candidate

    m_date = _INVOICE_DATE_RE.search(raw_text or "")
    if m_date:
        raw_d = m_date.group(1).replace("/", "-")
        parts = raw_d.split("-")
        if len(parts) == 3:
            if len(parts[0]) == 4:
                invoice_date = f"{parts[0]}-{parts[1]}-{parts[2]}"
            elif len(parts[2]) == 4:
                invoice_date = f"{parts[2]}-{parts[1]}-{parts[0]}"

    return {"invoice_number": invoice_number, "invoice_date": invoice_date}


# ── Result container ──────────────────────────────────────────────────────────

@dataclass
class ExtractionOutcome:
    """
    Returned by extract_bill() for every call, success or failure.
    """

    result: ExtractionResult | None
    needs_review: bool
    llm_logs: list[dict[str, Any]] = field(default_factory=list)
    used_vision: bool = False
    error: str = ""
    raw_text: str = ""
    invoice_number: str | None = None
    invoice_date: str | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_llm_response(response_text: str) -> ExtractionResult:
    """
    Strip accidental markdown fences, parse JSON, validate schema.
    Raises ValueError with a descriptive message on any failure.
    """
    text = (response_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if len(lines) > 1 and lines[-1].strip() == "```" else lines[1:])

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM response is not valid JSON: {exc}") from exc

    try:
        return ExtractionResult.model_validate(data)
    except Exception as exc:
        raise ValueError(f"LLM response failed schema validation: {exc}") from exc


def _gemini_vision_call(file_path: str, bill_pk: int | None, client: Any = None) -> tuple[str, dict[str, Any]]:
    """
    Send the bill image/PDF directly to Gemini via the centralized client helper.
    """
    path = Path(file_path)
    mime_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".pdf": "application/pdf",
    }
    mime_type = mime_map.get(path.suffix.lower(), "image/jpeg")
    image_bytes = path.read_bytes()
    return call_gemini_vision(
        image_bytes=image_bytes,
        mime_type=mime_type,
        prompt=_VISION_PROMPT,
        purpose="extraction_vision",
        bill_pk=bill_pk,
        client=client,
    )


# ── Main entry point ──────────────────────────────────────────────────────────

def extract_bill(
    file_path: str,
    file_type: str,         # "pdf" | "photo"
    bill_pk: int | None = None,
    *,
    client: Any = None,
) -> ExtractionOutcome:
    """
    Run the full extraction pipeline for one bill file.
    Always returns an ExtractionOutcome.  When needs_review is True,
    result is None and callers MUST NOT persist unvalidated rows (G13).
    """
    llm_logs: list[dict[str, Any]] = []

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

    meta = extract_invoice_metadata(raw_text)
    masked_raw = mask_pii(raw_text)
    text_sufficient = text_is_sufficient(raw_text)

    # ── Step 3: Gemini text-extraction call ───────────────────────────────────
    if text_sufficient:
        prompt = _TEXT_PROMPT.format(bill_text=masked_raw)
        try:
            if client is not None:
                response_text, log = call_gemini(
                    prompt, purpose="extraction", bill_pk=bill_pk,
                    response_mime_type="application/json", client=client,
                )
            else:
                response_text, log = call_gemini(prompt, purpose="extraction", bill_pk=bill_pk)
            llm_logs.append(log)
        except Exception as exc:
            err_log = getattr(exc, "llm_log", None)
            if err_log:
                llm_logs.append(err_log)
            error = f"LLM text-extraction failed after retries: {exc}"
            logger.warning(error)
            text_sufficient = False

        if text_sufficient:
            try:
                result = _parse_llm_response(response_text)
                logger.info("Extraction ok — %d lines from %s", len(result.lines), file_path)
                return ExtractionOutcome(
                    result=result,
                    needs_review=False,
                    llm_logs=llm_logs,
                    used_vision=False,
                    raw_text=masked_raw,
                    invoice_number=meta["invoice_number"],
                    invoice_date=meta["invoice_date"],
                )
            except ValueError as exc:
                error = f"Schema validation failed on text path: {exc}"
                logger.warning(error)

    # ── Step 4: Gemini vision fallback (G14) ──────────────────────────────────
    logger.info("Using vision model for %s (text_sufficient=%s)", file_path, text_sufficient)
    try:
        if client is not None:
            response_text, log = _gemini_vision_call(file_path, bill_pk, client=client)
        else:
            response_text, log = _gemini_vision_call(file_path, bill_pk)
        llm_logs.append(log)
    except Exception as exc:
        err_log = getattr(exc, "llm_log", None)
        if err_log:
            llm_logs.append(err_log)
        error = f"Gemini vision call failed: {exc}"
        logger.warning(error)
        return ExtractionOutcome(
            result=None,
            needs_review=True,
            llm_logs=llm_logs,
            used_vision=True,
            error=error,
            raw_text=masked_raw,
            invoice_number=meta["invoice_number"],
            invoice_date=meta["invoice_date"],
        )

    try:
        result = _parse_llm_response(response_text)
        logger.info("Vision extraction ok — %d lines from %s", len(result.lines), file_path)
        return ExtractionOutcome(
            result=result,
            needs_review=False,
            llm_logs=llm_logs,
            used_vision=True,
            raw_text=masked_raw,
            invoice_number=meta["invoice_number"],
            invoice_date=meta["invoice_date"],
        )
    except ValueError as exc:
        error = f"Schema validation failed on vision path: {exc}"
        logger.warning(error)
        return ExtractionOutcome(
            result=None,
            needs_review=True,
            llm_logs=llm_logs,
            used_vision=True,
            error=error,
            raw_text=masked_raw,
            invoice_number=meta["invoice_number"],
            invoice_date=meta["invoice_date"],
        )
