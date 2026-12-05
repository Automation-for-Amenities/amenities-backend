"""payments, order updated_at, item detected_type

Revision ID: eb4e56bbd32d
Revises: 393adaf28691
Create Date: 2026-12-05 21:37:39.216730

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'eb4e56bbd32d'
down_revision: Union[str, Sequence[str], None] = '393adaf28691'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- new table -------------------------------------------------------
    op.create_table(
        'payments',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('order_id', sa.String(length=32), nullable=False),
        sa.Column('method', sa.String(length=10), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('reference', sa.String(length=100), nullable=True),
        sa.Column('idempotency_key', sa.String(length=64), nullable=False),
        sa.Column('recorded_by', sa.String(length=32), nullable=True),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_payments_order_id_orders')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
        sa.UniqueConstraint('order_id', 'idempotency_key', name=op.f('uq_payments_order_id')),
    )
    op.create_index(op.f('ix_payments_order_id'), 'payments', ['order_id'], unique=False)

    # --- orders.updated_at: add nullable, backfill, then NOT NULL -----------
    op.add_column('orders', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE orders SET updated_at = created_at")
    op.alter_column('orders', 'updated_at', existing_type=sa.DateTime(timezone=True), nullable=False)

    # --- order_items.detected_type: add nullable, backfill, then NOT NULL ---
    op.add_column('order_items', sa.Column('detected_type', sa.String(length=10), nullable=True))
    op.execute("""
        UPDATE order_items SET detected_type = CASE
            WHEN lower(original_filename) LIKE '%.pdf'  THEN 'pdf'
            WHEN lower(original_filename) LIKE '%.png'  THEN 'png'
            WHEN lower(original_filename) LIKE '%.jpg'  THEN 'jpg'
            WHEN lower(original_filename) LIKE '%.jpeg' THEN 'jpg'
            WHEN lower(original_filename) LIKE '%.docx' THEN 'docx'
            ELSE 'pdf' END
    """)
    op.alter_column('order_items', 'detected_type', existing_type=sa.String(length=10), nullable=False)


def downgrade() -> None:
    op.drop_column('order_items', 'detected_type')
    op.drop_column('orders', 'updated_at')
    op.drop_index(op.f('ix_payments_order_id'), table_name='payments')
    op.drop_table('payments')