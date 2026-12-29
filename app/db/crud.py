"""
app/db/crud.py

Async CRUD helpers for all domain objects.
Every function takes an AsyncSession and operates within the caller's
transaction.  Callers commit (or rollback) — these functions never commit.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.db.models import (
    AuditLog,
    Bill,
    BillLine,
    BillStatus,
    Claim,
    ClaimItem,
    ClaimStatus,
    Distributor,
    LLMLog,
)
from app.expiry.checker import days_until_expiry, return_deadline
from app.extraction.parser import ExtractionOutcome
from app.validation.expiry_normaliser import normalise_expiry
from app.validation.validator import validate_line_with_guardrails

logger = logging.getLogger(__name__)


# ── Audit Log ─────────────────────────────────────────────────────────────────

async def record_audit_log(
    session: AsyncSession,
    *,
    entity_type: str,
    entity_id: str | int,
    action: str,
    actor: str = "system",
    old_status: str | None = None,
    new_status: str | None = None,
    details: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        actor=actor,
        old_status=old_status,
        new_status=new_status,
        details=(details or None)[:500] if details else None,
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_audit_logs(
    session: AsyncSession,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 100,
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == str(entity_id))
    result = await session.execute(stmt)
    return list(result.scalars().all())


# ── Bill ──────────────────────────────────────────────────────────────────────

async def get_bill_by_sha256(session: AsyncSession, sha256: str) -> Bill | None:
    """Look up a Bill by SHA-256, eager-loading lines for async safety."""
    result = await session.execute(
        select(Bill).options(selectinload(Bill.lines)).where(Bill.sha256 == sha256)
    )
    return result.scalar_one_or_none()


async def get_bill_by_invoice(
    session: AsyncSession, distributor: str, invoice_number: str
) -> Bill | None:
    """Look up a Bill by distributor + invoice_number (duplicate invoice guard)."""
    result = await session.execute(
        select(Bill)
        .options(selectinload(Bill.lines))
        .where(
            func.lower(Bill.distributor) == distributor.strip().lower(),
            func.lower(Bill.invoice_number) == invoice_number.strip().lower(),
        )
    )
    return result.scalar_one_or_none()


async def get_bill_by_bill_id(session: AsyncSession, bill_id: str) -> Bill | None:
    """Return a Bill by its human-readable ID, eager-loading lines."""
    result = await session.execute(
        select(Bill).options(selectinload(Bill.lines)).where(Bill.bill_id == bill_id)
    )
    return result.scalar_one_or_none()


async def list_bills(
    session: AsyncSession,
    status: str | None = None,
    limit: int = 100,
) -> list[Bill]:
    stmt = (
        select(Bill)
        .options(selectinload(Bill.lines))
        .order_by(Bill.id.desc())
        .limit(limit)
    )
    if status:
        stmt = stmt.where(Bill.status == BillStatus(status))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_bill(
    session: AsyncSession,
    *,
    bill_id: str,
    filename: str,
    file_type: str,
    distributor: str,
    bill_date: str | None,
    sha256: str,
    raw_text: str,
    invoice_number: str | None = None,
) -> Bill:
    bill = Bill(
        bill_id=bill_id,
        filename=filename,
        file_type=file_type,
        distributor=distributor.strip() or "Unknown",
        invoice_number=invoice_number,
        bill_date=bill_date,
        sha256=sha256,
        raw_text=raw_text,
        status=BillStatus.pending,
        needs_review=False,
    )
    session.add(bill)
    await session.flush()
    return bill


async def set_bill_needs_review(
    session: AsyncSession,
    bill: Bill,
    error: str,
) -> None:
    bill.status = BillStatus.needs_review
    bill.needs_review = True
    note = f"[EXTRACTION ERROR: {error[:300]}]"
    bill.raw_text = f"{bill.raw_text}\n\n{note}" if bill.raw_text else note
    await session.flush()


async def set_bill_extracted(
    session: AsyncSession,
    bill: Bill,
    *,
    needs_review: bool = False,
) -> None:
    bill.needs_review = needs_review
    bill.status = BillStatus.needs_review if needs_review else BillStatus.extracted
    await session.flush()


async def get_pending_review_count(session: AsyncSession) -> int:
    result = await session.execute(
        select(func.count(Bill.id)).where(Bill.needs_review.is_(True))
    )
    return int(result.scalar_one() or 0)


# ── BillLine ──────────────────────────────────────────────────────────────────

async def create_bill_lines(
    session: AsyncSession,
    bill: Bill,
    outcome: ExtractionOutcome,
) -> list[BillLine]:
    """
    Persist extracted lines and run deterministic validation guardrails (G16-G18).
    """
    if outcome.needs_review or outcome.result is None:
        raise ValueError(
            "create_bill_lines called with needs_review=True — "
            "unvalidated rows must not be persisted (G13)"
        )

    created: list[BillLine] = []
    for extracted in outcome.result.lines:
        norm_expiry = normalise_expiry(extracted.expiry_raw) if extracted.expiry_raw else None
        is_valid, flagged, flag_reason = validate_line_with_guardrails(
            medicine=extracted.medicine,
            batch=extracted.batch,
            expiry_raw=extracted.expiry_raw,
            expiry=norm_expiry,
            quantity=extracted.quantity,
            rate=extracted.rate,
            confidence=extracted.confidence,
            bill_date=bill.bill_date,
        )
        line = BillLine(
            bill_pk=bill.id,
            line_no=extracted.line_no,
            medicine=extracted.medicine,
            batch=extracted.batch or "",
            expiry_raw=extracted.expiry_raw,
            expiry=norm_expiry,
            quantity=extracted.quantity,
            rate=extracted.rate,
            confidence=extracted.confidence,
            shelf_qty=None,  # MUST be explicitly confirmed by pharmacy owner
            is_valid=is_valid,
            flagged=flagged,
            flag_reason=flag_reason,
            validation_notes=flag_reason,
        )
        session.add(line)
        created.append(line)

    await session.flush()
    return created


async def update_bill_line(
    session: AsyncSession,
    *,
    bill_id: str,
    line_no: int,
    updates: dict[str, Any],
    actor: str = "owner",
) -> BillLine | None:
    """
    Apply owner corrections or confirm remaining physical shelf_qty for a line.
    Re-runs deterministic validation after every edit.
    """
    bill = await get_bill_by_bill_id(session, bill_id)
    if bill is None:
        return None

    target = next((ln for ln in bill.lines if ln.line_no == line_no), None)
    if target is None:
        return None

    corrected_fields: list[str] = []
    for field in ("medicine", "batch", "expiry_raw", "quantity", "rate", "shelf_qty"):
        if field in updates and updates[field] is not None:
            old_val = getattr(target, field)
            new_val = updates[field]
            if old_val != new_val:
                setattr(target, field, new_val)
                corrected_fields.append(field)

    if "expiry_raw" in updates and updates["expiry_raw"] is not None:
        target.expiry = normalise_expiry(target.expiry_raw)

    if corrected_fields:
        data_fields = [f for f in corrected_fields if f != "shelf_qty"]
        if data_fields:
            target.human_corrected = True
            target.corrected_at = datetime.now(timezone.utc)

    is_valid, flagged, flag_reason = validate_line_with_guardrails(
        medicine=target.medicine,
        batch=target.batch,
        expiry_raw=target.expiry_raw,
        expiry=target.expiry,
        quantity=target.quantity,
        rate=target.rate,
        confidence=target.confidence,
        bill_date=bill.bill_date,
    )
    target.is_valid = is_valid
    target.flagged = flagged
    target.flag_reason = flag_reason
    target.validation_notes = flag_reason

    # If owner reviewed every invalid/flagged line or confirmed shelf_qty, mark bill reviewed
    if all(ln.is_valid for ln in bill.lines) and not any(ln.flagged for ln in bill.lines):
        bill.needs_review = False
        bill.status = BillStatus.reviewed

    await record_audit_log(
        session,
        entity_type="bill_line",
        entity_id=f"{bill_id}:{line_no}",
        action="line_updated",
        actor=actor,
        details=f"updated_fields={','.join(corrected_fields)}" if corrected_fields else "no_op",
    )
    await session.flush()
    return target


# ── LLMLog ────────────────────────────────────────────────────────────────────

async def create_llm_logs(
    session: AsyncSession,
    bill: Bill,
    log_dicts: list[dict[str, Any]],
) -> None:
    for d in log_dicts:
        log = LLMLog(
            bill_pk=bill.id,
            purpose=d.get("purpose", "unknown"),
            latency_ms=d.get("latency_ms"),
            input_tokens=d.get("input_tokens"),
            output_tokens=d.get("output_tokens"),
            estimated_cost_usd=d.get("estimated_cost_usd"),
            success=d.get("success", False),
            error_message=d.get("error_message"),
        )
        session.add(log)
    await session.flush()


# ── Distributors ──────────────────────────────────────────────────────────────

async def ensure_default_distributors(session: AsyncSession) -> None:
    existing = await session.execute(select(Distributor.name))
    known = {row[0].lower() for row in existing.all()}
    for name, days in settings.return_window_map.items():
        if name.lower() not in known:
            session.add(Distributor(name=name, return_window_days=days))
    await session.flush()


async def list_distributors(session: AsyncSession) -> list[Distributor]:
    await ensure_default_distributors(session)
    result = await session.execute(select(Distributor).order_by(Distributor.name.asc()))
    return list(result.scalars().all())


async def get_return_window_days(session: AsyncSession, distributor_name: str) -> tuple[int, bool]:
    """
    Return (return_window_days, is_known_distributor).
    Unknown distributors fall back to DEFAULT_RETURN_WINDOW_DAYS.
    """
    await ensure_default_distributors(session)
    result = await session.execute(
        select(Distributor).where(func.lower(Distributor.name) == distributor_name.strip().lower())
    )
    dist = result.scalar_one_or_none()
    if dist is not None:
        return dist.return_window_days, True
    return settings.DEFAULT_RETURN_WINDOW_DAYS, False


async def upsert_distributor(
    session: AsyncSession,
    *,
    name: str,
    return_window_days: int,
    actor: str = "owner",
) -> Distributor:
    result = await session.execute(
        select(Distributor).where(func.lower(Distributor.name) == name.strip().lower())
    )
    dist = result.scalar_one_or_none()
    if dist is None:
        dist = Distributor(name=name.strip(), return_window_days=return_window_days)
        session.add(dist)
        action = "distributor_created"
    else:
        dist.return_window_days = return_window_days
        action = "distributor_updated"
    await session.flush()
    await record_audit_log(
        session,
        entity_type="distributor",
        entity_id=dist.name,
        action=action,
        actor=actor,
        details=f"return_window_days={return_window_days}",
    )
    return dist


# ── Near-Expiry Discovery ─────────────────────────────────────────────────────

async def find_near_expiry_lines(
    session: AsyncSession,
    *,
    today: date | None = None,
    include_claimed: bool = False,
) -> list[dict[str, Any]]:
    """
    Return bill lines whose canonical expiry falls within their distributor's
    return window.  Uses plain Python date arithmetic (Rule 6).
    """
    today = today or date.today()
    await ensure_default_distributors(session)

    claimed_result = await session.execute(select(ClaimItem.bill_line_id))
    claimed_ids = {row[0] for row in claimed_result.all()}

    result = await session.execute(
        select(BillLine, Bill)
        .join(Bill, BillLine.bill_pk == Bill.id)
        .where(BillLine.expiry.is_not(None), BillLine.is_valid.is_(True))
    )

    items: list[dict[str, Any]] = []
    for line, bill in result.all():
        if not include_claimed and line.id in claimed_ids:
            continue
        window_days, is_known = await get_return_window_days(session, bill.distributor)
        days_left = days_until_expiry(line.expiry, today=today)  # type: ignore[arg-type]
        if 0 <= days_left <= window_days:
            deadline = return_deadline(line.expiry, window_days)  # type: ignore[arg-type]
            confirmed_qty = line.shelf_qty
            estimated_value = (
                round(confirmed_qty * line.rate, 2)
                if confirmed_qty is not None and line.rate is not None
                else None
            )
            items.append({
                "bill_line_id": line.id,
                "bill_id": bill.bill_id,
                "distributor": bill.distributor,
                "distributor_known": is_known,
                "medicine": line.medicine,
                "batch": line.batch,
                "expiry": line.expiry,
                "invoice_qty": line.quantity,
                "shelf_qty": confirmed_qty,
                "shelf_qty_confirmed": confirmed_qty is not None,
                "rate": line.rate,
                "days_to_expiry": days_left,
                "return_window_days": window_days,
                "return_deadline": deadline.isoformat(),
                "value_rs": estimated_value,
                "already_claimed": line.id in claimed_ids,
            })

    items.sort(key=lambda x: (x["days_to_expiry"], x["distributor"], x["medicine"] or ""))
    return items


# ── Claims ────────────────────────────────────────────────────────────────────

async def list_claims(session: AsyncSession, status: str | None = None) -> list[Claim]:
    stmt = select(Claim).options(selectinload(Claim.items)).order_by(Claim.id.desc())
    if status:
        stmt = stmt.where(Claim.status == ClaimStatus(status))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_claim_by_id(session: AsyncSession, claim_id: int) -> Claim | None:
    result = await session.execute(
        select(Claim).options(selectinload(Claim.items)).where(Claim.id == claim_id)
    )
    return result.scalar_one_or_none()


async def create_claim_draft_record(
    session: AsyncSession,
    *,
    distributor: str,
    bill_line_ids: list[int],
    draft_text: str,
    draft_source: str,
    return_window_days: int,
    actor: str = "owner",
) -> Claim:
    """
    Create a draft claim for confirmed physical-stock bill lines.
    Guards:
      - Requires explicit shelf_qty > 0 on every line (never assumes invoice qty).
      - Rejects lines already included in another claim (duplicate claim guard).
      - Rejects lines belonging to a different distributor.
    """
    if not bill_line_ids:
        raise ValueError("At least one bill_line_id is required to create a claim draft.")

    unique_ids = list(dict.fromkeys(bill_line_ids))

    # Duplicate claim prevention
    existing_claimed = await session.execute(
        select(ClaimItem.bill_line_id).where(ClaimItem.bill_line_id.in_(unique_ids))
    )
    dup_ids = [r[0] for r in existing_claimed.all()]
    if dup_ids:
        raise ValueError(f"Duplicate claim prevented: bill_line_id(s) already claimed: {dup_ids}")

    # Load lines with owning bill
    rows_result = await session.execute(
        select(BillLine, Bill)
        .join(Bill, BillLine.bill_pk == Bill.id)
        .where(BillLine.id.in_(unique_ids))
    )
    rows = rows_result.all()
    if len(rows) != len(unique_ids):
        raise ValueError("One or more bill_line_ids do not exist.")

    claim_items: list[ClaimItem] = []
    total_value = 0.0
    for line, bill in rows:
        if bill.distributor.strip().lower() != distributor.strip().lower():
            raise ValueError(
                f"Line {line.id} belongs to '{bill.distributor}', not '{distributor}'."
            )
        if line.shelf_qty is None or line.shelf_qty <= 0:
            raise ValueError(
                f"Line {line.id} ({line.medicine}) does not have a confirmed physical shelf_qty > 0."
            )
        if line.rate is None or line.rate <= 0:
            raise ValueError(f"Line {line.id} has an invalid rate.")

        line_val = round(float(line.shelf_qty) * float(line.rate), 2)
        total_value += line_val
        claim_items.append(
            ClaimItem(
                bill_line_id=line.id,
                shelf_qty=line.shelf_qty,
                rate=line.rate,
                line_value=line_val,
            )
        )

    claim = Claim(
        distributor=distributor.strip(),
        draft_text=draft_text,
        draft_source=draft_source,
        return_window_days=return_window_days,
        total_items=len(claim_items),
        total_value=round(total_value, 2),
        status=ClaimStatus.draft,
        items=claim_items,
    )
    session.add(claim)
    await session.flush()

    await record_audit_log(
        session,
        entity_type="claim",
        entity_id=claim.id,
        action="claim_draft_created",
        actor=actor,
        new_status=ClaimStatus.draft.value,
        details=f"items={claim.total_items} value={claim.total_value:.2f} source={draft_source}",
    )
    return claim


async def approve_claim_record(
    session: AsyncSession,
    claim: Claim,
    *,
    approved_by: str,
) -> Claim:
    if claim.status != ClaimStatus.draft:
        raise ValueError(f"Only 'draft' claims can be approved (current: '{claim.status.value}').")
    old = claim.status.value
    claim.status = ClaimStatus.approved
    claim.approved_at = datetime.now(timezone.utc)
    claim.approved_by = approved_by
    await session.flush()
    await record_audit_log(
        session,
        entity_type="claim",
        entity_id=claim.id,
        action="claim_approved",
        actor=approved_by,
        old_status=old,
        new_status=ClaimStatus.approved.value,
    )
    return claim


async def reject_claim_record(
    session: AsyncSession,
    claim: Claim,
    *,
    rejected_by: str,
    reason: str | None = None,
) -> Claim:
    if claim.status != ClaimStatus.draft:
        raise ValueError(f"Only 'draft' claims can be rejected (current: '{claim.status.value}').")
    old = claim.status.value
    claim.status = ClaimStatus.rejected
    claim.rejected_at = datetime.now(timezone.utc)
    claim.rejected_by = rejected_by
    claim.rejection_reason = reason
    await session.flush()
    await record_audit_log(
        session,
        entity_type="claim",
        entity_id=claim.id,
        action="claim_rejected",
        actor=rejected_by,
        old_status=old,
        new_status=ClaimStatus.rejected.value,
        details=reason,
    )
    return claim


async def mark_claim_exported(
    session: AsyncSession,
    claim: Claim,
    *,
    export_ref: str,
    actor: str,
) -> Claim:
    if claim.status != ClaimStatus.approved:
        raise ValueError(
            f"Only 'approved' claims may be marked exported (current: '{claim.status.value}')."
        )
    old = claim.status.value
    claim.export_status = "exported"
    claim.export_ref = export_ref
    claim.sent_at = datetime.now(timezone.utc)
    claim.status = ClaimStatus.sent
    await session.flush()
    await record_audit_log(
        session,
        entity_type="claim",
        entity_id=claim.id,
        action="claim_exported",
        actor=actor,
        old_status=old,
        new_status=ClaimStatus.sent.value,
        details=f"export_ref={export_ref}",
    )
    return claim
