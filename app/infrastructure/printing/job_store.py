"""SQLAlchemy implementation of ports.PrintJobStore.

Owns all claim / status transitions and audit writes for the print queue.
The worker runtime never touches ORM models directly.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config_schema import SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.orders.models import OrderItem
from app.domains.printing.models import PrintQueueJob
from app.domains.printing.ports import ClaimedJob, ItemPrintContext, PrinterTarget
from app.shared.enums import ActorType, AuditAction
from app.shared.utils import utcnow

log = logging.getLogger(__name__)

_CLAIM_STATUS = "submitting"


class SqlAlchemyPrintJobStore:
    """PrintJobStore backed by print_queue_jobs + order_items + SystemConfig."""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        config_provider,  # ConfigProvider
    ) -> None:
        self._sessionmaker = sessionmaker
        self._config_provider = config_provider

    async def claim_next(self) -> ClaimedJob | None:
        async with self._sessionmaker() as session:
            stmt = (
                select(PrintQueueJob)
                .where(PrintQueueJob.status == "queued")
                .order_by(PrintQueueJob.created_at.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            job = await session.scalar(stmt)
            if job is None:
                return None
            now = utcnow()
            job.status = _CLAIM_STATUS
            job.attempt_count = int(job.attempt_count or 0) + 1
            job.updated_at = now
            job.error_message = None
            await session.commit()
            claimed = ClaimedJob(
                id=job.id,
                order_id=job.order_id,
                order_item_id=job.order_item_id,
                printer_id=job.printer_id,
                attempt_count=int(job.attempt_count),
                applied_settings=list(job.applied_settings or []),
                flagged_settings=list(job.flagged_settings or []),
            )
            log.info("claimed job %s (attempt %d)", claimed.id, claimed.attempt_count)
            return claimed

    async def load_item(self, order_item_id: UUID) -> ItemPrintContext | None:
        async with self._sessionmaker() as session:
            item = await session.scalar(select(OrderItem).where(OrderItem.id == order_item_id))
            if item is None:
                return None
            return ItemPrintContext(
                order_item_id=item.id,
                storage_id=item.storage_id,
                original_filename=item.original_filename,
                detected_type=item.detected_type or "",
                settings=dict(item.settings or {}),
                already_printed=bool(item.printed),
            )

    async def resolve_printer(self, printer_id: str) -> PrinterTarget | None:
        cfg: SystemConfig = await self._config_provider.get()
        for p in cfg.printers:
            if p.printer_id == printer_id:
                return PrinterTarget(
                    printer_id=p.printer_id,
                    name=p.name,
                    status=p.status,
                    queue_name=getattr(p, "queue_name", None) or p.printer_id,
                    capabilities={
                        "paper_sizes": list(p.capabilities.paper_sizes),
                        "colour": p.capabilities.colour,
                        "duplex": p.capabilities.duplex,
                        "staple": p.capabilities.staple,
                    },
                )
        return None

    async def mark_submitted(
        self, job_id: UUID, *, job_ref: str, backend: str, queue: str,
    ) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(PrintQueueJob, job_id)
            if job is None:
                return
            job.status = "submitted"
            job.cups_job_id = job_ref
            job.updated_at = utcnow()
            job.error_message = None
            record_audit(
                session, AuditAction.PRINT_SUBMITTED,
                actor_type=ActorType.SYSTEM,
                order_id=job.order_id,
                details={
                    "print_queue_job_id": str(job.id),
                    "cups_job_id": job_ref,
                    "backend": backend,
                    "printer_id": job.printer_id,
                    "queue": queue,
                    "phase": "cups_accepted",
                },
            )
            await session.commit()
            log.info("submitted job %s → %s via %s (queue=%s)", job_id, job_ref, backend, queue)

    async def mark_completed(
        self, job_id: UUID, *, order_item_id: UUID, job_ref: str | None,
    ) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(PrintQueueJob, job_id)
            if job is None:
                return
            now = utcnow()
            job.status = "completed"
            job.updated_at = now
            item = await session.get(OrderItem, order_item_id)
            if item is not None and not item.printed:
                item.printed = True
                item.printed_at = now
            record_audit(
                session, AuditAction.FILE_PRINTED,
                actor_type=ActorType.SYSTEM,
                order_id=job.order_id,
                details={
                    "print_queue_job_id": str(job.id),
                    "order_item_id": str(order_item_id),
                    "cups_job_id": job_ref or job.cups_job_id,
                    "printer_id": job.printer_id,
                },
            )
            await session.commit()
            log.info("completed job %s", job_id)

    async def mark_failed(self, job_id: UUID, message: str) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(PrintQueueJob, job_id)
            if job is None:
                return
            job.status = "failed"
            job.error_message = message[:2000]
            job.updated_at = utcnow()
            await session.commit()
            log.error("job %s failed: %s", job_id, message)

    async def requeue(self, job_id: UUID, message: str) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(PrintQueueJob, job_id)
            if job is None:
                return
            job.status = "queued"
            job.error_message = message[:2000]
            job.updated_at = utcnow()
            await session.commit()
            log.warning("job %s re-queued: %s", job_id, message)

    async def reclaim_stale(self, *, stale_after_seconds: int = 300) -> int:
        cutoff = utcnow() - timedelta(seconds=stale_after_seconds)
        async with self._sessionmaker() as session:
            result = await session.execute(
                update(PrintQueueJob)
                .where(
                    PrintQueueJob.status == _CLAIM_STATUS,
                    PrintQueueJob.updated_at.is_not(None),
                    PrintQueueJob.updated_at < cutoff,
                )
                .values(status="queued", error_message="reclaimed after stale submitting")
            )
            await session.commit()
            return int(result.rowcount or 0)
