"""Submitted-order persistence: FR-11.1 to FR-11.9. Independent of drafts.

All table primary keys and FKs use UUID for consistency with users.id.
storage_id remains an opaque 32-hex filesystem key (not a table PK).
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, UTCDateTime


class Order(Base):  # FR-11.1
    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    pickup_code: Mapped[str] = mapped_column(String(14), unique=True)
    code_status: Mapped[str] = mapped_column(String(10), default="active")
    status_token: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    payment_status: Mapped[str] = mapped_column(String(10))
    payment_method: Mapped[str] = mapped_column(String(10))
    contact_name: Mapped[str | None] = mapped_column(String(100))
    contact_phone: Mapped[str | None] = mapped_column(String(20), index=True)
    recovery_pin_hash: Mapped[str | None] = mapped_column(String(200))
    owner_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    retention_expires_at: Mapped[datetime] = mapped_column(
        UTCDateTime, index=True
    )  # FR-5


class OrderItem(Base):  # FR-11.3, FR-11.7 snapshot
    __tablename__ = "order_items"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    storage_id: Mapped[str] = mapped_column(
        String(32), unique=True
    )  # filesystem key, not a table PK
    original_filename: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    detected_type: Mapped[str] = mapped_column(String(10))
    page_count: Mapped[int] = mapped_column(Integer)
    page_count_source: Mapped[str] = mapped_column(String(20))
    settings: Mapped[dict] = mapped_column(JSON)
    line_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    printed: Mapped[bool] = mapped_column(Boolean, default=False)
    printed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Payment(Base):  # FR-11.8: recorded against the order as a whole
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("order_id", "idempotency_key"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    method: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    reference: Mapped[str | None] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    recorded_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True)
    )  # staff user id; None = customer/online
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime)


class PrintPreset(Base):  # FR-7, AC-5.4 — account-holder saved Print Settings
    __tablename__ = "print_presets"
    __table_args__ = (UniqueConstraint("owner_user_id", "name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    owner_user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    settings: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
