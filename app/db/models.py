"""
app/db/models.py

SQLAlchemy ORM models.  One table per domain concept so each can be queried,
updated and audited independently.

Column naming convention
  - Every PK is `id` (BigInteger autoincrement).
  - FK columns that point to bills.id are named `bill_pk` in Python
    (mapped to DB column "bill_id") so they don't shadow the string
    Bill.bill_id attribute used elsewhere.
"""

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    """Shared base so Alembic discovers all models via metadata."""


# ── Enums ─────────────────────────────────────────────────────────────────────

class BillStatus(str, enum.Enum):
    pending   = "pending"
    extracted = "extracted"
    validated = "validated"
    reviewed  = "reviewed"
    needs_review = "needs_review"   # LLM failed or schema invalid; human must check
    error     = "error"


class ClaimStatus(str, enum.Enum):
    draft    = "draft"
    approved = "approved"
    rejected = "rejected"
    sent     = "sent"


# ── Bill ──────────────────────────────────────────────────────────────────────

class Bill(Base):
    """
    One uploaded distributor bill.

    sha256 is used for duplicate detection: if the same file is uploaded
    again the endpoint returns the existing record instead of re-processing.
    """

    __tablename__ = "bills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bill_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(String(10))      # "pdf" | "photo"
    distributor: Mapped[str] = mapped_column(String(100))
    bill_date: Mapped[str | None] = mapped_column(String(10))   # YYYY-MM-DD
    sha256: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[BillStatus] = mapped_column(
        Enum(BillStatus), default=BillStatus.pending
    )
    needs_review: Mapped[bool] = mapped_column(
        Boolean, default=False,
        comment="True when LLM failed or produced invalid output — awaits human check"
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    raw_text: Mapped[str | None] = mapped_column(Text)      # pdfplumber / OCR output

    lines: Mapped[list["BillLine"]] = relationship(
        back_populates="bill", cascade="all, delete-orphan"
    )
    llm_logs: Mapped[list["LLMLog"]] = relationship(
        back_populates="bill", cascade="all, delete-orphan"
    )


# ── BillLine ──────────────────────────────────────────────────────────────────

class BillLine(Base):
    """
    One medicine line extracted from a bill.

    confidence is the LLM's self-reported certainty (0–1).  Lines below
    the configured threshold are flagged for human review.
    shelf_qty is set by the owner after reviewing near-expiry stock —
    it may differ from the billed quantity if stock was partially sold.
    """

    __tablename__ = "bill_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # FK to bills.id — Python attr named bill_pk to avoid shadowing Bill.bill_id
    bill_pk: Mapped[int] = mapped_column(
        "bill_id", ForeignKey("bills.id"), index=True
    )
    line_no: Mapped[int] = mapped_column(Integer)
    medicine: Mapped[str | None] = mapped_column(String(200))
    batch: Mapped[str | None] = mapped_column(String(50))
    expiry_raw: Mapped[str | None] = mapped_column(
        String(20),
        comment="Expiry exactly as printed on the bill"
    )
    expiry: Mapped[str | None] = mapped_column(
        String(10),
        comment="Canonical YYYY-MM after normalisation; NULL if unparseable"
    )
    quantity: Mapped[int | None] = mapped_column(Integer)
    rate: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(
        Float,
        comment="LLM confidence in this line (0–1); NULL for regex-extracted lines"
    )
    shelf_qty: Mapped[int | None] = mapped_column(
        Integer,
        comment="Actual shelf quantity confirmed by owner; may differ from billed quantity"
    )
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    flagged: Mapped[bool] = mapped_column(
        Boolean, default=False,
        comment="True when line fails any validation check or confidence is below threshold"
    )
    flag_reason: Mapped[str | None] = mapped_column(
        Text,
        comment="Human-readable explanation of why this line is flagged"
    )
    validation_notes: Mapped[str | None] = mapped_column(Text)

    bill: Mapped["Bill"] = relationship(back_populates="lines")

    __table_args__ = (
        UniqueConstraint("bill_id", "line_no", name="uq_bill_line"),
    )


# ── Distributor ───────────────────────────────────────────────────────────────

class Distributor(Base):
    """
    Known distributor and their return-window policy.

    return_window_days is editable by the owner because distributors
    change their policies and new distributors are added over time.
    """

    __tablename__ = "distributors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    return_window_days: Mapped[int] = mapped_column(Integer, default=30)


# ── ReturnItem ────────────────────────────────────────────────────────────────

class ReturnItem(Base):
    """
    A single medicine line flagged as nearing expiry inside the return window.

    value_rs = shelf_qty * rate — computed and stored here so the claim
    drafter has it without joining back to BillLine each time.
    """

    __tablename__ = "return_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bill_line_id: Mapped[int] = mapped_column(
        ForeignKey("bill_lines.id"), index=True
    )
    days_to_expiry: Mapped[int] = mapped_column(Integer)
    return_deadline: Mapped[str] = mapped_column(String(10))    # YYYY-MM-DD
    value_rs: Mapped[float | None] = mapped_column(
        Float,
        comment="shelf_qty * rate at time of flagging"
    )

    bill_line: Mapped["BillLine"] = relationship()


# ── Claim ─────────────────────────────────────────────────────────────────────

class Claim(Base):
    """
    A drafted return claim for one distributor.

    Nothing is sent externally until status transitions to 'sent',
    which requires explicit human approval (Rule 7).
    """

    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    distributor: Mapped[str] = mapped_column(String(100))
    draft_text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ClaimStatus] = mapped_column(
        Enum(ClaimStatus), default=ClaimStatus.draft
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(100))


# ── LLMLog ────────────────────────────────────────────────────────────────────

class LLMLog(Base):
    """
    Audit trail for every Gemini call (Rule 8).

    Raw prompts and responses are NOT stored — they may contain PII.
    bill_pk links the log entry to the bill being processed so we can
    calculate per-bill LLM cost later.
    """

    __tablename__ = "llm_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Nullable FK — some LLM calls (e.g. claim drafting) may not map to a single bill
    bill_pk: Mapped[int | None] = mapped_column(
        "bill_id", ForeignKey("bills.id"), nullable=True, index=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    purpose: Mapped[str] = mapped_column(String(100))   # "extraction" | "claim_draft"
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)
    success: Mapped[bool] = mapped_column(Boolean)
    error_message: Mapped[str | None] = mapped_column(Text)

    bill: Mapped["Bill | None"] = relationship(back_populates="llm_logs")
