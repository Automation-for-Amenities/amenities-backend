"""Print-queue job records (one per order item submitted to a printer). FR-3, FR-12.9, AC-9.8.

Status machine (worker-owned after enqueue):
  queued → submitting → submitted → completed
  any active state → failed | cancelled
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, UTCDateTime


class PrintQueueJob(Base):
    __tablename__ = "print_queue_jobs"
    __table_args__ = (UniqueConstraint("order_id", "idempotency_key", "order_item_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True, nullable=False)
    order_item_id: Mapped[UUID] = mapped_column(ForeignKey("order_items.id"), index=True, nullable=False)
    printer_id: Mapped[str] = mapped_column(String(150), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    applied_settings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    flagged_settings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    # Worker-owned fields (added for claim + CUPS submit loop)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cups_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
