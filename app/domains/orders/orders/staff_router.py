"""Operator/staff endpoints S-01..S-05, S-08..S-10 (API Catalogue 2.4). Auth: Bearer JWT, role
operator or administrator (FR-9, AC-3.3). S-06/S-07 (printers, print queue) come with the printing domain."""
from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import FileResponse, StreamingResponse

from app.core.security import Principal, staff_only
from app.dependencies import get_order_service
from app.domains.orders.orders.schemas import LookupIn, PaymentIn, PrintedIn, StatusIn
from app.domains.orders.orders.service import OrderService
from app.domains.orders.orders.views import MEDIA_TYPES, payment_view
from app.shared.enums import OrderStatus, PaymentMethod
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.http import client_ip
from app.shared.responses import iso, ok

router = APIRouter(prefix="/staff", tags=["staff"])


@router.post("/orders/lookup")  # S-01 | FR-3, AC-3.1, AC-7.1
async def lookup(body: LookupIn, request: Request, who: Principal = Depends(staff_only),
                 svc: OrderService = Depends(get_order_service)):
    order, items = await svc.lookup_by_code(body.code, client_ip(request), who.role, who.user_id)
    return ok(request, {"order": await svc.staff_detail(order, items)})


@router.get("/orders")  # S-02 | FR-3, AC-3.1, AC-8.1
async def search(request: Request, code: str | None = None, phone: str | None = Query(None, max_length=20),
                 name: str | None = Query(None, max_length=100),
                 from_: datetime | None = Query(None, alias="from"), to: datetime | None = None,
                 status: OrderStatus | None = None, page: int = Query(1, ge=1),
                 page_size: int = Query(20, ge=1, le=100), who: Principal = Depends(staff_only),
                 svc: OrderService = Depends(get_order_service)):
    rows, meta = await svc.search(code=code, phone=phone, name=name, created_from=from_, created_to=to,
                                  status=status, page=page, page_size=page_size)
    return ok(request, {"orders": rows}, meta=meta)


@router.get("/orders/{order_id}")  # S-03 | FR-3, FR-12.7
async def detail(order_id: str, request: Request, who: Principal = Depends(staff_only),
                 svc: OrderService = Depends(get_order_service)):
    order, items = await svc.get_active(order_id)
    return ok(request, {"order": await svc.staff_detail(order, items)})


@router.get("/orders/{order_id}/items/{item_id}/file")  # S-04 | FR-3, NFR-3, AC-7.2
async def download_file(order_id: str, item_id: str, request: Request, who: Principal = Depends(staff_only),
                        svc: OrderService = Depends(get_order_service)):
    order, items = await svc.get_active(order_id)
    path, item = await svc.file_for_download(order, items, item_id, actor_type=who.role,
                                             actor_id=who.user_id, ip=client_ip(request))
    return FileResponse(path, media_type=MEDIA_TYPES[item.detected_type], filename=item.original_filename or "file",
                        content_disposition_type="attachment", headers={"X-Content-Type-Options": "nosniff"})


@router.get("/orders/{order_id}/files/archive")  # S-05 | FR-3, AC-3.2
async def download_archive(order_id: str, request: Request, who: Principal = Depends(staff_only),
                           svc: OrderService = Depends(get_order_service)):
    order, items = await svc.get_active(order_id)
    tmp, size = await svc.build_archive(order, items, actor_type=who.role, actor_id=who.user_id, ip=client_ip(request))

    def stream():
        try:
            while chunk := tmp.read(1024 * 1024):
                yield chunk
        finally:
            tmp.close()

    name = order.pickup_code.replace("-", "")
    return StreamingResponse(stream(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="order-{name}.zip"', "Content-Length": str(size),
        "X-Content-Type-Options": "nosniff"})


@router.post("/orders/{order_id}/items/{item_id}/printed")  # S-08 | FR-3, FR-11.6
async def mark_printed(order_id: str, item_id: str, body: PrintedIn, request: Request,
                       who: Principal = Depends(staff_only), svc: OrderService = Depends(get_order_service)):
    order, _ = await svc.get_active(order_id)
    return ok(request, await svc.mark_printed(order, item_id, body.printed, actor_type=who.role,
                                              actor_id=who.user_id, ip=client_ip(request)))


@router.post("/orders/{order_id}/payments", status_code=201)  # S-09 | FR-1, FR-11.8, FR-4.3
async def record_counter_payment(order_id: str, body: PaymentIn, request: Request,
                                 idempotency_key: str = Header(..., min_length=8, max_length=64),
                                 who: Principal = Depends(staff_only),
                                 svc: OrderService = Depends(get_order_service)):
    if body.method != PaymentMethod.COUNTER:
        raise validation_error([FieldError("method", "Use 'counter' for payments recorded by staff.")])
    order, _ = await svc.get_active(order_id)
    payment, order = await svc.record_payment(order, method=body.method, amount=body.amount, reference=body.reference,
                                              idempotency_key=idempotency_key, actor_type=who.role,
                                              actor_id=who.user_id, ip=client_ip(request))
    return ok(request, {"payment": payment_view(payment), "order_status": order.status}, 201)


@router.post("/orders/{order_id}/status")  # S-10 | FR-3, FR-4, AC-1.4, AC-1.5
async def update_status(order_id: str, body: StatusIn, request: Request, who: Principal = Depends(staff_only),
                        svc: OrderService = Depends(get_order_service)):
    order, _ = await svc.get_active(order_id)
    prev, order = await svc.transition(order, body.status, actor_type=who.role, actor_id=who.user_id,
                                       ip=client_ip(request), note=body.note)
    return ok(request, {"order_id": str(order.id), "previous_status": prev, "status": order.status,
                        "updated_at": iso(order.updated_at)})
