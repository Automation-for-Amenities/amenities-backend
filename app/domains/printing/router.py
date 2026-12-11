"""Staff printing endpoints S-06, S-07 (API Catalogue 2.4).

Auth: Bearer JWT, role operator or administrator (FR-9, AC-3.3).
"""
from fastapi import APIRouter, Depends, Header, Request

from app.core.security import Principal, staff_only
from app.dependencies import get_order_service, get_printing_service
from app.domains.orders.orders.service import OrderService
from app.domains.printing.schemas import PrintRequestIn
from app.domains.printing.service import PrintingService
from app.shared.http import client_ip
from app.shared.responses import ok

router = APIRouter(prefix="/staff", tags=["staff"])

_get_printing_svc = Depends(get_printing_service)
_get_order_svc = Depends(get_order_service)
_staff_only = Depends(staff_only)


@router.get("/printers")  # S-06 | FR-3, FR-12.9, AC-9.8
async def list_printers(
    request: Request,
    who: Principal = _staff_only,
    svc: PrintingService = _get_printing_svc,
):
    return ok(request, {"printers": svc.list_printers()})


@router.post("/orders/{order_id}/print")  # S-07 | FR-3, FR-12.9, AC-3.2, AC-9.8
async def submit_print(
    order_id: str,
    body: PrintRequestIn,
    request: Request,
    idempotency_key: str = Header(..., min_length=8, max_length=64),
    who: Principal = _staff_only,
    orders: OrderService = _get_order_svc,
    printing: PrintingService = _get_printing_svc,
):
    order, _ = await orders.get_active(order_id)
    data = await printing.submit_print(
        order,
        printer_id=body.printer_id,
        item_ids=body.item_ids,
        idempotency_key=idempotency_key,
        actor_type=who.role,
        actor_id=who.user_id,
        client_ip=client_ip(request),
    )
    return ok(request, data)
