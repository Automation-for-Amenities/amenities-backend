"""Administrator endpoints (Catalogue 2.5).

D-08 status override; printer catalog CRUD (FR-8, FR-12.9, AC-6.3).
"""
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.dependencies import AdminPrincipal, OrderServiceDep, PrinterAdminServiceDep
from app.domains.orders.orders.schemas import AdminStatusIn
from app.domains.printing.admin_schemas import PrinterCreateIn, PrinterUpdateIn
from app.shared.http import client_ip
from app.shared.responses import iso, ok

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/orders/{order_id}/status")  # D-08 | FR-4.2, FR-8, AC-1.5, AC-6.2
async def override_status(
    order_id: str,
    body: AdminStatusIn,
    request: Request,
    who: AdminPrincipal,
    svc: OrderServiceDep,
):
    order, _ = await svc.get_active(order_id)
    prev, order = await svc.transition(
        order, body.status, actor_type=who.role, actor_id=who.user_id,
        ip=client_ip(request), reason=body.reason, override=True,
    )
    return ok(request, {
        "order_id": str(order.id),
        "previous_status": prev,
        "status": order.status,
        "updated_at": iso(order.updated_at),
    })


# ---------------------------------------------------------------------------
# Printer catalog CRUD (admin-managed; no hard-coded printers)
# ---------------------------------------------------------------------------

@router.get("/printers")
async def list_printers(
    request: Request,
    who: AdminPrincipal,
    svc: PrinterAdminServiceDep,
    include_disabled: Annotated[bool, Query()] = True,
):
    return ok(request, {"printers": await svc.list_all(include_disabled=include_disabled)})


@router.get("/printers/{printer_id}")
async def get_printer(
    printer_id: str,
    request: Request,
    who: AdminPrincipal,
    svc: PrinterAdminServiceDep,
):
    return ok(request, {"printer": await svc.get(printer_id)})


@router.post("/printers", status_code=201)
async def create_printer(
    body: PrinterCreateIn,
    request: Request,
    who: AdminPrincipal,
    svc: PrinterAdminServiceDep,
):
    data = await svc.create(
        printer_id=body.printer_id,
        name=body.name,
        queue_name=body.queue_name,
        status=body.status,
        capabilities=body.capabilities.model_dump(),
        actor_user_id=who.user_id,
        client_ip=client_ip(request),
    )
    return ok(request, {"printer": data}, 201)


@router.put("/printers/{printer_id}")
async def update_printer(
    printer_id: str,
    body: PrinterUpdateIn,
    request: Request,
    who: AdminPrincipal,
    svc: PrinterAdminServiceDep,
):
    data = await svc.update(
        printer_id,
        name=body.name,
        queue_name=body.queue_name,
        status=body.status,
        capabilities=body.capabilities.model_dump() if body.capabilities else None,
        enabled=body.enabled,
        actor_user_id=who.user_id,
        client_ip=client_ip(request),
    )
    return ok(request, {"printer": data})


@router.delete("/printers/{printer_id}")
async def delete_printer(
    printer_id: str,
    request: Request,
    who: AdminPrincipal,
    svc: PrinterAdminServiceDep,
):
    data = await svc.delete(
        printer_id,
        actor_user_id=who.user_id,
        client_ip=client_ip(request),
    )
    return ok(request, data)
