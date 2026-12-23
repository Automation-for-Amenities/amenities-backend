"""FastAPI dependency providers and shared Annotated aliases.

Routers should prefer the *Dep / *Principal aliases over inline Depends(...).

Import order note: get_session lives in infrastructure.database.session so that
app.core.security can use it without importing this module (avoids a cycle).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    Principal,
    account_holder_only,
    admin_only,
    get_optional_principal,
    get_principal,
    staff_only,
)
from app.domains.identity.services import IdentityService
from app.domains.orders.drafts.service import DraftService
from app.domains.orders.orders.preset_service import PresetService
from app.domains.orders.orders.service import OrderService
from app.domains.printing.printer_service import PrinterAdminService
from app.domains.printing.queue import LocalSpoolQueue
from app.domains.printing.service import PrintingService
from app.infrastructure.database.session import get_session
from app.infrastructure.printing.factory import build_inventory

# Re-export for callers that historically imported get_session from here.
__all__ = [
    "AccountPrincipal",
    "AdminPrincipal",
    "CurrentPrincipal",
    "DraftServiceDep",
    "IdentityServiceDep",
    "OptionalPrincipal",
    "OrderServiceDep",
    "PresetServiceDep",
    "PrinterAdminServiceDep",
    "PrintingServiceDep",
    "SessionDep",
    "StaffPrincipal",
    "get_draft_service",
    "get_identity_service",
    "get_order_service",
    "get_preset_service",
    "get_printer_admin_service",
    "get_printing_service",
    "get_session",
]

SessionDep = Annotated[AsyncSession, Depends(get_session)]

async def get_draft_service(
    request: Request,
    session: SessionDep,
) -> DraftService:
    st = request.app.state
    return DraftService(
        session, await st.config_provider.get(), st.storage, st.converter
    )


async def get_order_service(
    request: Request,
    session: SessionDep,
) -> OrderService:
    st = request.app.state
    return OrderService(
        session, await st.config_provider.get(), st.storage, st.lookup_limiter
    )


async def get_preset_service(
    request: Request,
    session: SessionDep,
) -> PresetService:
    st = request.app.state
    return PresetService(session, await st.config_provider.get())


async def get_identity_service(
    request: Request,
    session: SessionDep,
) -> IdentityService:
    st = request.app.state
    config = await st.config_provider.get()
    return IdentityService(session, config, st.settings)


async def get_printing_service(
    request: Request,
    session: SessionDep,
) -> PrintingService:
    st = request.app.state
    spool = getattr(st, "print_spool", None)
    if spool is None:
        root = Path(getattr(st.settings, "STORAGE_ROOT", "/tmp/printshop"))
        spool = LocalSpoolQueue(root / "spool")
        st.print_spool = spool
    inventory = getattr(st, "printer_inventory", None)
    if inventory is None:
        # Prefer NullPrinterInventory on API hosts without print packages.
        # Set PRINT_BACKEND=cups|windows only where live status is desired.
        backend = getattr(st.settings, "PRINT_BACKEND", "auto")
        cups_server = getattr(st.settings, "CUPS_SERVER", None)
        inventory = build_inventory(backend=backend, cups_server=cups_server)
        st.printer_inventory = inventory
    return PrintingService(
        session,
        await st.config_provider.get(),
        st.storage,
        spool,
        inventory=inventory,
    )


async def get_printer_admin_service(
    session: SessionDep,
) -> PrinterAdminService:
    return PrinterAdminService(session)


# ---------------------------------------------------------------------------
# Reusable Annotated dependency aliases (import these in routers)
# ---------------------------------------------------------------------------


DraftServiceDep = Annotated[DraftService, Depends(get_draft_service)]
OrderServiceDep = Annotated[OrderService, Depends(get_order_service)]
PresetServiceDep = Annotated[PresetService, Depends(get_preset_service)]
IdentityServiceDep = Annotated[IdentityService, Depends(get_identity_service)]
PrintingServiceDep = Annotated[PrintingService, Depends(get_printing_service)]
PrinterAdminServiceDep = Annotated[
    PrinterAdminService, Depends(get_printer_admin_service)
]

CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
OptionalPrincipal = Annotated[Principal | None, Depends(get_optional_principal)]
StaffPrincipal = Annotated[Principal, Depends(staff_only)]
AdminPrincipal = Annotated[Principal, Depends(admin_only)]
AccountPrincipal = Annotated[Principal, Depends(account_holder_only)]
