"""Print-worker orchestration loop.

Depends only on domain ports (PrintJobStore, PrintExecutor, DocumentPreparer,
SettingsMapper). No FastAPI, no ORM models, no CUPS types.

Status machine: queued → submitting → submitted → completed | failed | cancelled
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.config_schema import PrinterCapabilities, PrinterConfig
from app.domains.printing.ports import (
    ClaimedJob,
    DocumentPreparer,
    PrintExecutor,
    PrintJobStore,
    SettingsMapper,
)
from app.domains.printing.queue import map_settings

log = logging.getLogger(__name__)


class PrintWorkerRuntime:
    """High-cohesion claim → prepare → submit → settle loop."""

    def __init__(
        self,
        store: PrintJobStore,
        executor: PrintExecutor,
        preparer: DocumentPreparer,
        mapper: SettingsMapper,
        *,
        poll_interval_seconds: float = 3.0,
        max_attempts: int = 3,
        complete_on_submit: bool = True,
        cups_poll_seconds: float = 2.0,
        cups_poll_attempts: int = 15,
    ) -> None:
        self.store = store
        self.executor = executor
        self.preparer = preparer
        self.mapper = mapper
        self.poll_interval = max(0.5, poll_interval_seconds)
        self.max_attempts = max(1, max_attempts)
        self.complete_on_submit = complete_on_submit
        self.cups_poll_seconds = cups_poll_seconds
        self.cups_poll_attempts = cups_poll_attempts
        self._stop = asyncio.Event()

    def request_stop(self) -> None:
        self._stop.set()

    async def run_forever(self) -> None:
        log.info(
            "Print worker runtime started (backend=%s, poll=%.1fs, max_attempts=%d)",
            self.executor.backend_name,
            self.poll_interval,
            self.max_attempts,
        )
        while not self._stop.is_set():
            try:
                worked = await self.run_once()
            except Exception:
                log.exception("worker loop error")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(
                        self._stop.wait(), timeout=self.poll_interval
                    )
                except TimeoutError:
                    pass
        log.info("Print worker runtime stopped")

    async def run_once(self) -> bool:
        job = await self.store.claim_next()
        if job is None:
            return False
        await self._process(job)
        return True

    async def _process(self, job: ClaimedJob) -> None:
        printer = await self.store.resolve_printer(job.printer_id)
        if printer is None:
            await self.store.mark_failed(job.id, f"Unknown printer_id={job.printer_id}")
            return
        if printer.status != "online":
            await self.store.mark_failed(job.id, f"Printer is {printer.status}")
            return

        item = await self.store.load_item(job.order_item_id)
        if item is None:
            await self.store.mark_failed(job.id, "Order item not found")
            return

        try:
            printable = await self.preparer.prepare(
                storage_id=item.storage_id,
                detected_type=item.detected_type,
            )
        except Exception as exc:
            await self._fail_or_retry(job, f"Prepare failed: {exc}")
            return

        ticket = self._ticket_settings(item.settings, printer)
        options = self.mapper.to_options(ticket)
        copies = int(ticket.get("copies") or 1)
        title = f"{item.original_filename} [{job.order_id}]"

        try:
            result = await asyncio.to_thread(
                self.executor.submit,
                queue=printer.cups_queue,
                file_path=printable,
                title=title,
                options=options,
                copies=copies,
            )
        except Exception as exc:
            await self._fail_or_retry(job, f"Submit error: {exc}")
            return
        finally:
            self.preparer.cleanup(printable, storage_id=item.storage_id)

        await self.store.mark_submitted(
            job.id,
            job_ref=result.job_ref,
            backend=result.backend,
            queue=result.queue,
        )

        if self.complete_on_submit:
            await self.store.mark_completed(
                job.id,
                order_item_id=item.order_item_id,
                job_ref=result.job_ref,
            )
            return

        final = await self._wait_done(result.job_ref)
        if final == "completed":
            await self.store.mark_completed(
                job.id,
                order_item_id=item.order_item_id,
                job_ref=result.job_ref,
            )
        elif final == "cancelled":
            await self.store.mark_failed(job.id, "CUPS job cancelled/aborted")
        else:
            log.info("job %s left as submitted (state=%s)", job.id, final)

    async def _wait_done(self, job_ref: str) -> str | None:
        state: str | None = None
        for _ in range(self.cups_poll_attempts):
            state = await asyncio.to_thread(self.executor.job_state, job_ref)
            if state in ("completed", "cancelled"):
                return state
            await asyncio.sleep(self.cups_poll_seconds)
        return state

    async def _fail_or_retry(self, job: ClaimedJob, message: str) -> None:
        if job.attempt_count < self.max_attempts:
            await self.store.requeue(job.id, message)
        else:
            await self.store.mark_failed(job.id, message)

    @staticmethod
    def _ticket_settings(raw: dict[str, Any], printer: Any) -> dict[str, Any]:
        """Reuse domain map_settings against a minimal PrinterConfig-shaped object."""
        caps = printer.capabilities if isinstance(printer.capabilities, dict) else {}
        pc = PrinterConfig(
            id=printer.id,
            printer_id=printer.printer_id,
            name=getattr(printer, "name", printer.printer_id),
            status=printer.status,
            cups_queue=printer.cups_queue,
            capabilities=PrinterCapabilities(
                paper_sizes=list(caps.get("paper_sizes") or ["A4"]),
                colour=bool(caps.get("colour", True)),
                duplex=bool(caps.get("duplex", True)),
                staple=bool(caps.get("staple", False)),
            ),
        )
        mapped = map_settings(raw, pc)
        ticket = dict(mapped.ticket.get("settings") or {})
        if "copies" not in ticket and "copies" in raw:
            ticket["copies"] = raw["copies"]
        return ticket
