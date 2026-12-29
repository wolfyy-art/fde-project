"""AI client, claim drafter, Google Sheets & Gmail integration tests (all mocked)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from app.claims.drafter import draft_claim
from app.integrations.gmail_draft import create_gmail_draft
from app.integrations.google_sheets import (
    IntegrationError,
    UnapprovedClaimError,
    export_claim_to_sheets,
)
from app.llm.client import _build_config, call_gemini


class _FakeModels:
    def __init__(self, text: str | None = None, exc: Exception | None = None):
        self._text = text
        self._exc = exc
        self.calls = 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        if self._exc:
            raise self._exc
        return SimpleNamespace(
            text=self._text,
            usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=20),
        )


class _FakeClient:
    def __init__(self, text: str | None = None, exc: Exception | None = None):
        self.models = _FakeModels(text=text, exc=exc)


class TestLLMClientFixes:
    def test_build_config_uses_http_options_timeout(self):
        cfg = _build_config(timeout_seconds=15, response_mime_type="application/json")
        assert "timeout" not in cfg
        assert cfg["http_options"]["timeout"] == 15000
        assert cfg["response_mime_type"] == "application/json"

    def test_failed_call_attaches_llm_log(self):
        fake = _FakeClient(exc=RuntimeError("provider down"))
        with pytest.raises(RuntimeError) as exc_info:
            call_gemini("test prompt", purpose="extraction", bill_pk=7, client=fake)
        log = getattr(exc_info.value, "llm_log", None)
        assert log is not None
        assert log["success"] is False
        assert log["bill_pk"] == 7
        assert "provider down" in log["error_message"]


class TestClaimDrafterGuardrails:
    def test_strips_fences_and_enforces_python_totals(self):
        # LLM maliciously/mistakenly returns wrong totals
        bad_totals = {
            "distributor": "Fake Dist",
            "claim_text": "Dear distributor, please process return.",
            "total_items": 999,
            "total_value": 1.0,
        }
        fenced = f"```json\n{json.dumps(bad_totals)}\n```"
        fake = _FakeClient(text=fenced)
        items = [{"medicine": "Drug A", "batch": "B1", "expiry": "2027-01", "quantity": 5, "rate": 20.0}]
        draft, log = draft_claim("Metro Drug House", items, 30, client=fake)
        assert draft.distributor == "Metro Drug House"
        assert draft.total_items == 1
        assert draft.total_value == 100.0
        assert log["success"] is True


class TestGoogleSheetsIntegration:
    async def test_blocks_unapproved_claim(self):
        with pytest.raises(UnapprovedClaimError):
            await export_claim_to_sheets({"claim_id": 1, "status": "draft"})

    async def test_duplicate_export_prevented(self):
        res = await export_claim_to_sheets({
            "claim_id": 1,
            "status": "approved",
            "export_status": "exported",
            "export_ref": "ReturnClaims!A2:G2",
        })
        assert res.exported is False
        assert res.duplicate is True

    async def test_export_success_with_mocked_http(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"updates": {"updatedRange": "ReturnClaims!A2:G2"}})

        transport = httpx.MockTransport(handler)
        with patch("app.integrations.google_sheets.settings") as mock_s:
            mock_s.GOOGLE_SHEETS_SPREADSHEET_ID = "sheet-123"
            mock_s.GOOGLE_SHEETS_ACCESS_TOKEN = "token-abc"
            mock_s.GOOGLE_SHEETS_WORKSHEET = "ReturnClaims"
            mock_s.GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4"
            mock_s.GOOGLE_SHEETS_TIMEOUT_SECONDS = 5
            async with httpx.AsyncClient(transport=transport) as client:
                res = await export_claim_to_sheets(
                    {
                        "claim_id": 42,
                        "distributor": "Metro Drug House",
                        "status": "approved",
                        "total_items": 2,
                        "total_value": 500.0,
                        "approved_by": "owner_api_key",
                        "approved_at": "2026-12-29T10:00:00Z",
                    },
                    http_client=client,
                )
        assert res.exported is True
        assert res.export_ref == "ReturnClaims!A2:G2"

    async def test_export_retries_on_500_and_raises_integration_error(self):
        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            return httpx.Response(503, text="service unavailable")

        transport = httpx.MockTransport(handler)
        with patch("app.integrations.google_sheets.settings") as mock_s:
            mock_s.GOOGLE_SHEETS_SPREADSHEET_ID = "sheet-123"
            mock_s.GOOGLE_SHEETS_ACCESS_TOKEN = "token-abc"
            mock_s.GOOGLE_SHEETS_WORKSHEET = "ReturnClaims"
            mock_s.GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4"
            mock_s.GOOGLE_SHEETS_TIMEOUT_SECONDS = 5
            async with httpx.AsyncClient(transport=transport) as client:
                with pytest.raises(IntegrationError):
                    await export_claim_to_sheets(
                        {
                            "claim_id": 99,
                            "distributor": "Metro Drug House",
                            "status": "approved",
                            "total_items": 1,
                            "total_value": 100.0,
                        },
                        http_client=client,
                    )
        assert attempts == 3


class TestGmailDraftIntegration:
    async def test_blocks_unapproved_claim(self):
        with pytest.raises(UnapprovedClaimError):
            await create_gmail_draft({"claim_id": 1, "status": "draft"})

    async def test_creates_draft_when_enabled(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "draft-001"})

        transport = httpx.MockTransport(handler)
        with patch("app.integrations.gmail_draft.settings") as mock_s:
            mock_s.GMAIL_ENABLED = True
            mock_s.GMAIL_ACCESS_TOKEN = "tok"
            mock_s.GMAIL_SENDER = "owner@example.com"
            mock_s.GMAIL_RECIPIENT = "dist@example.com"
            mock_s.GMAIL_TIMEOUT_SECONDS = 5
            async with httpx.AsyncClient(transport=transport) as client:
                res = await create_gmail_draft(
                    {
                        "claim_id": 1,
                        "status": "approved",
                        "distributor": "Metro Drug House",
                        "total_items": 1,
                        "draft_text": "Please return.",
                    },
                    http_client=client,
                )
        assert res["created"] is True
        assert res["draft_id"] == "draft-001"
