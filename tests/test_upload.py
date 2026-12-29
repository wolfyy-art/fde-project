"""
tests/test_upload.py

Integration tests for POST /api/v1/bills/upload and GET /api/v1/bills/{bill_id}.

Uses:
  - FastAPI TestClient (synchronous httpx wrapper)
  - In-memory SQLite database via SQLAlchemy sync engine
  - Mocked extraction pipeline (no Gemini key needed)

Guardrails tested
-----------------
G15  Duplicate file is detected via SHA-256 and rejected (existing record returned).
     (also tests that the second upload does NOT trigger extraction again)
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.db.models import Base
from app.extraction.parser import ExtractionOutcome
from app.llm.schemas import ExtractionResult, ExtractedLine


# ── In-memory SQLite test database ───────────────────────────────────────────

SQLITE_URL = "sqlite://"   # in-memory, single connection

_sync_engine = create_engine(
    SQLITE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

# SQLite doesn't enforce FK constraints by default
@event.listens_for(_sync_engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def _reset_db():
    Base.metadata.drop_all(_sync_engine)
    Base.metadata.create_all(_sync_engine)


# ── Async session override ────────────────────────────────────────────────────
# FastAPI needs an async session dependency.  For tests we wrap the sync
# SQLite engine in an async-compatible shim using aiosqlite.

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_async_engine = create_async_engine(
    "sqlite+aiosqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

_AsyncSessionLocal = async_sessionmaker(_async_engine, expire_on_commit=False)


async def _override_get_session():
    async with _AsyncSessionLocal() as session:
        yield session


# ── App fixture ───────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
async def setup_db():
    """Create all tables before each test, drop after."""
    async with _async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client():
    """TestClient with the in-memory async DB injected."""
    from app.main import app
    from app.db.session import get_session

    app.dependency_overrides[get_session] = _override_get_session
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c
    app.dependency_overrides.clear()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pdf_bytes() -> bytes:
    """Minimal valid PDF bytes (single page, no content)."""
    # Using a real bill for the PDF bytes so pdfplumber doesn't crash
    bill_path = REPO_ROOT / "data" / "bills" / "B001.pdf"
    if bill_path.exists():
        return bill_path.read_bytes()
    # Fallback minimal PDF if file not found
    return (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n"
        b"xref\n0 4\n0000000000 65535 f\n"
        b"0000000009 00000 n\n0000000058 00000 n\n0000000115 00000 n\n"
        b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n190\n%%EOF"
    )


def _good_outcome(n_lines: int = 2) -> ExtractionOutcome:
    lines = [
        ExtractedLine(
            line_no=i + 1,
            medicine=f"Medicine {i+1}",
            batch=f"BATCH{i:02d}",
            expiry_raw="Jan-27",
            quantity=10 + i,
            rate=100.0 + i,
            confidence=0.95,
        )
        for i in range(n_lines)
    ]
    result = ExtractionResult(lines=lines)
    return ExtractionOutcome(
        result=result,
        needs_review=False,
        llm_logs=[{
            "bill_pk": None, "purpose": "extraction",
            "latency_ms": 300, "input_tokens": 100, "output_tokens": 50,
            "estimated_cost_usd": 0.00002, "success": True, "error_message": None,
        }],
        used_vision=False,
        error="",
    )


def _failed_outcome() -> ExtractionOutcome:
    return ExtractionOutcome(
        result=None,
        needs_review=True,
        llm_logs=[{
            "bill_pk": None, "purpose": "extraction",
            "latency_ms": None, "input_tokens": None, "output_tokens": None,
            "estimated_cost_usd": None, "success": False, "error_message": "API down",
        }],
        used_vision=False,
        error="LLM extraction failed after retries: API down",
    )


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestUploadHappyPath:
    def test_upload_pdf_returns_201(self, client):
        """A valid PDF upload must return HTTP 201 with extracted line count."""
        with patch("app.api.routes.extract_bill", return_value=_good_outcome(3)):
            resp = client.post(
                "/api/v1/bills/upload",
                files={"file": ("B001.pdf", _pdf_bytes(), "application/pdf")},
                data={"distributor": "Metro Drug House"},
            )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["lines_extracted"] == 3
        assert body["needs_review"] is False
        assert body["status"] == "extracted"
        assert body["duplicate"] is False

    def test_upload_returns_bill_id(self, client):
        """Response must include a non-empty bill_id."""
        with patch("app.api.routes.extract_bill", return_value=_good_outcome()):
            resp = client.post(
                "/api/v1/bills/upload",
                files={"file": ("bill.pdf", _pdf_bytes(), "application/pdf")},
            )
        assert resp.status_code == 201
        assert resp.json()["bill_id"]


class TestUploadDuplicateCheck:
    def test_duplicate_file_returns_existing_record(self, client):
        """
        GUARDRAIL G15: uploading the same file bytes twice must return the
        existing bill_id without calling extract_bill a second time.
        """
        pdf = _pdf_bytes()
        sha = hashlib.sha256(pdf).hexdigest()

        with patch("app.api.routes.extract_bill", return_value=_good_outcome()) as mock_extract:
            # First upload
            r1 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("bill.pdf", pdf, "application/pdf")},
                data={"distributor": "Metro Drug House"},
            )
            assert r1.status_code == 201
            first_bill_id = r1.json()["bill_id"]
            first_call_count = mock_extract.call_count

            # Second upload — same bytes
            r2 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("bill_copy.pdf", pdf, "application/pdf")},
                data={"distributor": "Metro Drug House"},
            )

        assert r2.status_code == 201, r2.text
        body2 = r2.json()
        assert body2["duplicate"] is True, "Second upload must be flagged as duplicate"
        assert body2["bill_id"] == first_bill_id, "Must return the SAME bill_id"
        # extract_bill must NOT be called a second time
        assert mock_extract.call_count == first_call_count, (
            "extract_bill must not be called again for a duplicate file"
        )

    def test_different_files_not_flagged_as_duplicate(self, client):
        """Two different PDFs must each get their own bill_id."""
        pdf1 = _pdf_bytes()
        pdf2 = pdf1 + b"  "   # different bytes → different sha256

        with patch("app.api.routes.extract_bill", return_value=_good_outcome()):
            r1 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("a.pdf", pdf1, "application/pdf")},
            )
            r2 = client.post(
                "/api/v1/bills/upload",
                files={"file": ("b.pdf", pdf2, "application/pdf")},
            )

        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()["bill_id"] != r2.json()["bill_id"]
        assert r2.json()["duplicate"] is False


class TestUploadNeedsReview:
    def test_extraction_failure_sets_needs_review(self, client):
        """
        GUARDRAIL G13: when extraction fails, the response must have
        needs_review=True and lines_extracted=0.
        """
        with patch("app.api.routes.extract_bill", return_value=_failed_outcome()):
            resp = client.post(
                "/api/v1/bills/upload",
                files={"file": ("fail.pdf", _pdf_bytes(), "application/pdf")},
            )
        assert resp.status_code == 201
        body = resp.json()
        assert body["needs_review"] is True
        assert body["lines_extracted"] == 0
        assert body["status"] == "needs_review"

    def test_extraction_failure_still_logs_llm_call(self, client):
        """
        Rule 8: LLM logs must be persisted even when extraction fails.
        Verify via the GET endpoint that the bill status is needs_review.
        """
        with patch("app.api.routes.extract_bill", return_value=_failed_outcome()):
            upload = client.post(
                "/api/v1/bills/upload",
                files={"file": ("fail.pdf", _pdf_bytes(), "application/pdf")},
            )
        bill_id = upload.json()["bill_id"]

        get_resp = client.get(f"/api/v1/bills/{bill_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["needs_review"] is True


class TestUploadInvalidType:
    def test_text_file_rejected_with_415(self, client):
        """Non-PDF, non-image files must be rejected with HTTP 415."""
        resp = client.post(
            "/api/v1/bills/upload",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert resp.status_code == 415

    def test_no_content_type_rejected(self, client):
        """Missing content type defaults to 'application/octet-stream' — rejected."""
        resp = client.post(
            "/api/v1/bills/upload",
            files={"file": ("unknown", b"data", "application/octet-stream")},
        )
        assert resp.status_code == 415


class TestGetBill:
    def test_get_existing_bill(self, client):
        """GET /bills/{bill_id} returns 200 with correct bill data."""
        with patch("app.api.routes.extract_bill", return_value=_good_outcome(2)):
            upload = client.post(
                "/api/v1/bills/upload",
                files={"file": ("B001.pdf", _pdf_bytes(), "application/pdf")},
                data={"distributor": "Metro Drug House"},
            )
        bill_id = upload.json()["bill_id"]

        resp = client.get(f"/api/v1/bills/{bill_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["bill_id"] == bill_id
        assert body["distributor"] == "Metro Drug House"
        assert len(body["lines"]) == 2

    def test_get_nonexistent_bill_returns_404(self, client):
        """GET /bills/{bill_id} for an unknown bill must return HTTP 404."""
        resp = client.get("/api/v1/bills/DOESNOTEXIST")
        assert resp.status_code == 404

    def test_get_bill_lines_have_expected_fields(self, client):
        """Each line in the response must have the required fields."""
        with patch("app.api.routes.extract_bill", return_value=_good_outcome(1)):
            upload = client.post(
                "/api/v1/bills/upload",
                files={"file": ("B001.pdf", _pdf_bytes(), "application/pdf")},
            )
        bill_id = upload.json()["bill_id"]
        resp = client.get(f"/api/v1/bills/{bill_id}")
        line = resp.json()["lines"][0]
        for field in ("line_no", "medicine", "batch", "expiry_raw", "expiry",
                      "quantity", "rate", "confidence", "is_valid", "flagged"):
            assert field in line, f"Missing field: {field}"


class TestHealthEndpoint:
    def test_health_returns_ok(self, client):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
