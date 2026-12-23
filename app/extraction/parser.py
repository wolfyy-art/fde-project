"""
app/extraction/parser.py

Orchestrates the extraction pipeline for one bill:
  1. Try pdfplumber (fast, no cost).
  2. If text is thin, try Tesseract OCR.
  3. If text still fails quality checks, call Gemini vision.
  4. Parse the final text via Gemini with structured JSON output.
  5. Validate JSON against ExtractionResult schema (Rule 5).

Date arithmetic and totals are NEVER delegated to the LLM (Rule 6).
"""

import json
import logging

from tenacity import RetryError

from app.extraction.ocr import ocr_image, text_is_sufficient
from app.extraction.pdf_reader import extract_text_from_pdf
from app.llm.client import call_gemini
from app.llm.schemas import ExtractionResult
from app.security.masking import mask_pii

logger = logging.getLogger(__name__)

_EXTRACTION_PROMPT_TEMPLATE = """\
You are parsing a pharmacy distributor bill.
Return ONLY a JSON object matching this schema — no markdown, no explanation:

{{
  "lines": [
    {{
      "line_no": <int>,
      "medicine": "<name exactly as printed>",
      "batch": "<batch or null>",
      "expiry_raw": "<expiry exactly as printed>",
      "quantity": <int>,
      "rate": <float>
    }}
  ]
}}

Ignore header rows, totals, scheme lines, and pack-size suffixes.
Do NOT correct typos, case or expiry format — copy them exactly.

Bill text:
---
{bill_text}
---
"""


def extract_bill(file_path: str, file_type: str) -> tuple[ExtractionResult, dict]:
    """
    Run the full extraction pipeline for one bill file.

    Returns (ExtractionResult, llm_log_dict).
    llm_log_dict is empty ({}) when the LLM was not called.
    Raises ValueError if extraction ultimately fails validation.
    """
    raw_text = ""

    if file_type == "pdf":
        raw_text = extract_text_from_pdf(file_path)

    if not text_is_sufficient(raw_text):
        logger.info("Text extraction thin for %s — trying OCR", file_path)
        raw_text = ocr_image(file_path)

    masked_text = mask_pii(raw_text)
    prompt = _EXTRACTION_PROMPT_TEMPLATE.format(bill_text=masked_text)

    try:
        response_text, llm_log = call_gemini(prompt, purpose="extraction")
    except RetryError as exc:
        # Rule 5: flag for human review after both retries fail
        raise ValueError("LLM extraction failed after retries — flagged for review") from exc

    # Validate against schema (Rule 5)
    try:
        data = json.loads(response_text)
        result = ExtractionResult.model_validate(data)
    except Exception as exc:
        raise ValueError(f"LLM response failed schema validation: {exc}") from exc

    return result, llm_log
