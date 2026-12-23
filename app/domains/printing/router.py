"""Staff printing endpoints S-06, S-07 (API Catalogue 2.4).

Auth: Bearer JWT, role operator or administrator (FR-9, AC-3.3).
printer_id on S-07 is optional (auto-route per item when omitted).
"""
from typing import Annotated

from fastapi import APIRouter, Header, Request

from app.dependencies import OrderServiceDep, PrintingServiceDep, StaffPrincipal
from app.domains.printing.schemas import PrintRequestIn
from app.shared.http import client_ip
from app.shared.responses import ok

router = APIRouter(prefix="/staff", tags=["staff"])


@router.get("/printers")  # S-06 | FR-3, FR-12.9, AC-9.8
async def list_printers(
    request: Request,
    who: StaffPrincipal,
    svc: PrintingServiceDep,
):
    return ok(request, {"printers": svc.list_printers()})


@router.post("/orders/{order_id}/print")  # S-07 | FR-3, FR-12.9, AC-3.2, AC-9.8
async def submit_print(
    order_id: str,
    body: PrintRequestIn,
    request: Request,
    idempotency_key: Annotated[str, Header(..., min_length=8, max_length=64)],
    who: StaffPrincipal,
    orders: OrderServiceDep,
    printing: PrintingServiceDep,
):
    order, _ = await orders.get_active(order_id)
    data = await printing.submit_print(
        order,
        printer_id=body.printer_id,  # optional; None → auto-route per item
        item_ids=body.item_ids,
        idempotency_key=idempotency_key,
        actor_type=who.role,
        actor_id=who.user_id,
        client_ip=client_ip(request),
    )
    return ok(request, data)
