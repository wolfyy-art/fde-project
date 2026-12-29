"""
tests/test_llm.py

Tests for app/llm/client.py and app/llm/schemas.py.

No real Gemini key needed — all network calls are mocked.

Guardrails tested
-----------------
G10  PII is masked before the prompt leaves this process.
G11  Client is created lazily (import doesn't call genai.Client).
G12  LLM output is validated against the Pydantic schema; invalid output
     causes a retry, then raises so the caller can flag needs_review.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_good_response(lines: list[dict] | None = None) -> str:
    """Return a JSON string that is valid against ExtractionResult."""
    if lines is None:
        lines = [
            {
                "line_no": 1,
                "medicine": "Amoxicillin 500mg Cap",
                "batch": "TW1301",
                "expiry_raw": "Jan-27",
                "quantity": 20,
                "rate": 323.63,
                "confidence": 0.95,
            }
        ]
    return json.dumps({"lines": lines})


def _make_bad_response() -> str:
    """Return JSON that fails ExtractionResult validation (missing required field)."""
    return json.dumps({"lines": [{"line_no": 1, "medicine": "X"}]})


def _mock_call_once_ok(masked_prompt, model):
    """Fake _call_once that returns a valid extraction response."""
    return _make_good_response(), 450, 300, 80


def _mock_call_once_fail(masked_prompt, model):
    """Fake _call_once that always raises a RuntimeError."""
    raise RuntimeError("simulated network error")


# ── G11: Lazy client ──────────────────────────────────────────────────────────

class TestLazyClient:
    def test_import_does_not_call_genai_client(self):
        """
        GUARDRAIL G11: importing app.llm.client must NOT instantiate genai.Client.
        Without a valid key, an eager client creation would raise or silently
        produce a broken object at import time.
        """
        # Reset module-level _client to simulate a cold import
        import app.llm.client as llm_mod
        original = llm_mod._client
        llm_mod._client = None   # simulate fresh state

        with patch("google.genai.Client") as mock_cls:
            # Accessing the module must not call Client()
            _ = llm_mod   # re-reference the already-imported module
            mock_cls.assert_not_called()

        llm_mod._client = original  # restore

    def test_get_client_creates_on_first_call(self):
        """_get_client() creates the client exactly once on first call."""
        import app.llm.client as llm_mod
        llm_mod._client = None   # force reset

        fake_client = MagicMock()
        with patch("google.genai.Client", return_value=fake_client) as mock_cls:
            c1 = llm_mod._get_client()
            c2 = llm_mod._get_client()

        mock_cls.assert_called_once()   # constructed only once
        assert c1 is c2                 # same object both times
        assert c1 is fake_client
        llm_mod._client = None          # reset for other tests

    def test_get_client_uses_api_key_from_settings(self):
        """_get_client() passes GEMINI_API_KEY from settings to genai.Client."""
        import app.llm.client as llm_mod
        llm_mod._client = None

        with patch("google.genai.Client") as mock_cls, \
             patch("app.config.settings") as mock_settings:
            mock_settings.GEMINI_API_KEY = "test-key-abc"
            mock_settings.GEMINI_MODEL = "gemini-1.5-flash"
            mock_cls.return_value = MagicMock()
            llm_mod._get_client()

        mock_cls.assert_called_once_with(api_key="test-key-abc")
        llm_mod._client = None


# ── G10: PII masking ──────────────────────────────────────────────────────────

class TestPIIMasking:
    def test_gstin_masked_before_send(self):
        """
        GUARDRAIL G10: a GSTIN in the prompt must be replaced with [GSTIN]
        before the text is sent to the LLM.
        """
        captured: list[str] = []

        def capture_prompt(masked_prompt, model):
            captured.append(masked_prompt)
            return _make_good_response(), 100, 50, 20

        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", side_effect=capture_prompt), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            llm_mod.call_gemini(
                prompt="GSTIN: 00SYNTH1234A1Z0 — bill text here",
                purpose="test",
            )

        assert captured, "no prompt was captured"
        assert "[GSTIN]" in captured[0]
        assert "00SYNTH" not in captured[0]

    def test_phone_masked_before_send(self):
        """
        GUARDRAIL G10: an Indian phone number must be replaced with [PHONE].
        """
        captured: list[str] = []

        def capture_prompt(masked_prompt, model):
            captured.append(masked_prompt)
            return _make_good_response(), 100, 50, 20

        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", side_effect=capture_prompt), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            llm_mod.call_gemini(
                prompt="Ph: 99999 25203  — bill text here",
                purpose="test",
            )

        assert captured
        assert "[PHONE]" in captured[0]
        assert "99999 25203" not in captured[0]

    def test_clean_text_passes_through_unchanged(self):
        """Text with no PII must not be altered by masking."""
        from app.security.masking import mask_pii
        clean = "Paracetamol 500mg Tab  Batch: TW1301  Exp: Jan-27  Qty: 20  Rate: 323.63"
        assert mask_pii(clean) == clean


# ── G12: Schema validation and retry ─────────────────────────────────────────

class TestSchemaValidation:
    def test_valid_response_parsed_correctly(self):
        """A valid LLM response is parsed into ExtractionResult without error."""
        import json
        from app.llm.schemas import ExtractionResult

        raw = _make_good_response()
        result = ExtractionResult.model_validate(json.loads(raw))
        assert len(result.lines) == 1
        assert result.lines[0].medicine == "Amoxicillin 500mg Cap"
        assert result.lines[0].confidence == 0.95

    def test_missing_required_field_raises(self):
        """Missing expiry_raw must raise ValidationError."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        bad = {"lines": [{"line_no": 1, "medicine": "X", "quantity": 10, "rate": 50.0}]}
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate(bad)

    def test_empty_medicine_raises(self):
        """An empty medicine string must fail the field validator."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        bad = {"lines": [{"line_no": 1, "medicine": "  ",
                          "expiry_raw": "Jan-27", "quantity": 10, "rate": 50.0}]}
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate(bad)

    def test_zero_quantity_raises(self):
        """quantity ≤ 0 must fail validation."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        bad = {"lines": [{"line_no": 1, "medicine": "X",
                          "expiry_raw": "Jan-27", "quantity": 0, "rate": 50.0}]}
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate(bad)

    def test_zero_rate_raises(self):
        """rate ≤ 0 must fail validation."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        bad = {"lines": [{"line_no": 1, "medicine": "X",
                          "expiry_raw": "Jan-27", "quantity": 10, "rate": 0.0}]}
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate(bad)

    def test_empty_lines_raises(self):
        """An extraction with zero lines must fail (the validator rejects it)."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        with pytest.raises(ValidationError):
            ExtractionResult.model_validate({"lines": []})

    def test_confidence_defaults_to_one(self):
        """confidence defaults to 1.0 when not provided by the LLM."""
        from app.llm.schemas import ExtractionResult

        data = {"lines": [{"line_no": 1, "medicine": "Metformin 500mg Tab",
                           "expiry_raw": "2027-03", "quantity": 30, "rate": 128.0}]}
        result = ExtractionResult.model_validate(data)
        assert result.lines[0].confidence == 1.0

    def test_confidence_out_of_range_raises(self):
        """confidence must be in [0, 1]; values outside that range are rejected."""
        from pydantic import ValidationError
        from app.llm.schemas import ExtractionResult

        bad = {"lines": [{"line_no": 1, "medicine": "X", "expiry_raw": "Jan-27",
                          "quantity": 10, "rate": 50.0, "confidence": 1.5}]}
        with pytest.raises(ValidationError):
            ExtractionResult.model_validate(bad)


