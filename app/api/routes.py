"""
app/api/routes.py

FastAPI route definitions.  Routes validate HTTP inputs, enforce upload and
authorization guardrails, delegate to service/CRUD helpers, record metrics,
and return structured Pydantic responses.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
import time
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.claims.drafter import build_fallback_draft_text, draft_claim
from app.config import settings
from app.db.crud import (
    approve_claim_record,
    create_bill,
    create_bill_lines,
    create_claim_draft_record,
    create_llm_logs,
    find_near_expiry_lines,
    get_bill_by_bill_id,
    get_bill_by_invoice,
    get_bill_by_sha256,
    get_claim_by_id,
    get_pending_review_count,
    get_return_window_days,
    list_audit_logs,
    list_bills,
    list_claims,
    list_distributors,
    mark_claim_exported,
    record_audit_log,
    reject_claim_record,
    set_bill_extracted,
    set_bill_needs_review,
    update_bill_line,
    upsert_distributor,
)
from app.db.models import Bill, BillLine, ClaimStatus
from app.db.session import get_session
from app.extraction.parser import extract_bill
from app.integrations.google_sheets import (
    IntegrationError,
    UnapprovedClaimError,
    export_claim_to_sheets,
)
from app.observability.metrics import (
    CLAIMS_ACTIONS_TOTAL,
    CLAIMS_CREATED_TOTAL,
    DB_UP_GAUGE,
    EXTERNAL_EXPORTS_TOTAL,
    EXTRACTION_DURATION_SECONDS,
    EXTRACTIONS_TOTAL,
    PENDING_REVIEWS_GAUGE,
    UPLOADS_TOTAL,
)
from app.security.auth import require_owner_auth

logger = logging.getLogger(__name__)

router = APIRouter()

# ── Allowed MIME / extension / magic-byte map ─────────────────────────────────

_ALLOWED_CONTENT_TYPES: dict[str, tuple[str, str]] = {
    "application/pdf": ("pdf", "pdf"),
    "image/jpeg": ("photo", "jpg"),
    "image/png": ("photo", "png"),
}


def _verify_magic_bytes(file_bytes: bytes, file_type: str, ext: str) -> bool:
    """Validate file header signatures so spoofed Content-Type headers fail."""
    if file_type == "pdf":
        return file_bytes.startswith(b"%PDF-")
    if ext == "jpg":
        return file_bytes.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return file_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    return False


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class BillLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    line_no: int
    medicine: str | None
    batch: str | None
    expiry_raw: str | None
    expiry: str | None
    quantity: int | None
    rate: float | None
    confidence: float | None
    shelf_qty: int | None
    is_valid: bool
    flagged: bool
    flag_reason: str | None
    human_corrected: bool = False


class BillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bill_id: str
    filename: str
    file_type: str
    distributor: str
    invoice_number: str | None = None
    bill_date: str | None
    status: str
    needs_review: bool
    lines: list[BillLineOut] = []


class UploadResponse(BaseModel):
    bill_id: str
    duplicate: bool
    status: str
    needs_review: bool
    lines_extracted: int
    message: str
    invoice_number: str | None = None


class LineUpdateIn(BaseModel):
    medicine: str | None = Field(default=None, min_length=1, max_length=200)
    batch: str | None = Field(default=None, max_length=50)
    expiry_raw: str | None = Field(default=None, max_length=20)
    quantity: int | None = Field(default=None, gt=0)
    rate: float | None = Field(default=None, gt=0)
    shelf_qty: int | None = Field(default=None, ge=0)


class DistributorIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    return_window_days: int = Field(ge=1, le=365)


class DistributorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    return_window_days: int


class ClaimDraftIn(BaseModel):
    distributor: str = Field(min_length=1, max_length=100)
    bill_line_ids: list[int] = Field(min_length=1)
    use_ai: bool = Field(default=True)


class ClaimActionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class ClaimItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bill_line_id: int
    shelf_qty: int
    rate: float
    line_value: float


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    distributor: str
    draft_text: str | None
    draft_source: str | None
    return_window_days: int | None
    total_items: int
    total_value: float
    status: str
    created_at: datetime | None = None
    approved_at: datetime | None = None
    approved_by: str | None = None
    rejected_at: datetime | None = None
    rejected_by: str | None = None
    rejection_reason: str | None = None
    sent_at: datetime | None = None
    export_status: str | None = None
    export_ref: str | None = None
    items: list[ClaimItemOut] = []


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: str
    action: str
    actor: str
    old_status: str | None
    new_status: str | None
    details: str | None
    created_at: datetime | None = None


# ── Health & Readiness ────────────────────────────────────────────────────────

@router.get("/health")
async def health_check():
    """Liveness probe used by Docker and CI."""
    return {"status": "ok"}


@router.get("/ready")
async def readiness_check(session: AsyncSession = Depends(get_session)):
    """Readiness probe verifying database connectivity."""
    try:
        await session.execute(text("SELECT 1"))
        DB_UP_GAUGE.set(1)
        return {"status": "ready", "database": "ok"}
    except Exception:
        DB_UP_GAUGE.set(0)
        logger.error("Readiness check failed: database unavailable")
        raise HTTPException(status_code=503, detail="Database unavailable.")


# ── Upload & Bills ────────────────────────────────────────────────────────────

@router.post("/bills/upload", response_model=UploadResponse, status_code=201)
async def upload_bill(
    file: UploadFile = File(...),
    distributor: str = Form("Unknown"),
    bill_date: str | None = Form(None),
    invoice_number: str | None = Form(None),
    session: AsyncSession = Depends(get_session),
):
    """Accept a PDF or image bill, validate guardrails, extract, and persist."""
    ct = (file.content_type or "").lower().split(";")[0].strip()
    if ct not in _ALLOWED_CONTENT_TYPES:
        UPLOADS_TOTAL.labels(file_type="unsupported", outcome="rejected").inc()
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{ct}'. Upload PDF, JPEG, or PNG.",
        )
    file_type, ext = _ALLOWED_CONTENT_TYPES[ct]

    file_bytes = await file.read()
    if not file_bytes:
        UPLOADS_TOTAL.labels(file_type=file_type, outcome="empty").inc()
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if len(file_bytes) > settings.max_upload_bytes:
        UPLOADS_TOTAL.labels(file_type=file_type, outcome="oversized").inc()
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB.",
        )

    if not _verify_magic_bytes(file_bytes, file_type, ext):
        UPLOADS_TOTAL.labels(file_type=file_type, outcome="invalid_signature").inc()
        raise HTTPException(
            status_code=400,
            detail="File content does not match declared PDF/JPEG/PNG format.",
        )

    sha256 = hashlib.sha256(file_bytes).hexdigest()

    # Duplicate file guard (G15)
    existing = await get_bill_by_sha256(session, sha256)
    if existing is not None:
        UPLOADS_TOTAL.labels(file_type=file_type, outcome="duplicate").inc()
        return UploadResponse(
            bill_id=existing.bill_id,
            duplicate=True,
            status=existing.status.value,
            needs_review=existing.needs_review,
            lines_extracted=len(existing.lines),
            invoice_number=existing.invoice_number,
            message="Duplicate file — returning existing record.",
        )

    # Duplicate invoice number guard (when provided)
    clean_inv = invoice_number.strip() if invoice_number and invoice_number.strip() else None
    if clean_inv and distributor.strip().lower() != "unknown":
        existing_inv = await get_bill_by_invoice(session, distributor, clean_inv)
        if existing_inv is not None:
            UPLOADS_TOTAL.labels(file_type=file_type, outcome="duplicate_invoice").inc()
            return UploadResponse(
                bill_id=existing_inv.bill_id,
                duplicate=True,
                status=existing_inv.status.value,
                needs_review=existing_inv.needs_review,
                lines_extracted=len(existing_inv.lines),
                invoice_number=existing_inv.invoice_number,
                message="Duplicate invoice number for this distributor — returning existing record.",
            )

    bill_id = f"UP{uuid.uuid4().hex[:8].upper()}"
    safe_filename = os.path.basename(file.filename or f"{bill_id}.{ext}")

    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    try:
        bill = await create_bill(
            session,
            bill_id=bill_id,
            filename=safe_filename,
            file_type=file_type,
            distributor=distributor,
            bill_date=bill_date,
            sha256=sha256,
            raw_text="",
            invoice_number=clean_inv,
        )

        t0 = time.monotonic()
        outcome = extract_bill(tmp_path, file_type, bill_pk=bill.id)
        EXTRACTION_DURATION_SECONDS.labels(file_type=file_type).observe(time.monotonic() - t0)

        # Persist masked raw_text and detected metadata
        bill.raw_text = outcome.raw_text or ""
        if not bill.invoice_number and outcome.invoice_number:
            bill.invoice_number = outcome.invoice_number
        if not bill.bill_date and outcome.invoice_date:
            bill.bill_date = outcome.invoice_date

        await create_llm_logs(session, bill, outcome.llm_logs)
        path_label = "vision" if outcome.used_vision else "text"

        if outcome.needs_review:
            await set_bill_needs_review(session, bill, outcome.error)
            await record_audit_log(
                session,
                entity_type="bill",
                entity_id=bill_id,
                action="bill_flagged_for_review",
                new_status="needs_review",
                details="extraction_failed",
            )
            await session.commit()
            UPLOADS_TOTAL.labels(file_type=file_type, outcome="needs_review").inc()
            EXTRACTIONS_TOTAL.labels(path=path_label, outcome="failure").inc()
            PENDING_REVIEWS_GAUGE.set(await get_pending_review_count(session))
            return UploadResponse(
                bill_id=bill_id,
                duplicate=False,
                status="needs_review",
                needs_review=True,
                lines_extracted=0,
                invoice_number=bill.invoice_number,
                message="Extraction failed — flagged for human review.",
            )

        lines = await create_bill_lines(session, bill, outcome)
        any_flagged = any(ln.flagged or not ln.is_valid for ln in lines)
        await set_bill_extracted(session, bill, needs_review=any_flagged)
        await record_audit_log(
            session,
            entity_type="bill",
            entity_id=bill_id,
            action="bill_extracted",
            new_status=bill.status.value,
            details=f"lines={len(lines)} flagged={any_flagged}",
        )
        await session.commit()

        UPLOADS_TOTAL.labels(file_type=file_type, outcome="success").inc()
        EXTRACTIONS_TOTAL.labels(path=path_label, outcome="success").inc()
        PENDING_REVIEWS_GAUGE.set(await get_pending_review_count(session))

        return UploadResponse(
            bill_id=bill_id,
            duplicate=False,
            status=bill.status.value,
            needs_review=bill.needs_review,
            lines_extracted=len(lines),
            invoice_number=bill.invoice_number,
            message=f"Extracted {len(lines)} line(s) successfully.",
        )

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


@router.get("/bills", response_model=list[BillOut])
async def get_bills(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await list_bills(session, status=status, limit=limit)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid bill status '{status}'.")


@router.get("/bills/{bill_id}", response_model=BillOut)
async def get_bill(bill_id: str, session: AsyncSession = Depends(get_session)):
    bill = await get_bill_by_bill_id(session, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail=f"Bill '{bill_id}' not found.")
    return bill


@router.patch("/bills/{bill_id}/lines/{line_no}", response_model=BillLineOut)
async def patch_bill_line(
    bill_id: str,
    line_no: int,
    payload: LineUpdateIn,
    session: AsyncSession = Depends(get_session),
):
    """Owner review/correction of extracted fields and physical shelf_qty."""
    updated = await update_bill_line(
        session,
        bill_id=bill_id,
        line_no=line_no,
        updates=payload.model_dump(exclude_unset=True),
    )
    if updated is None:
        raise HTTPException(
            status_code=404,
            detail=f"Line {line_no} on bill '{bill_id}' not found.",
        )
    await session.commit()
    PENDING_REVIEWS_GAUGE.set(await get_pending_review_count(session))
    return updated


# ── Distributors ──────────────────────────────────────────────────────────────

@router.get("/distributors", response_model=list[DistributorOut])
async def get_distributors(session: AsyncSession = Depends(get_session)):
    dists = await list_distributors(session)
    await session.commit()
    return dists


@router.put("/distributors", response_model=DistributorOut)
async def put_distributor(
    payload: DistributorIn,
    actor: str = Depends(require_owner_auth),
    session: AsyncSession = Depends(get_session),
):
    """Create or update a distributor return-window policy (owner auth required)."""
    dist = await upsert_distributor(
        session,
        name=payload.name,
        return_window_days=payload.return_window_days,
        actor=actor,
    )
    await session.commit()
    return dist


# ── Near-Expiry ───────────────────────────────────────────────────────────────

@router.get("/expiry/near")
async def near_expiry(
    as_of: str | None = Query(default=None, description="Optional ISO date YYYY-MM-DD"),
    session: AsyncSession = Depends(get_session),
):
    """List bill lines falling within their distributor's return window."""
    today = None
    if as_of:
        try:
            today = date.fromisoformat(as_of)
        except ValueError:
            raise HTTPException(status_code=400, detail="as_of must be YYYY-MM-DD.")
    items = await find_near_expiry_lines(session, today=today)
    return {"count": len(items), "items": items}


