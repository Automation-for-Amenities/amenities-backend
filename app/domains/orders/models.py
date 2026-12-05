from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, UTCDateTime


class Draft(Base):  # FR-11.10..12, FR-11.14
    __tablename__ = "drafts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    default_settings: Mapped[dict] = mapped_column(JSON)
    client_ip: Mapped[str] = mapped_column(String(45), index=True)
    owner_user_id: Mapped[str | None] = mapped_column(String(32))
    ttl_seconds: Mapped[int] = mapped_column(Integer)  # frozen at creation (AC-9.12)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    absolute_expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class DraftItem(Base):
    __tablename__ = "draft_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey("drafts.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    storage_id: Mapped[str] = mapped_column(String(32), unique=True)
    original_filename: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    detected_type: Mapped[str] = mapped_column(String(10))
    page_count: Mapped[int] = mapped_column(Integer)
    page_count_source: Mapped[str] = mapped_column(String(20))  # detected | customer_confirmed
    settings: Mapped[dict] = mapped_column(JSON)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)


class DraftTombstone(Base):
    """Minimal record (no files, no settings) so a gone draft answers 410 instead of 404
    (AC-9.9, AC-9.11). Removed by the sweeper after a grace period."""
    __tablename__ = "draft_tombstones"

    draft_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(20))  # expired | discarded | submitted
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)


class Order(Base):  # FR-11.1
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    pickup_code: Mapped[str] = mapped_column(String(14), unique=True)
    code_status: Mapped[str] = mapped_column(String(10), default="active")
    status_token: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    payment_status: Mapped[str] = mapped_column(String(10))
    payment_method: Mapped[str] = mapped_column(String(10))
    contact_name: Mapped[str | None] = mapped_column(String(100))
    contact_phone: Mapped[str | None] = mapped_column(String(20), index=True)
    recovery_pin_hash: Mapped[str | None] = mapped_column(String(200))
    owner_user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    retention_expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)  # FR-5


class OrderItem(Base):  # FR-11.3, FR-11.7 snapshot
    __tablename__ = "order_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    storage_id: Mapped[str] = mapped_column(String(32), unique=True)
    original_filename: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int] = mapped_column(Integer)
    page_count_source: Mapped[str] = mapped_column(String(20))
    settings: Mapped[dict] = mapped_column(JSON)
    line_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    printed: Mapped[bool] = mapped_column(Boolean, default=False)
    printed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
