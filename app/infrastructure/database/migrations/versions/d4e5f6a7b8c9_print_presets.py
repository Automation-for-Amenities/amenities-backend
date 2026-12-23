"""Add print_presets table for account-holder saved Print Settings (FR-7, AC-5.4).

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-10 00:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "print_presets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_print_presets")),
        sa.UniqueConstraint("owner_user_id", "name", name=op.f("uq_print_presets_owner_user_id")),
    )
    op.create_index(op.f("ix_print_presets_owner_user_id"), "print_presets", ["owner_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_print_presets_owner_user_id"), table_name="print_presets")
    op.drop_table("print_presets")