# ── Claims ────────────────────────────────────────────────────────────────────

@router.get("/claims", response_model=list[ClaimOut])
async def get_claims(
    status: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await list_claims(session, status=status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid claim status '{status}'.")


@router.get("/claims/{claim_id}", response_model=ClaimOut)
async def get_claim(claim_id: int, session: AsyncSession = Depends(get_session)):
    claim = await get_claim_by_id(session, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")
    return claim


@router.post("/claims/draft", response_model=ClaimOut, status_code=201)
async def create_claim_draft(
    payload: ClaimDraftIn,
    session: AsyncSession = Depends(get_session),
):
    """Create a draft return claim from owner-confirmed shelf_qty lines."""
    window_days, _ = await get_return_window_days(session, payload.distributor)

    # Pre-fetch line details to construct draft text
    rows = await session.execute(
        select(BillLine, Bill)
        .join(Bill, BillLine.bill_pk == Bill.id)
        .where(BillLine.id.in_(payload.bill_line_ids))
    )
    items_for_draft = [
        {
            "medicine": ln.medicine,
            "batch": ln.batch,
            "expiry": ln.expiry or ln.expiry_raw,
            "quantity": ln.shelf_qty or 0,
            "rate": ln.rate or 0.0,
        }
        for ln, _ in rows.all()
        if ln.shelf_qty and ln.shelf_qty > 0 and ln.rate and ln.rate > 0
    ]

    draft_source = "template"
    draft_text = ""
    if payload.use_ai and settings.GEMINI_API_KEY.strip() and items_for_draft:
        try:
            draft_obj, _ = draft_claim(payload.distributor, items_for_draft, window_days)
            draft_text = draft_obj.claim_text
            draft_source = "llm"
        except Exception:
            logger.warning("AI claim drafting failed; using deterministic template fallback")

    if not draft_text:
        draft_obj = build_fallback_draft_text(payload.distributor, items_for_draft, window_days)
        draft_text = draft_obj.claim_text
        draft_source = "template"

    try:
        claim = await create_claim_draft_record(
            session,
            distributor=payload.distributor,
            bill_line_ids=payload.bill_line_ids,
            draft_text=draft_text,
            draft_source=draft_source,
            return_window_days=window_days,
        )
        await session.commit()
        CLAIMS_CREATED_TOTAL.labels(source=draft_source).inc()
        return await get_claim_by_id(session, claim.id)
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/claims/{claim_id}/approve", response_model=ClaimOut)
async def approve_claim(
    claim_id: int,
    actor: str = Depends(require_owner_auth),
    session: AsyncSession = Depends(get_session),
):
    """Explicit human approval gate (Rule 7). Does not send externally."""
    claim = await get_claim_by_id(session, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")
    try:
        await approve_claim_record(session, claim, approved_by=actor)
        await session.commit()
        CLAIMS_ACTIONS_TOTAL.labels(action="approve").inc()
        return claim
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/claims/{claim_id}/reject", response_model=ClaimOut)
async def reject_claim(
    claim_id: int,
    payload: ClaimActionIn | None = None,
    actor: str = Depends(require_owner_auth),
    session: AsyncSession = Depends(get_session),
):
    claim = await get_claim_by_id(session, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")
    try:
        await reject_claim_record(
            session,
            claim,
            rejected_by=actor,
            reason=payload.reason if payload else None,
        )
        await session.commit()
        CLAIMS_ACTIONS_TOTAL.labels(action="reject").inc()
        return claim
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/claims/{claim_id}/export")
async def export_claim(
    claim_id: int,
    actor: str = Depends(require_owner_auth),
    session: AsyncSession = Depends(get_session),
):
    """
    Export an APPROVED return claim to Google Sheets (Rule 7 + G19).
    Strictly blocks any claim that has not been approved by the owner.
    """
    claim = await get_claim_by_id(session, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail=f"Claim {claim_id} not found.")

    if claim.status == ClaimStatus.sent or claim.export_status == "exported":
        EXTERNAL_EXPORTS_TOTAL.labels(target="google_sheets", outcome="duplicate").inc()
        return {
            "claim_id": claim.id,
            "exported": False,
            "duplicate": True,
            "export_ref": claim.export_ref,
            "message": "Claim was already exported.",
        }

    payload = {
        "claim_id": claim.id,
        "distributor": claim.distributor,
        "status": claim.status.value,
        "total_items": claim.total_items,
        "total_value": claim.total_value,
        "approved_by": claim.approved_by,
        "approved_at": claim.approved_at.isoformat() if claim.approved_at else None,
        "export_status": claim.export_status,
        "export_ref": claim.export_ref,
    }
    try:
        result = await export_claim_to_sheets(payload)
    except UnapprovedClaimError as exc:
        EXTERNAL_EXPORTS_TOTAL.labels(target="google_sheets", outcome="blocked_unapproved").inc()
        raise HTTPException(status_code=409, detail=str(exc))
    except IntegrationError as exc:
        EXTERNAL_EXPORTS_TOTAL.labels(target="google_sheets", outcome="error").inc()
        raise HTTPException(status_code=502, detail=str(exc))

    if result.exported and result.export_ref:
        await mark_claim_exported(session, claim, export_ref=result.export_ref, actor=actor)
        await session.commit()
        EXTERNAL_EXPORTS_TOTAL.labels(target="google_sheets", outcome="success").inc()

    return {
        "claim_id": claim.id,
        "exported": result.exported,
        "duplicate": result.duplicate,
        "export_ref": result.export_ref,
        "message": result.message,
    }


# ── Audit Logs ────────────────────────────────────────────────────────────────

@router.get("/audit", response_model=list[AuditLogOut])
async def get_audit(
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
):
    return await list_audit_logs(
        session, entity_type=entity_type, entity_id=entity_id, limit=limit
    )
