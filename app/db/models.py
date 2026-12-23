"""
app/db/models.py

SQLAlchemy ORM models.  One table per domain concept so each can be queried,
updated and audited independently.
"""

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    """Shared base class so Alembic can discover all models automatically."""


# ── Enums ─────────────────────────────────────────────────────────────────────

class BillStatus(str, enum.Enum):
    pending   = "pending"
    extracted = "extracted"
    validated = "validated"
    reviewed  = "reviewed"
    error     = "error"


class ClaimStatus(str, enum.Enum):
    draft    = "draft"
    approved = "approved"
    rejected = "rejected"
    sent     = "sent"


# ── Tables ────────────────────────────────────────────────────────────────────

class Bill(Base):
    """One uploaded distributor bill."""

    __tablename__ = "bills"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bill_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(String(10))          # "pdf" | "photo"
    distributor: Mapped[str] = mapped_column(String(100))
    bill_date: Mapped[str | None] = mapped_column(String(10))   # YYYY-MM-DD
    status: Mapped[BillStatus] = mapped_column(
        Enum(BillStatus), default=BillStatus.pending
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    raw_text: Mapped[str | None] = mapped_column(Text)          # OCR / pdfplumber output
    lines: Mapped[list["BillLine"]] = relationship(back_populates="bill", cascade="all, delete-orphan")


class BillLine(Base):
    """One medicine line extracted from a bill."""

    __tablename__ = "bill_lines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    medicine: Mapped[str | None] = mapped_column(String(200))
    batch: Mapped[str | None] = mapped_column(String(50))
    expiry: Mapped[str | None] = mapped_column(String(10))      # YYYY-MM after normalisation
    quantity: Mapped[int | None] = mapped_column(Integer)
    rate: Mapped[float | None] = mapped_column(Float)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_notes: Mapped[str | None] = mapped_column(Text)
    bill: Mapped["Bill"] = relationship(back_populates="lines")


class Distributor(Base):
    """Known distributors and their return-window policy (days)."""

    __tablename__ = "distributors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    return_window_days: Mapped[int] = mapped_column(Integer, default=30)


class ReturnItem(Base):
    """A single medicine line flagged as nearing expiry inside the return window."""

    __tablename__ = "return_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bill_line_id: Mapped[int] = mapped_column(ForeignKey("bill_lines.id"))
    days_to_expiry: Mapped[int] = mapped_column(Integer)
    return_deadline: Mapped[str] = mapped_column(String(10))   # YYYY-MM-DD


class Claim(Base):
    """A drafted return claim for one distributor, covering multiple return items."""

    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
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


class LLMLog(Base):
    """Audit trail for every call made to the Gemini model (Rule 8)."""

    __tablename__ = "llm_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    purpose: Mapped[str] = mapped_column(String(100))           # e.g. "extraction"
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)
    success: Mapped[bool] = mapped_column(Boolean)
    error_message: Mapped[str | None] = mapped_column(Text)
    # Raw prompt/response are NOT stored here — Rule 8 forbids logging personal data.
