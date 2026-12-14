"""Admin CRUD for the printer catalog (FR-8, FR-12.9, AC-6.3).

Staff listing (S-06) and auto-route read printers via ConfigProvider, which
loads this table — nothing is hard-coded in SystemConfig.
"""
from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config_schema import PrinterCapabilities, PrinterConfig
from app.domains.administration.audit import record_audit
from app.domains.printing.models import PrintQueueJob
from app.domains.printing.printer_model import Printer
from app.shared.enums import ActorType, AuditAction
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.utils import utcnow

_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,38}[a-z0-9]$")


def _validate_printer_id(printer_id: str) -> str:
    pid = (printer_id or "").strip().lower()
    if not _ID_RE.match(pid):
        raise validation_error([FieldError(
            "printer_id",
            "Use 3–40 chars: lowercase letter, then letters/digits/underscore.",
        )])
    return pid


def _caps_dict(caps: PrinterCapabilities | dict | None) -> dict:
    if caps is None:
        return PrinterCapabilities().model_dump(mode="json")
    if isinstance(caps, PrinterCapabilities):
        return caps.model_dump(mode="json")
    return PrinterCapabilities.model_validate(caps).model_dump(mode="json")


class PrinterAdminService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_all(self, *, include_disabled: bool = True) -> list[dict]:
        q = select(Printer).order_by(Printer.name)
        if not include_disabled:
            q = q.where(Printer.enabled.is_(True))
        rows = list(await self.session.scalars(q))
        return [self._view(r) for r in rows]

    async def get(self, printer_id: str) -> dict:
        row = await self._get(printer_id)
        return self._view(row)

    async def create(
        self,
        *,
        printer_id: str,
        name: str,
        cups_queue: str,
        status: str = "online",
        capabilities: dict | None = None,
        actor_user_id: UUID | str | None,
        client_ip: str | None,
    ) -> dict:
        pid = _validate_printer_id(printer_id)
        existing = await self.session.get(Printer, pid)
        if existing is not None:
            raise AppError(409, "CONFLICT", f"Printer '{pid}' already exists.")
        name = (name or "").strip()
        if not name:
            raise validation_error([FieldError("name", "Name is required.")])
        queue = (cups_queue or pid).strip()
        if not queue:
            raise validation_error([FieldError("cups_queue", "CUPS queue name is required.")])
        status = (status or "online").strip().lower()
        if status not in {"online", "offline", "disabled"}:
            raise validation_error([FieldError("status", "Use online, offline, or disabled.")])

        now = utcnow()
        row = Printer(
            printer_id=pid,
            name=name,
            cups_queue=queue,
            status=status,
            capabilities=_caps_dict(capabilities),
            enabled=status != "disabled",
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        record_audit(
            self.session, AuditAction.ADMIN_ACTION,
            actor_type=ActorType.ADMINISTRATOR,
            actor_user_id=actor_user_id,
            client_ip=client_ip,
            details={"action": "printer_created", "printer_id": pid, "cups_queue": queue},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return self._view(row)

    async def update(
        self,
        printer_id: str,
        *,
        name: str | None = None,
        cups_queue: str | None = None,
        status: str | None = None,
        capabilities: dict | None = None,
        enabled: bool | None = None,
        actor_user_id: UUID | str | None,
        client_ip: str | None,
    ) -> dict:
        row = await self._get(printer_id)
        if name is not None:
            name = name.strip()
            if not name:
                raise validation_error([FieldError("name", "Name is required.")])
            row.name = name
        if cups_queue is not None:
            queue = cups_queue.strip()
            if not queue:
                raise validation_error([FieldError("cups_queue", "CUPS queue name is required.")])
            row.cups_queue = queue
        if status is not None:
            status = status.strip().lower()
            if status not in {"online", "offline", "disabled"}:
                raise validation_error([FieldError("status", "Use online, offline, or disabled.")])
            row.status = status
            if status == "disabled":
                row.enabled = False
            elif enabled is None:
                row.enabled = True
        if enabled is not None:
            row.enabled = bool(enabled)
            if not row.enabled and row.status != "disabled":
                row.status = "disabled"
            if row.enabled and row.status == "disabled":
                row.status = "online"
        if capabilities is not None:
            row.capabilities = _caps_dict(capabilities)
        row.updated_at = utcnow()
        record_audit(
            self.session, AuditAction.ADMIN_ACTION,
            actor_type=ActorType.ADMINISTRATOR,
            actor_user_id=actor_user_id,
            client_ip=client_ip,
            details={"action": "printer_updated", "printer_id": row.printer_id},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return self._view(row)

    async def delete(
        self,
        printer_id: str,
        *,
        actor_user_id: UUID | str | None,
        client_ip: str | None,
    ) -> dict:
        row = await self._get(printer_id)
        active = await self.session.scalar(
            select(func.count()).select_from(PrintQueueJob).where(
                PrintQueueJob.printer_id == row.printer_id,
                PrintQueueJob.status.in_(("queued", "submitting", "submitted")),
            )
        )
        if active and int(active) > 0:
            raise AppError(
                409, "CONFLICT",
                f"Printer has {active} active queue job(s). Cancel or finish them first, "
                "or set status to disabled instead of deleting.",
            )
        pid = row.printer_id
        await self.session.delete(row)
        record_audit(
            self.session, AuditAction.ADMIN_ACTION,
            actor_type=ActorType.ADMINISTRATOR,
            actor_user_id=actor_user_id,
            client_ip=client_ip,
            details={"action": "printer_deleted", "printer_id": pid},
        )
        await self.session.commit()
        return {"printer_id": pid, "deleted": True}

    async def list_enabled_configs(self) -> list[PrinterConfig]:
        rows = list(await self.session.scalars(
            select(Printer).where(Printer.enabled.is_(True)).order_by(Printer.name)
        ))
        return [r.to_config() for r in rows]

    async def _get(self, printer_id: str) -> Printer:
        row = await self.session.get(Printer, printer_id.strip())
        if row is None:
            raise AppError(404, "NOT_FOUND", "Printer not found.")
        return row

    @staticmethod
    def _view(row: Printer) -> dict:
        cfg = row.to_config()
        return {
            "printer_id": row.printer_id,
            "name": row.name,
            "cups_queue": row.cups_queue,
            "status": row.status,
            "enabled": row.enabled,
            "capabilities": cfg.capabilities.model_dump(mode="json"),
            "created_at": row.created_at.strftime("%Y-%m-%dT%H:%M:%SZ") if row.created_at else None,
            "updated_at": row.updated_at.strftime("%Y-%m-%dT%H:%M:%SZ") if row.updated_at else None,
        }
