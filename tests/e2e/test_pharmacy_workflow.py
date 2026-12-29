"""
End-to-end API workflow tests covering guardrails, upload errors,
duplicate invoice/claim prevention, human review & shelf_qty confirmation,
claim approve/reject/export, metrics endpoint, DB readiness, and provisioning.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.models import Base
from app.extraction.parser import ExtractionOutcome
from app.integrations.google_sheets import ExportResult
from app.llm.schemas import ExtractedLine, ExtractionResult

REPO_ROOT = Path(__file__).resolve().parents[2]

_engine = create_async_engine(
    "sqlite+aiosqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_SessionLocal = async_sessionmaker(_engine, expire_on_commit=False)


async def _override_session():
    async with _SessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
async def _setup_db():
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client():
    from app.db.session import get_session
    from app.main import app

    app.dependency_overrides[get_session] = _override_session
    with patch("app.security.auth.settings") as mock_auth_s:
        mock_auth_s.OWNER_API_KEY = "test-owner-key"
        mock_auth_s.is_production = False
        mock_auth_s.ALLOW_UNAUTHENTICATED_DEV = False
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


def _near_expiry_ym() -> str:
    d = date.today()
    return f"{d.year:04d}-{d.month:02d}"


def _minimal_pdf(suffix: bytes = b"") -> bytes:
    return (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n"
        b"%%EOF\n" + suffix
    )


def _minimal_png() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _multi_line_outcome(exp_ym: str) -> ExtractionOutcome:
    return ExtractionOutcome(
        result=ExtractionResult(
            lines=[
                ExtractedLine(
                    line_no=1,
                    medicine="Amoxicillin 500mg",
                    batch="AMX01",
                    expiry_raw=exp_ym,
                    quantity=20,
                    rate=50.0,
                    confidence=0.92,
                ),
                ExtractedLine(
                    line_no=2,
                    medicine="Paracetamol 500mg",
                    batch="PCM02",
                    expiry_raw="2029-12",
                    quantity=50,
                    rate=10.0,
                    confidence=0.95,
                ),
            ]
        ),
        needs_review=False,
        llm_logs=[],
        used_vision=False,
        raw_text="Invoice No: INV-101 Date: 01-12-2026",
        invoice_number="INV-101",
        invoice_date="2026-12-01",
    )


class TestUploadValidationAndErrors:
    def test_valid_png_upload(self, client):
        with patch("app.api.routes.extract_bill", return_value=_multi_line_outcome(_near_expiry_ym())):
            r = client.post(
                "/api/v1/bills/upload",
                files={"file": ("bill.png", _minimal_png(), "image/png")},
                data={"distributor": "Metro Drug House"},
            )
        assert r.status_code == 201
        assert r.json()["lines_extracted"] == 2

    def test_empty_file_rejected(self, client):
        r = client.post(
            "/api/v1/bills/upload",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        )
        assert r.status_code == 400

    def test_oversized_file_rejected(self, client):
        with patch("app.api.routes.settings") as mock_s:
            mock_s.max_upload_bytes = 10
            mock_s.MAX_UPLOAD_MB = 0
            r = client.post(
                "/api/v1/bills/upload",
                files={"file": ("big.pdf", _minimal_pdf(b"x" * 100), "application/pdf")},
            )
        assert r.status_code == 413

    def test_spoofed_content_type_rejected(self, client):
        r = client.post(
            "/api/v1/bills/upload",
            files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
        )
        assert r.status_code == 400

    def test_duplicate_invoice_number_detected(self, client):
        with patch("app.api.routes.extract_bill", return_value=_multi_line_outcome(_near_expiry_ym())):
            r1 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("b1.pdf", _minimal_pdf(b"1"), "application/pdf")},
                data={"distributor": "Metro Drug House", "invoice_number": "INV-DUP-1"},
            )
            r2 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("b2.pdf", _minimal_pdf(b"2"), "application/pdf")},
                data={"distributor": "Metro Drug House", "invoice_number": "INV-DUP-1"},
            )
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r2.json()["duplicate"] is True
        assert r2.json()["bill_id"] == r1.json()["bill_id"]


class TestCompletePharmacyWorkflow:
    def test_full_end_to_end_claim_lifecycle(self, client):
        exp_ym = _near_expiry_ym()
        headers = {"X-Owner-API-Key": "test-owner-key"}

        # 1. Upload bill with 2 lines (1 near expiry, 1 far expiry)
        with patch("app.api.routes.extract_bill", return_value=_multi_line_outcome(exp_ym)):
            up = client.post(
                "/api/v1/bills/upload",
                files={"file": ("bill.pdf", _minimal_pdf(), "application/pdf")},
                data={"distributor": "Unknown Pharma"},
            )
        assert up.status_code == 201
        bill_id = up.json()["bill_id"]

        # 2. Fetch bill lines
        bill = client.get(f"/api/v1/bills/{bill_id}").json()
        line_id = bill["lines"][0]["id"]
        assert bill["lines"][0]["shelf_qty"] is None

        # 3. Draft claim before confirming shelf_qty MUST fail
        bad_draft = client.post(
            "/api/v1/claims/draft",
            json={"distributor": "Unknown Pharma", "bill_line_ids": [line_id], "use_ai": False},
        )
        assert bad_draft.status_code == 400

        # 4. Owner confirms actual physical remaining shelf_qty = 8 (less than billed 20)
        patch_r = client.patch(
            f"/api/v1/bills/{bill_id}/lines/1",
            json={"shelf_qty": 8, "medicine": "Amoxicillin 500mg Cap"},
        )
        assert patch_r.status_code == 200
        assert patch_r.json()["shelf_qty"] == 8
        assert patch_r.json()["human_corrected"] is True

        # 5. Near-expiry endpoint finds the item using default window for unknown distributor
        near = client.get("/api/v1/expiry/near").json()
        assert near["count"] == 1
        assert near["items"][0]["distributor_known"] is False
        assert near["items"][0]["value_rs"] == 400.0

        # 6. Create claim draft
        draft_r = client.post(
            "/api/v1/claims/draft",
            json={"distributor": "Unknown Pharma", "bill_line_ids": [line_id], "use_ai": False},
        )
        assert draft_r.status_code == 201
        claim_id = draft_r.json()["id"]
        assert draft_r.json()["status"] == "draft"
        assert draft_r.json()["total_value"] == 400.0

        # 7. Duplicate claim for same line MUST be prevented
        dup_claim = client.post(
            "/api/v1/claims/draft",
            json={"distributor": "Unknown Pharma", "bill_line_ids": [line_id], "use_ai": False},
        )
        assert dup_claim.status_code == 400

        # 8. Attempt to export UNAPPROVED claim MUST be blocked (HTTP 409)
        blocked = client.post(f"/api/v1/claims/{claim_id}/export", headers=headers)
        assert blocked.status_code == 409

        # 9. Approve without owner key MUST fail (401)
        unauth = client.post(f"/api/v1/claims/{claim_id}/approve")
        assert unauth.status_code == 401

        # 10. Approve WITH owner key succeeds
        app_r = client.post(f"/api/v1/claims/{claim_id}/approve", headers=headers)
        assert app_r.status_code == 200
        assert app_r.json()["status"] == "approved"

        # 11. Export approved claim via mocked Google Sheets integration
        with patch(
            "app.api.routes.export_claim_to_sheets",
            return_value=ExportResult(True, False, "ReturnClaims!A2:G2", "Exported"),
        ):
            exp_r = client.post(f"/api/v1/claims/{claim_id}/export", headers=headers)
        assert exp_r.status_code == 200
        assert exp_r.json()["exported"] is True

        # 12. Second export is prevented as duplicate
        dup_exp = client.post(f"/api/v1/claims/{claim_id}/export", headers=headers)
        assert dup_exp.status_code == 200
        assert dup_exp.json()["duplicate"] is True

        # 13. Audit trail records every transition
        audit = client.get("/api/v1/audit").json()
        actions = {a["action"] for a in audit}
        assert {"bill_extracted", "line_updated", "claim_draft_created", "claim_approved", "claim_exported"}.issubset(actions)

    def test_claim_reject_flow(self, client):
        headers = {"X-Owner-API-Key": "test-owner-key"}
        with patch("app.api.routes.extract_bill", return_value=_multi_line_outcome(_near_expiry_ym())):
            bill_id = client.post(
                "/api/v1/bills/upload",
                files={"file": ("rej.pdf", _minimal_pdf(b"r"), "application/pdf")},
                data={"distributor": "Metro Drug House"},
            ).json()["bill_id"]
        line_id = client.get(f"/api/v1/bills/{bill_id}").json()["lines"][0]["id"]
        client.patch(f"/api/v1/bills/{bill_id}/lines/1", json={"shelf_qty": 3})
        claim_id = client.post(
            "/api/v1/claims/draft",
            json={"distributor": "Metro Drug House", "bill_line_ids": [line_id], "use_ai": False},
        ).json()["id"]
        rej = client.post(
            f"/api/v1/claims/{claim_id}/reject",
            headers=headers,
            json={"reason": "Distributor closed window"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"


class TestObservabilityAndInfraAssets:
    def test_metrics_and_ready_endpoints(self, client):
        ready = client.get("/api/v1/ready")
        assert ready.status_code == 200
        assert ready.json()["database"] == "ok"

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "pharmacy_uploads_total" in metrics.text
        assert "http_requests_total" in metrics.text

    def test_db_unavailable_returns_503(self):
        from app.db.session import get_session
        from app.main import app

        class _BrokenSession:
            async def execute(self, *_args, **_kwargs):
                raise ConnectionError("db down")

        async def _broken():
            yield _BrokenSession()

        app.dependency_overrides[get_session] = _broken
        try:
            with TestClient(app) as c:
                r = c.get("/api/v1/ready")
                assert r.status_code == 503
        finally:
            app.dependency_overrides.clear()

    def test_grafana_and_prometheus_provisioning_valid(self):
        prom = yaml.safe_load((REPO_ROOT / "monitoring/prometheus/prometheus.yml").read_text())
        jobs = {j["job_name"] for j in prom["scrape_configs"]}
        assert {"pharmacy-api", "cadvisor", "node-exporter"}.issubset(jobs)

        dash = json.loads((REPO_ROOT / "monitoring/grafana/dashboards/pharmacy-observability.json").read_text())
        assert len(dash["panels"]) >= 8

    def test_compose_healthchecks_defined(self):
        dev = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
        for svc in ("db", "api", "ui"):
            assert "healthcheck" in dev["services"][svc]
        prod = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text())
        assert "ports" not in prod["services"]["db"]
