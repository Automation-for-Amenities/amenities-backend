"""Admin-managed printers catalog table.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-14 17:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "printers",
        sa.Column("printer_id", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("cups_queue", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("printer_id", name=op.f("pk_printers")),
    )
    op.create_index(op.f("ix_printers_cups_queue"), "printers", ["cups_queue"], unique=False)
    op.create_index(op.f("ix_printers_enabled"), "printers", ["enabled"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_printers_enabled"), table_name="printers")
    op.drop_index(op.f("ix_printers_cups_queue"), table_name="printers")
    op.drop_table("printers")
