"""Add worker fields on print_queue_jobs (claim + CUPS submit).

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-13 20:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("print_queue_jobs", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("print_queue_jobs", sa.Column("cups_job_id", sa.String(length=64), nullable=True))
    op.add_column("print_queue_jobs", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column(
        "print_queue_jobs",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(op.f("ix_print_queue_jobs_status"), "print_queue_jobs", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_print_queue_jobs_status"), table_name="print_queue_jobs")
    op.drop_column("print_queue_jobs", "attempt_count")
    op.drop_column("print_queue_jobs", "error_message")
    op.drop_column("print_queue_jobs", "cups_job_id")
    op.drop_column("print_queue_jobs", "updated_at")
