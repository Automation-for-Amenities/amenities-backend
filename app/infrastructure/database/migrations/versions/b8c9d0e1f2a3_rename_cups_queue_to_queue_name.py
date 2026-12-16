"""Rename printers.cups_queue → queue_name (OS-agnostic spool name).

Revision ID: b8c9d0e1f2a3
Revises: 33c596f16252
Create Date: 2026-12-16 22:30:00.000000

Supports independent worker deploy: queue_name is CUPS queue, Windows
printer share, or any backend destination string (FR-3, FR-12.9).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "33c596f16252"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "printers",
        "cups_queue",
        new_column_name="queue_name",
        existing_type=sa.String(length=150),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "printers",
        "queue_name",
        new_column_name="cups_queue",
        existing_type=sa.String(length=150),
        existing_nullable=False,
    )