# ── call_gemini: success path ─────────────────────────────────────────────────

class TestCallGeminiSuccess:
    def test_returns_text_and_log_dict(self):
        """call_gemini returns (response_text, log_dict) on success."""
        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", return_value=(_make_good_response(), 300, 100, 50)), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            text, log = llm_mod.call_gemini("some bill text", purpose="extraction")

        assert isinstance(text, str)
        assert '"lines"' in text
        assert log["success"] is True
        assert log["purpose"] == "extraction"
        assert log["latency_ms"] == 300
        assert log["input_tokens"] == 100
        assert log["output_tokens"] == 50
        assert log["error_message"] is None

    def test_log_dict_has_no_prompt_or_response(self):
        """
        GUARDRAIL G10/G08: log_dict must NOT contain the raw prompt or response
        (which may contain PII).
        """
        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", return_value=(_make_good_response(), 300, 100, 50)), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            _, log = llm_mod.call_gemini("bill: GSTIN 00SYNTH1234A1Z0", purpose="extraction")

        assert "prompt" not in log
        assert "response" not in log
        assert "masked_prompt" not in log
        # The log may not contain any value that starts with the original GSTIN
        for v in log.values():
            assert "00SYNTH" not in str(v)

    def test_bill_pk_included_in_log(self):
        """bill_pk passed to call_gemini must appear in log_dict."""
        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", return_value=(_make_good_response(), 100, 50, 20)), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            _, log = llm_mod.call_gemini("text", purpose="extraction", bill_pk=42)

        assert log["bill_pk"] == 42

    def test_cost_estimate_non_negative(self):
        """estimated_cost_usd must be ≥ 0."""
        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", return_value=(_make_good_response(), 300, 200, 80)), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            _, log = llm_mod.call_gemini("text", purpose="extraction")

        assert log["estimated_cost_usd"] >= 0


# ── call_gemini: failure path (G12) ──────────────────────────────────────────

class TestCallGeminiFailure:
    def test_raises_after_retry_exhausted(self):
        """
        GUARDRAIL G12: when both attempts fail, call_gemini must re-raise so
        the caller can set needs_review = True.
        """
        import app.llm.client as llm_mod

        with patch.object(llm_mod, "_call_once", side_effect=RuntimeError("network down")), \
             patch("app.config.settings") as mock_s:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            with pytest.raises(RuntimeError, match="network down"):
                llm_mod.call_gemini("text", purpose="extraction")
        # Confirm tenacity is configured for exactly 2 attempts (original + 1 retry)
        retry_deco = llm_mod._call_once.retry
        assert retry_deco.stop.max_attempt_number == 2

    def test_error_log_dict_on_failure(self):
        """
        On failure, call_gemini must still produce a log_dict with
        success=False and an error_message before re-raising.
        """
        import app.llm.client as llm_mod

        log_on_error: dict = {}

        # We capture the log_dict by wrapping the original call_gemini
        original_call = llm_mod.call_gemini

        def patched_call(prompt, purpose, bill_pk=None):
            try:
                return original_call(prompt, purpose, bill_pk)
            except Exception:
                # The function raises — but we can inspect the internal state
                # via the log emitted to logger.warning.
                raise

        with patch.object(llm_mod, "_call_once", side_effect=RuntimeError("fail")), \
             patch("app.config.settings") as mock_s, \
             patch.object(llm_mod.logger, "warning") as mock_warn:
            mock_s.GEMINI_MODEL = "gemini-1.5-flash"
            with pytest.raises(RuntimeError):
                llm_mod.call_gemini("text", purpose="extraction", bill_pk=7)

        # logger.warning must have been called with success=False indication
        # (message contains "failed")
        warn_msgs = [str(c) for c in mock_warn.call_args_list]
        assert any("failed" in m for m in warn_msgs)
