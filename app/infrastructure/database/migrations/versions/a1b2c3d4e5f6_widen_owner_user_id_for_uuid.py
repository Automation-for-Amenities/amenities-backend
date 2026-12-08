"""Widen owner/actor user id columns to hold hyphenated UUID strings.

Revision ID: a1b2c3d4e5f6
Revises: 38e0baf0d04c
Create Date: 2026-12-08 00:24:00.000000

Context
-------
``users.id`` is UUID (canonical string form is 36 characters with hyphens).
JWT ``sub`` is ``str(user.id)`` (36 chars).  ``orders.owner_user_id``,
``drafts.owner_user_id`` and ``audit_logs.actor_user_id`` were ``String(32)``,
which truncates or rejects a hyphenated UUID on PostgreSQL.

Strategy chosen: widen to ``String(36)`` and keep a soft (nullable, no FK)
reference.  Hard FK to ``users.id`` is deferred — guests leave these null
(FR-6), and audit rows must survive user deletion.

No row rewrite is required for empty / early databases.  Existing 32-char
values (if any) remain valid prefixes only by accident; production should
have no owned orders yet when this lands.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "38e0baf0d04c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Columns that store a user id as text (JWT sub / str(UUID)).
_TARGETS = (
    ("orders", "owner_user_id"),
    ("drafts", "owner_user_id"),
    ("audit_logs", "actor_user_id"),
)


def upgrade() -> None:
    for table, column in _TARGETS:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(length=32),
            type_=sa.String(length=36),
            existing_nullable=True,
        )


def downgrade() -> None:
    # Fails on PostgreSQL if any value is longer than 32 characters.
    for table, column in _TARGETS:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(length=36),
            type_=sa.String(length=32),
            existing_nullable=True,
        )
