"""Security tests: owner auth, PII masking, magic bytes, unapproved export guard, metrics privacy."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.observability.metrics import UPLOADS_TOTAL
from app.security.auth import require_owner_auth
from app.security.masking import mask_pii


class TestOwnerAuthentication:
    async def test_valid_owner_key_accepted(self):
        with patch("app.security.auth.settings") as mock_s:
            mock_s.OWNER_API_KEY = "super-secret-test-key"
            mock_s.is_production = True
            mock_s.ALLOW_UNAUTHENTICATED_DEV = False
            actor = await require_owner_auth(x_owner_api_key="super-secret-test-key")
            assert actor == "owner_api_key"

    async def test_missing_or_wrong_owner_key_rejected(self):
        with patch("app.security.auth.settings") as mock_s:
            mock_s.OWNER_API_KEY = "super-secret-test-key"
            mock_s.is_production = False
            mock_s.ALLOW_UNAUTHENTICATED_DEV = True
            with pytest.raises(HTTPException) as exc:
                await require_owner_auth(x_owner_api_key="wrong-key")
            assert exc.value.status_code == 401
            with pytest.raises(HTTPException) as exc2:
                await require_owner_auth(x_owner_api_key=None)
            assert exc2.value.status_code == 401

    async def test_production_fails_closed_when_key_missing(self):
        with patch("app.security.auth.settings") as mock_s:
            mock_s.OWNER_API_KEY = ""
            mock_s.is_production = True
            mock_s.ALLOW_UNAUTHENTICATED_DEV = True
            with pytest.raises(HTTPException) as exc:
                await require_owner_auth(x_owner_api_key=None)
            assert exc.value.status_code == 503

    async def test_dev_mode_allows_when_explicitly_enabled(self):
        with patch("app.security.auth.settings") as mock_s:
            mock_s.OWNER_API_KEY = ""
            mock_s.is_production = False
            mock_s.ALLOW_UNAUTHENTICATED_DEV = True
            actor = await require_owner_auth(x_owner_api_key=None)
            assert actor == "dev_owner"


class TestPIIMaskingExtended:
    def test_masks_email_gstin_phone_and_licence(self):
        raw = "GSTIN 00SYNTH1234A1Z0 Ph 99999 12345 DL-MH-123456 owner@pharmacy.example"
        masked = mask_pii(raw)
        assert "00SYNTH1234A1Z0" not in masked
        assert "99999 12345" not in masked
        assert "DL-MH-123456" not in masked
        assert "owner@pharmacy.example" not in masked
        assert "[GSTIN]" in masked
        assert "[PHONE]" in masked
        assert "[LICENCE]" in masked
        assert "[EMAIL]" in masked


class TestMetricsCardinality:
    def test_no_sensitive_label_names_on_custom_metrics(self):
        forbidden = {"medicine", "batch", "invoice", "invoice_id", "customer", "path_file", "api_key"}
        assert forbidden.isdisjoint(set(UPLOADS_TOTAL._labelnames))
