"""Staff printing: list printers and enqueue items (S-06, S-07).

FastAPI only creates PrintQueueJob rows with status=queued.
The Print Worker claims jobs and submits via the OS print adapter (FR-3, FR-12.9, AC-9.8).

printer_id on S-07 is optional:
  - set  → all selected items go to that printer; capability gaps are flagged
  - omit → each item is auto-routed to the best online printer matching its settings
"""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import PrinterConfig, SystemConfig
from app.domains.administration.audit import record_audit
from app.domains.orders.orders.models import Order, OrderItem
from app.domains.printing.models import PrintQueueJob
from app.domains.printing.ports import LiveQueue, PrinterInventory
from app.domains.printing.queue import LocalSpoolQueue
from app.domains.printing.routing import (
    RouteDecision,
    route_forced,
    select_printer_for_item,
)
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
        queue: LocalSpoolQueue | None = None,
        inventory: PrinterInventory | None = None,
    ) -> None:
        self.session = session
        self.config = config
        self.storage = storage
        self.queue = queue  # optional offline ticket; worker is the real executor
        self.inventory = inventory  # optional live inventory status

    def list_printers(self) -> list[dict]:
        """S-06 | FR-3, FR-12.9, AC-9.8.

        Hybrid: SystemConfig is the catalog (id, name, capabilities);
        Live inventory supplies status when reachable on the print host.
        """
        live = self._live_by_queue()
        rows: list[dict] = []
        for p in self.config.printers:
            queue = getattr(p, "queue_name", None) or p.printer_id
            status, source = self._merge_status(p.status, queue, live)
            rows.append({
                "printer_id": p.printer_id,
                "name": p.name,
                "status": status,
                "status_source": source,
                "queue_name": queue,
                "capabilities": {
                    "paper_sizes": list(p.capabilities.paper_sizes),
                    "colour": p.capabilities.colour,
                    "duplex": p.capabilities.duplex,
                    "staple": p.capabilities.staple,
                },
            })
        return rows

    def _live_by_queue(self) -> dict[str, LiveQueue] | None:
        """None = inventory unavailable / empty probe failed closed to config-only."""
        if self.inventory is None:
            return None
        try:
            queues = self.inventory.list_live()
        except Exception:
            return None
        if not queues:
            # Distinguish "inventory up but no queues" from "inventory down": empty list still
            # means we attempted live discovery — mark configured queues offline if
            # the backend reported successfully with zero queues is rare; treat as
            # live-empty (all configured → offline unless config says otherwise).
            return {}
        return {q.name: q for q in queues}

    @staticmethod
    def _merge_status(
        config_status: str, queue: str, live: dict[str, LiveQueue] | None,
    ) -> tuple[str, str]:
        if live is None:
            return config_status or "unknown", "config"
        hit = live.get(queue)
        if hit is None:
            return "offline", "live"
        return hit.state, "live"

    def _printers_with_live_status(self) -> list[PrinterConfig]:
        """Copy config printers with status overlaid from live inventory for routing."""
        live = self._live_by_queue()
        out: list[PrinterConfig] = []
        for p in self.config.printers:
            queue = getattr(p, "queue_name", None) or p.printer_id
            status, _ = self._merge_status(p.status, queue, live)
            out.append(p.model_copy(update={"status": status}))
        return out

    def _printer(self, printer_id: str) -> PrinterConfig:
        # print(f"ID: {printer_id}")
        # print()
        # print(f"Config: {self.config.printers}")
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
        return [by_id[t] for t in dict.fromkeys(item_ids)]

    def _route_item(self, item: OrderItem, forced: PrinterConfig | None) -> RouteDecision:
        printers = self._printers_with_live_status()

        if forced is not None:
            # Re-resolve forced against live-overlaid copy when possible
            live_forced = next((x for x in printers if x.printer_id == forced.printer_id), forced)
            if live_forced.status != "online":
                raise AppError(409, "PRINTER_UNAVAILABLE", f"Printer is {live_forced.status}.")
            return route_forced(item.settings, live_forced)
        try:
            return select_printer_for_item(item.settings, printers)
        except ValueError as exc:
            raise AppError(409, "NO_SUITABLE_PRINTER", str(exc)) from exc

    async def submit_print(
        self,
        order: Order,
        *,
        printer_id: str | None,
        item_ids: str | list[str],
        idempotency_key: str,
        actor_type: ActorType,
        actor_id: str | UUID | None,
        client_ip: str | None,
    ) -> dict:
        """S-07: enqueue one PrintQueueJob per file (status=queued). Worker submits to CUPS.

        printer_id optional — auto-route per item when omitted (FR-3, FR-12.9, AC-9.8).
        """
        forced: PrinterConfig | None = self._printer(printer_id) if printer_id else None
        if forced is not None and forced.status != "online":
            raise AppError(409, "PRINTER_UNAVAILABLE", f"Printer is {forced.status}.")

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
                return {
                    "routing": "explicit" if forced else "auto",
                    "jobs": [self._job_view(by_item[str(it.id)]) for it in items],
                }

        actor_uuid = parse_uuid(actor_id) if actor_id else None
        jobs_out: list[dict] = []
        now = utcnow()
        routes: list[tuple[OrderItem, RouteDecision]] = []

        for it in items:
            routes.append((it, self._route_item(it, forced)))

        for it, decision in routes:
            mapped = decision.mapped
            printer = decision.printer
            job_id = new_uuid()

            if self.queue is not None:
                storage_path = None
                try:
                    storage_path = self.storage.path(it.storage_id)
                except Exception:
                    storage_path = None
                await self.queue.submit(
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
                status="queued",
                applied_settings=list(mapped.applied_settings),
                flagged_settings=list(mapped.flagged_settings),
                idempotency_key=idempotency_key,
                submitted_by=actor_uuid,
                created_at=now,
                updated_at=now,
                attempt_count=0,
            )
            self.session.add(row)
            view = self._job_view(row)
            view["routing"] = "auto" if decision.auto else "explicit"
            jobs_out.append(view)

        record_audit(
            self.session, AuditAction.PRINT_SUBMITTED,
            actor_type=actor_type, actor_user_id=actor_uuid,
            order_id=order.id, client_ip=client_ip,
            details={
                "printer_id": forced.printer_id if forced else None,
                "routing": "explicit" if forced else "auto",
                "item_ids": [str(i.id) for i in items],
                "job_count": len(jobs_out),
                "assignments": [
                    {"item_id": str(it.id), "printer_id": d.printer.printer_id, "auto": d.auto}
                    for it, d in routes
                ],
                "phase": "enqueued",
            },
        )
        await self.session.commit()
        return {
            "routing": "explicit" if forced else "auto",
            "jobs": jobs_out,
        }

    @staticmethod
    def _job_view(job: PrintQueueJob) -> dict:
        return {
            "item_id": str(job.order_item_id),
            "job_id": str(job.id),
            "printer_id": job.printer_id,
            "status": job.status,
            "applied_settings": list(job.applied_settings or []),
            "flagged_settings": list(job.flagged_settings or []),
            "cups_job_id": job.cups_job_id,
            "error_message": job.error_message,
            "attempt_count": int(job.attempt_count or 0),
        }
