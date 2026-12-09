"""Add print_queue_jobs for staff print-queue submission (S-07 | FR-3, FR-12.9, AC-9.8).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-10 03:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "print_queue_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("order_item_id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("applied_settings", sa.JSON(), nullable=False),
        sa.Column("flagged_settings", sa.JSON(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("submitted_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_print_queue_jobs_order_id_orders")),
        sa.ForeignKeyConstraint(["order_item_id"], ["order_items.id"], name=op.f("fk_print_queue_jobs_order_item_id_order_items")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_print_queue_jobs")),
        sa.UniqueConstraint("order_id", "idempotency_key", "order_item_id", name=op.f("uq_print_queue_jobs_order_id")),
    )
    op.create_index(op.f("ix_print_queue_jobs_order_id"), "print_queue_jobs", ["order_id"], unique=False)
    op.create_index(op.f("ix_print_queue_jobs_order_item_id"), "print_queue_jobs", ["order_item_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_print_queue_jobs_order_item_id"), table_name="print_queue_jobs")
    op.drop_index(op.f("ix_print_queue_jobs_order_id"), table_name="print_queue_jobs")
    op.drop_table("print_queue_jobs")
