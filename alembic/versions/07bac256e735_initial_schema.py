"""initial_schema

Revision ID: 07bac256e735
Revises:
Create Date: 2026-12-23

Creates all six domain tables from scratch.
Run with: alembic upgrade head
Roll back with: alembic downgrade -1
"""

from alembic import op
import sqlalchemy as sa


revision = "07bac256e735"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── bills ──────────────────────────────────────────────────────────────
    op.create_table(
        "bills",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("bill_id", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(10), nullable=False),
        sa.Column("distributor", sa.String(100), nullable=False),
        sa.Column("bill_date", sa.String(10), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending", "extracted", "validated",
                "reviewed", "needs_review", "error",
                name="billstatus",
            ),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("needs_review", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.UniqueConstraint("bill_id", name="uq_bills_bill_id"),
        sa.UniqueConstraint("sha256",  name="uq_bills_sha256"),
    )
    op.create_index("ix_bills_bill_id", "bills", ["bill_id"])
    op.create_index("ix_bills_sha256",  "bills", ["sha256"])

    # ── bill_lines ─────────────────────────────────────────────────────────
    op.create_table(
        "bill_lines",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id"), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("medicine", sa.String(200), nullable=True),
        sa.Column("batch", sa.String(50), nullable=True),
        sa.Column("expiry_raw", sa.String(20), nullable=True),
        sa.Column("expiry", sa.String(10), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("rate", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("shelf_qty", sa.Integer(), nullable=True),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("flagged", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("flag_reason", sa.Text(), nullable=True),
        sa.Column("validation_notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("bill_id", "line_no", name="uq_bill_line"),
    )
    op.create_index("ix_bill_lines_bill_id", "bill_lines", ["bill_id"])

    # ── distributors ───────────────────────────────────────────────────────
    op.create_table(
        "distributors",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("return_window_days", sa.Integer(), nullable=False, server_default="30"),
        sa.UniqueConstraint("name", name="uq_distributors_name"),
    )

    # ── return_items ───────────────────────────────────────────────────────
    op.create_table(
        "return_items",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("bill_line_id", sa.Integer(), sa.ForeignKey("bill_lines.id"), nullable=False),
        sa.Column("days_to_expiry", sa.Integer(), nullable=False),
        sa.Column("return_deadline", sa.String(10), nullable=False),
        sa.Column("value_rs", sa.Float(), nullable=True),
    )
    op.create_index("ix_return_items_bill_line_id", "return_items", ["bill_line_id"])

    # ── claims ─────────────────────────────────────────────────────────────
    op.create_table(
        "claims",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("distributor", sa.String(100), nullable=False),
        sa.Column("draft_text", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("draft", "approved", "rejected", "sent", name="claimstatus"),
            nullable=False,
            server_default="draft",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.String(100), nullable=True),
    )

    # ── llm_logs ───────────────────────────────────────────────────────────
    op.create_table(
        "llm_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "bill_id", sa.Integer(),
            sa.ForeignKey("bills.id"),
            nullable=True,
        ),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.Column("purpose", sa.String(100), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_llm_logs_bill_id", "llm_logs", ["bill_id"])


def downgrade() -> None:
    op.drop_table("llm_logs")
    op.drop_table("claims")
    op.drop_table("return_items")
    op.drop_table("distributors")
    op.drop_table("bill_lines")
    op.drop_table("bills")
    op.execute("DROP TYPE IF EXISTS billstatus")
    op.execute("DROP TYPE IF EXISTS claimstatus")
