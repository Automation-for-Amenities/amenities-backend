"""Persisted printer catalog (admin-managed). FR-8, FR-12.9, AC-6.3, AC-9.8.

printer_id is a stable API key (slug). queue_name is the OS-local spool/queue
name (CUPS queue, Windows printer share, etc.). Capabilities drive auto-routing
and flagging; live status comes from the worker-host inventory adapter when available.
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config_schema import PrinterCapabilities, PrinterConfig
from app.infrastructure.database.base import Base, UTCDateTime
from app.shared.utils import utcnow


class Printer(Base):
    __tablename__ = "printers"

    printer_id: Mapped[str] = mapped_column(String(150), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    queue_name: Mapped[str] = mapped_column(String(150), nullable=False)
    # Admin operational flag: online | offline | disabled (error is live-only from CUPS)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="online")
    capabilities: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Soft-hide from staff list without deleting history references
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    def to_config(self) -> PrinterConfig:
        caps = self.capabilities or {}
        return PrinterConfig(
            printer_id=self.printer_id,
            name=self.name,
            status=self.status if self.enabled else "offline",
            queue_name=self.queue_name,
            capabilities=PrinterCapabilities(
                paper_sizes=list(caps.get("paper_sizes") or ["A4"]),
                colour=bool(caps.get("colour", True)),
                duplex=bool(caps.get("duplex", True)),
                staple=bool(caps.get("staple", False)),
            ),
        )

    @staticmethod
    def from_config(cfg: PrinterConfig) -> "Printer":
        now = utcnow()
        return Printer(
            printer_id=cfg.printer_id,
            name=cfg.name,
            queue_name=cfg.queue_name or cfg.printer_id,
            status=cfg.status or "online",
            capabilities=cfg.capabilities.model_dump(mode="json"),
            enabled=True,
            created_at=now,
            updated_at=now,
        )
