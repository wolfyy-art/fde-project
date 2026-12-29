"""phase2_workflow_and_audit

Revision ID: a1b2c3d4e5f6
Revises: 07bac256e735
Create Date: 2026-12-29

Adds invoice_number, human correction fields, claim rejection/export fields,
claim_items table (duplicate claim prevention), and audit_logs table.
"""

import sqlalchemy as sa
from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "07bac256e735"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bills", sa.Column("invoice_number", sa.String(64), nullable=True))
    op.create_index("ix_bills_invoice_number", "bills", ["invoice_number"])

    op.add_column(
        "bill_lines",
        sa.Column("human_corrected", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "bill_lines",
        sa.Column("corrected_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column("claims", sa.Column("draft_source", sa.String(20), nullable=True))
    op.add_column("claims", sa.Column("return_window_days", sa.Integer(), nullable=True))
    op.add_column(
        "claims", sa.Column("total_items", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "claims", sa.Column("total_value", sa.Float(), nullable=False, server_default="0")
    )
    op.add_column("claims", sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("claims", sa.Column("rejected_by", sa.String(100), nullable=True))
    op.add_column("claims", sa.Column("rejection_reason", sa.Text(), nullable=True))
    op.add_column("claims", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("claims", sa.Column("export_status", sa.String(30), nullable=True))
    op.add_column("claims", sa.Column("export_ref", sa.String(255), nullable=True))

    op.create_table(
        "claim_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("claim_id", sa.Integer(), sa.ForeignKey("claims.id"), nullable=False),
        sa.Column("bill_line_id", sa.Integer(), sa.ForeignKey("bill_lines.id"), nullable=False),
        sa.Column("shelf_qty", sa.Integer(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("line_value", sa.Float(), nullable=False),
        sa.UniqueConstraint("bill_line_id", name="uq_claim_item_bill_line"),
    )
    op.create_index("ix_claim_items_claim_id", "claim_items", ["claim_id"])
    op.create_index("ix_claim_items_bill_line_id", "claim_items", ["bill_line_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("old_status", sa.String(40), nullable=True),
        sa.Column("new_status", sa.String(40), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_audit_logs_entity_type", "audit_logs", ["entity_type"])
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("claim_items")
    for col in (
        "export_ref", "export_status", "sent_at", "rejection_reason",
        "rejected_by", "rejected_at", "total_value", "total_items",
        "return_window_days", "draft_source",
    ):
        op.drop_column("claims", col)
    op.drop_column("bill_lines", "corrected_at")
    op.drop_column("bill_lines", "human_corrected")
    op.drop_index("ix_bills_invoice_number", table_name="bills")
    op.drop_column("bills", "invoice_number")
