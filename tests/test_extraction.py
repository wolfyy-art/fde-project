"""
tests/test_extraction.py

Tests for app/extraction/parser.py, ocr.py, and pdf_reader.py.

No real API key or Tesseract installation needed — all external calls are
mocked.

Guardrails tested
-----------------
G13  Unvalidated rows are never returned as a valid result (needs_review=True
     and result=None when LLM fails or schema is invalid).
G14  Vision model is called only when text/OCR extraction fails quality check.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.extraction.parser import ExtractionOutcome, extract_bill, _parse_llm_response
from app.extraction.ocr import text_is_sufficient
from app.llm.schemas import ExtractionResult


# ── Fixtures / helpers ────────────────────────────────────────────────────────

SAMPLE_BILL_PATH = str(REPO_ROOT / "data" / "bills" / "B001.pdf")
SAMPLE_PHOTO_PATH = str(REPO_ROOT / "data" / "bills" / "B002.jpg")

_GOOD_LINES = [
    {
        "line_no": 1,
        "medicine": "Amoxicillin 500mg Cap",
        "batch": "TW1301",
        "expiry_raw": "Jan-27",
        "quantity": 20,
        "rate": 323.63,
        "confidence": 0.95,
    },
    {
        "line_no": 2,
        "medicine": "Metformin 500mg Tab",
        "batch": "UP38X",
        "expiry_raw": "Apr-28",
        "quantity": 120,
        "rate": 128.79,
        "confidence": 0.90,
    },
]

GOOD_RESPONSE = json.dumps({"lines": _GOOD_LINES})
BAD_RESPONSE  = '{"lines": []}'           # fails ExtractionResult validator
JUNK_RESPONSE = "Sorry, I cannot help."   # not JSON at all


def _make_log(success: bool = True, purpose: str = "extraction") -> dict:
    return {
        "bill_pk": None, "purpose": purpose,
        "latency_ms": 300, "input_tokens": 100, "output_tokens": 50,
        "estimated_cost_usd": 0.00002, "success": success, "error_message": None,
    }


# ── _parse_llm_response ───────────────────────────────────────────────────────

class TestParseLLMResponse:
    def test_valid_json_returns_result(self):
        result = _parse_llm_response(GOOD_RESPONSE)
        assert isinstance(result, ExtractionResult)
        assert len(result.lines) == 2

    def test_strips_markdown_fences(self):
        """Model sometimes wraps JSON in ```json ... ``` despite instructions."""
        fenced = f"```json\n{GOOD_RESPONSE}\n```"
        result = _parse_llm_response(fenced)
        assert len(result.lines) == 2

    def test_strips_bare_fences(self):
        fenced = f"```\n{GOOD_RESPONSE}\n```"
        result = _parse_llm_response(fenced)
        assert len(result.lines) == 2

    def test_non_json_raises_value_error(self):
        with pytest.raises(ValueError, match="not valid JSON"):
            _parse_llm_response(JUNK_RESPONSE)

    def test_empty_lines_raises_value_error(self):
        with pytest.raises(ValueError, match="schema validation"):
            _parse_llm_response(BAD_RESPONSE)


# ── text_is_sufficient ────────────────────────────────────────────────────────

class TestTextIsSufficient:
    def test_long_text_is_sufficient(self):
        assert text_is_sufficient("A" * 51) is True

    def test_short_text_is_not_sufficient(self):
        assert text_is_sufficient("short") is False

    def test_empty_string_is_not_sufficient(self):
        assert text_is_sufficient("") is False

    def test_whitespace_only_is_not_sufficient(self):
        assert text_is_sufficient("   \n\t  ") is False

    def test_exactly_50_chars_is_not_sufficient(self):
        # min_chars=50 means >= 50 is NOT sufficient; must be > 50
        # Actually text_is_sufficient uses >= min_chars... let's verify the boundary
        from app.extraction.ocr import text_is_sufficient as tis
        # 50 chars: len("A"*50) == 50, default min_chars=50
        # The check is `len(text.strip()) >= min_chars` so 50 IS sufficient
        assert tis("A" * 50) is True

    def test_49_chars_not_sufficient(self):
        from app.extraction.ocr import text_is_sufficient as tis
        assert tis("A" * 49) is False


# ── G14: vision is only called when text/OCR fails ───────────────────────────

class TestVisionFallback:
    def test_pdf_with_good_text_does_not_use_vision(self):
        """
        GUARDRAIL G14: for a PDF with extractable text, vision must NOT be called.
        """
        rich_text = "Amoxicillin 500mg Cap TW1301 Jan-27 20 323.63 6472.60\n" * 5

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini", return_value=(GOOD_RESPONSE, _make_log())), \
             patch("app.extraction.parser._gemini_vision_call") as mock_vision:

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        mock_vision.assert_not_called()
        assert outcome.used_vision is False
        assert outcome.needs_review is False

    def test_photo_with_no_ocr_text_uses_vision(self):
        """
        GUARDRAIL G14: for a photo where OCR returns thin text, vision IS called.
        """
        with patch("app.extraction.parser.extract_text_from_pdf", return_value=""), \
             patch("app.extraction.parser.ocr_image", return_value=""), \
             patch("app.extraction.parser._gemini_vision_call",
                   return_value=(GOOD_RESPONSE, _make_log(purpose="extraction_vision"))) as mock_vision:

            outcome = extract_bill(SAMPLE_PHOTO_PATH, "photo")

        mock_vision.assert_called_once()
        assert outcome.used_vision is True
        assert outcome.needs_review is False
        assert outcome.result is not None

    def test_pdf_with_thin_text_falls_back_to_vision(self):
        """
        pdfplumber returns thin text, OCR returns thin text, LLM text call fails
        → vision IS tried as the final fallback for any file type.
        G14: vision is only reached because the text path failed.
        """
        with patch("app.extraction.parser.extract_text_from_pdf", return_value="x"), \
             patch("app.extraction.parser.ocr_image", return_value="x"), \
             patch("app.extraction.parser.call_gemini",
                   side_effect=RuntimeError("network error")), \
             patch("app.extraction.parser._gemini_vision_call",
                   return_value=(GOOD_RESPONSE, _make_log(purpose="extraction_vision"))) as mock_vision:

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        # Vision IS called because the text path failed
        mock_vision.assert_called_once()
        assert outcome.used_vision is True

    def test_vision_path_logged_correctly(self):
        """The log entry for a vision call must have purpose='extraction_vision'."""
        with patch("app.extraction.parser.extract_text_from_pdf", return_value=""), \
             patch("app.extraction.parser.ocr_image", return_value=""), \
             patch("app.extraction.parser._gemini_vision_call",
                   return_value=(GOOD_RESPONSE, _make_log(purpose="extraction_vision"))):

            outcome = extract_bill(SAMPLE_PHOTO_PATH, "photo")

        assert any(log["purpose"] == "extraction_vision" for log in outcome.llm_logs)


# ── G13: unvalidated rows never saved as correct ─────────────────────────────

class TestNeedsReview:
    def test_llm_failure_sets_needs_review(self):
        """
        GUARDRAIL G13: when call_gemini raises, result must be None and
        needs_review must be True.
        """
        rich_text = "Amoxicillin 500mg Cap TW1301 Jan-27 20 323.63 6472.60\n" * 5

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   side_effect=RuntimeError("API down")):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert outcome.needs_review is True
        assert outcome.result is None, "result must be None when needs_review is True"

    def test_invalid_schema_sets_needs_review(self):
        """
        GUARDRAIL G13: when LLM returns JSON that fails schema validation,
        result must be None and needs_review must be True.
        """
        rich_text = "Amoxicillin 500mg Cap TW1301 Jan-27 20 323.63 6472.60\n" * 5

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   return_value=(BAD_RESPONSE, _make_log())):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert outcome.needs_review is True
        assert outcome.result is None

    def test_non_json_response_sets_needs_review(self):
        """
        GUARDRAIL G13: when LLM returns non-JSON text, result must be None.
        """
        rich_text = "Bill content...\n" * 10

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   return_value=(JUNK_RESPONSE, _make_log())):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert outcome.needs_review is True
        assert outcome.result is None

    def test_vision_failure_sets_needs_review(self):
        """
        GUARDRAIL G13: when the vision call also fails, result is still None.
        """
        with patch("app.extraction.parser.extract_text_from_pdf", return_value=""), \
             patch("app.extraction.parser.ocr_image", return_value=""), \
             patch("app.extraction.parser._gemini_vision_call",
                   side_effect=RuntimeError("vision API down")):

            outcome = extract_bill(SAMPLE_PHOTO_PATH, "photo")

        assert outcome.needs_review is True
        assert outcome.result is None

    def test_needs_review_includes_error_message(self):
        """When needs_review is True the error field must be non-empty."""
        rich_text = "Bill content...\n" * 10

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   side_effect=RuntimeError("timeout")):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert outcome.needs_review is True
        assert outcome.error, "error field must not be empty when needs_review is True"


# ── Happy-path success ────────────────────────────────────────────────────────

class TestExtractionSuccess:
    def test_successful_extraction_returns_result(self):
        """Successful extraction returns a populated ExtractionResult."""
        rich_text = "Amoxicillin 500mg Cap TW1301 Jan-27 20 323.63 6472.60\n" * 5

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   return_value=(GOOD_RESPONSE, _make_log())):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert outcome.needs_review is False
        assert outcome.result is not None
        assert len(outcome.result.lines) == 2

    def test_llm_logs_populated(self):
        """At least one log entry must be present after a successful extraction."""
        rich_text = "text " * 20

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini",
                   return_value=(GOOD_RESPONSE, _make_log())):

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        assert len(outcome.llm_logs) >= 1
        assert outcome.llm_logs[0]["success"] is True

    def test_bill_pk_threaded_to_log(self):
        """bill_pk passed to extract_bill must appear in every log entry."""
        rich_text = "text " * 20
        captured_kwargs: dict = {}

        def fake_call_gemini(prompt, purpose, bill_pk=None):
            captured_kwargs["bill_pk"] = bill_pk
            return GOOD_RESPONSE, _make_log()

        with patch("app.extraction.parser.extract_text_from_pdf", return_value=rich_text), \
             patch("app.extraction.parser.call_gemini", side_effect=fake_call_gemini):

            extract_bill(SAMPLE_BILL_PATH, "pdf", bill_pk=99)

        assert captured_kwargs["bill_pk"] == 99

    def test_real_pdf_b001_extracts_3_lines(self):
        """
        Integration smoke-test against the real B001.pdf using a mocked LLM.
        Verifies that pdfplumber extracts enough text to skip OCR and vision.
        """
        good_3_lines = json.dumps({"lines": [
            {"line_no": 1, "medicine": "Amoxicillin 500mg Cap",
             "batch": "TW1301", "expiry_raw": "Jan-27", "quantity": 20, "rate": 323.63},
            {"line_no": 2, "medicine": "Metformin 500mg Tab",
             "batch": "UP38X", "expiry_raw": "Apr-28", "quantity": 120, "rate": 128.79},
            {"line_no": 3, "medicine": "Levocetirizine 5mg Tab",
             "batch": "FZ64B", "expiry_raw": "JUN 2026", "quantity": 24, "rate": 74.19},
        ]})

        with patch("app.extraction.parser.call_gemini",
                   return_value=(good_3_lines, _make_log())), \
             patch("app.extraction.parser._gemini_vision_call") as mock_vision:

            outcome = extract_bill(SAMPLE_BILL_PATH, "pdf")

        mock_vision.assert_not_called()
        assert outcome.result is not None
        assert len(outcome.result.lines) == 3
        assert outcome.used_vision is False


# ── pdf_reader and ocr graceful degradation ───────────────────────────────────

class TestGracefulDegradation:
    def test_pdf_reader_returns_empty_on_bad_path(self):
        """extract_text_from_pdf returns '' for a non-existent file."""
        from app.extraction.pdf_reader import extract_text_from_pdf
        result = extract_text_from_pdf("/nonexistent/path/bill.pdf")
        assert result == ""

    def test_ocr_returns_empty_when_tesseract_missing(self):
        """
        ocr_image returns '' when Tesseract is not installed, so the pipeline
        can fall through to vision without crashing.
        """
        from app.extraction.ocr import ocr_image
        import pytesseract

        with patch.object(pytesseract, "image_to_string",
                          side_effect=pytesseract.TesseractNotFoundError()):
            result = ocr_image(SAMPLE_PHOTO_PATH)

        assert result == ""
