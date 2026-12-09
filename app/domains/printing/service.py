"""Staff printing: list printers and submit items to the print queue (S-06, S-07)."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import PrinterConfig, SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.orders.models import Order, OrderItem
from app.domains.printing.models import PrintQueueJob
from app.domains.printing.queue import LocalSpoolQueue, map_settings
from app.infrastructure.storage.local import LocalFileStorage
from app.shared.enums import ActorType, AuditAction
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.utils import new_uuid, parse_uuid, utcnow


class PrintingService:
    def __init__(
        self,
        session: AsyncSession,
        config: SystemConfig,
        storage: LocalFileStorage,
        queue: LocalSpoolQueue,
    ) -> None:
        self.session = session
        self.config = config
        self.storage = storage
        self.queue = queue

    def list_printers(self) -> list[dict]:
        """S-06 | FR-3, FR-12.9, AC-9.8."""
        return [
            {
                "printer_id": p.printer_id,
                "name": p.name,
                "status": p.status,
                "capabilities": {
                    "paper_sizes": list(p.capabilities.paper_sizes),
                    "colour": p.capabilities.colour,
                    "duplex": p.capabilities.duplex,
                    "staple": p.capabilities.staple,
                },
            }
            for p in self.config.printers
        ]

    def _printer(self, printer_id: str) -> PrinterConfig:
        for p in self.config.printers:
            if p.printer_id == printer_id:
                return p
        raise AppError(404, "NOT_FOUND", "Printer not found.")

    async def _items_for_print(
        self, order: Order, item_ids: str | list[str],
    ) -> list[OrderItem]:
        rows = list(await self.session.scalars(
            select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position)
        ))
        if not rows:
            raise AppError(422, "VALIDATION_ERROR", "Order has no files.",
                           details=[{"field": "item_ids", "message": "Nothing to print."}])
        if item_ids == "all" or item_ids is None:
            return rows
        if not isinstance(item_ids, list) or not item_ids:
            raise validation_error([FieldError("item_ids", "Provide 'all' or a non-empty list of item ids.")])
        by_id = {str(i.id): i for i in rows}
        missing = [t for t in item_ids if t not in by_id]
        if missing:
            raise AppError(404, "NOT_FOUND", "File not found in this order.")
        # preserve request order, de-dupe
        return [by_id[t] for t in dict.fromkeys(item_ids)]

    async def submit_print(
        self,
        order: Order,
        *,
        printer_id: str,
        item_ids: str | list[str],
        idempotency_key: str,
        actor_type: ActorType,
        actor_id: str | UUID | None,
        client_ip: str | None,
    ) -> dict:
        """S-07: one queue job per file with its own Print Settings (AC-9.8)."""
        printer = self._printer(printer_id)
        if printer.status != "online":
            raise AppError(409, "PRINTER_UNAVAILABLE", f"Printer is {printer.status}.")

        items = await self._items_for_print(order, item_ids)

        # Idempotent replay: same order + key → return existing jobs for those items.
        existing = list(await self.session.scalars(
            select(PrintQueueJob).where(
                PrintQueueJob.order_id == order.id,
                PrintQueueJob.idempotency_key == idempotency_key,
            )
        ))
        if existing:
            by_item = {str(j.order_item_id): j for j in existing}
            if all(str(it.id) in by_item for it in items):
                return {"jobs": [self._job_view(by_item[str(it.id)]) for it in items]}

        actor_uuid = parse_uuid(actor_id) if actor_id else None
        jobs_out: list[dict] = []
        now = utcnow()

        for it in items:
            mapped = map_settings(it.settings, printer)
            job_id = new_uuid()
            storage_path = None
            try:
                storage_path = self.storage.path(it.storage_id)
            except Exception:
                storage_path = None

            queue_status = await self.queue.submit(
                job_id=str(job_id),
                order_id=str(order.id),
                item_id=str(it.id),
                storage_path=storage_path,
                original_filename=it.original_filename,
                mapped=mapped,
            )

            row = PrintQueueJob(
                id=job_id,
                order_id=order.id,
                order_item_id=it.id,
                printer_id=printer.printer_id,
                status=queue_status if queue_status in ("queued", "submitted", "failed") else "queued",
                applied_settings=list(mapped.applied_settings),
                flagged_settings=list(mapped.flagged_settings),
                idempotency_key=idempotency_key,
                submitted_by=actor_uuid,
                created_at=now,
            )
            self.session.add(row)
            jobs_out.append(self._job_view(row))

        record_audit(
            self.session, AuditAction.PRINT_SUBMITTED,
            actor_type=actor_type, actor_user_id=actor_uuid,
            order_id=order.id, client_ip=client_ip,
            details={
                "printer_id": printer.printer_id,
                "item_ids": [str(i.id) for i in items],
                "job_count": len(jobs_out),
            },
        )
        await self.session.commit()
        return {"jobs": jobs_out}

    @staticmethod
    def _job_view(job: PrintQueueJob) -> dict:
        return {
            "item_id": str(job.order_item_id),
            "job_id": str(job.id),
            "status": job.status,
            "applied_settings": list(job.applied_settings or []),
            "flagged_settings": list(job.flagged_settings or []),
        }
