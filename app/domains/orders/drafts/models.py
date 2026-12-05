"""Draft (pre-submission) persistence: FR-11.10 to FR-11.15."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String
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
