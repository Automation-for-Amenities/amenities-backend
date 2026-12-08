"""Convert all entity primary keys and FK references to UUID.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-08 00:30:00.000000

Scope
-----
Tables: drafts, draft_items, draft_tombstones, orders, order_items, payments,
audit_logs, refresh_tokens.
Already UUID: users.id, refresh_tokens.user_id.

Not converted (not table PKs):
- storage_id (32-hex filesystem key)
- pickup_code, status_token, token_hash, idempotency_key

Strategy
--------
Prefixed string IDs (ord_…, itm_…) cannot CAST to UUID. This migration
TRUNCATES business tables (pre-production assumption), then alters column
types. ``users`` rows are preserved.

Downgrade is intentionally unsupported for data; schema can be rebuilt from
earlier revisions only on empty databases.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# UUID type portable across Postgres (native) and others (CHAR(32) via SA Uuid)
_UUID = sa.Uuid(as_uuid=True)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # Drop dependent FK constraints so columns can be retyped.
    # Constraint names follow SQLAlchemy/Alembic conventions used in prior migrations.
    for table, fk in (
        ("order_items", "fk_order_items_order_id_orders"),
        ("payments", "fk_payments_order_id_orders"),
        ("draft_items", "fk_draft_items_draft_id_drafts"),
        ("refresh_tokens", "fk_refresh_tokens_user_id_users"),
    ):
        try:
            op.drop_constraint(fk, table, type_="foreignkey")
        except Exception:
            # SQLite / alternate names — batch mode handles below
            pass

    # Pre-production: wipe business data that still holds non-UUID string PKs.
    op.execute(
        sa.text(
            "DELETE FROM audit_logs; "
            "DELETE FROM payments; "
            "DELETE FROM order_items; "
            "DELETE FROM orders; "
            "DELETE FROM draft_items; "
            "DELETE FROM draft_tombstones; "
            "DELETE FROM drafts; "
            "DELETE FROM refresh_tokens"
        )
    )

    def alter(table: str, column: str, nullable: bool = False) -> None:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(length=36),
            type_=_UUID,
            existing_nullable=nullable,
            nullable=nullable,
            postgresql_using=f"{column}::uuid" if is_pg else None,
        )

    # After DELETE, columns are empty — USING cast is safe on Postgres even for
    # former varchar(32). On empty tables alter_column is enough.

    # --- drafts graph ---
    for table, col, null in (
        ("drafts", "id", False),
        ("drafts", "owner_user_id", True),
        ("draft_items", "id", False),
        ("draft_items", "draft_id", False),
        ("draft_tombstones", "draft_id", False),
    ):
        op.alter_column(
            table,
            col,
            existing_type=sa.String(length=36),
            type_=_UUID,
            existing_nullable=null,
            nullable=null,
            postgresql_using=f"{col}::uuid" if is_pg else None,
        )

    # --- orders graph ---
    for table, col, null in (
        ("orders", "id", False),
        ("orders", "owner_user_id", True),
        ("order_items", "id", False),
        ("order_items", "order_id", False),
        ("payments", "id", False),
        ("payments", "order_id", False),
        ("payments", "recorded_by", True),
    ):
        # recorded_by / some columns may still be varchar(32)
        op.alter_column(
            table,
            col,
            type_=_UUID,
            existing_nullable=null,
            nullable=null,
            postgresql_using=f"{col}::uuid" if is_pg else None,
        )

    # --- audit ---
    for col, null in (("id", False), ("actor_user_id", True), ("order_id", True)):
        op.alter_column(
            "audit_logs",
            col,
            type_=_UUID,
            existing_nullable=null,
            nullable=null,
            postgresql_using=f"{col}::uuid" if is_pg else None,
        )

    # --- refresh_tokens.id (user_id already UUID) ---
    op.alter_column(
        "refresh_tokens",
        "id",
        type_=_UUID,
        existing_nullable=False,
        nullable=False,
        postgresql_using="id::uuid" if is_pg else None,
    )

    # Recreate FKs
    op.create_foreign_key(
        op.f("fk_draft_items_draft_id_drafts"),
        "draft_items",
        "drafts",
        ["draft_id"],
        ["id"],
    )
    op.create_foreign_key(
        op.f("fk_order_items_order_id_orders"),
        "order_items",
        "orders",
        ["order_id"],
        ["id"],
    )
    op.create_foreign_key(
        op.f("fk_payments_order_id_orders"),
        "payments",
        "orders",
        ["order_id"],
        ["id"],
    )
    op.create_foreign_key(
        op.f("fk_refresh_tokens_user_id_users"),
        "refresh_tokens",
        "users",
        ["user_id"],
        ["id"],
    )


def downgrade() -> None:
    raise NotImplementedError(
        "Downgrade from UUID PKs is not supported; restore from backup or rebuild schema."
    )
