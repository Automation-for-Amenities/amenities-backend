"""Order endpoints for code/status-link holders, G-12..G-14 (API Catalogue 2.1). No account needed (FR-6)."""
from fastapi import APIRouter, Depends, Header, Request

from app.dependencies import get_order_service
from app.domains.orders.orders.schemas import LookupIn, PaymentIn
from app.domains.orders.orders.service import OrderService
from app.domains.orders.orders.views import order_view, payment_view
from app.shared.enums import ActorType, PaymentMethod
from app.shared.exceptions import FieldError, validation_error
from app.shared.http import client_ip
from app.shared.responses import ok

router = APIRouter(prefix="/public", tags=["guest"])


@router.post("/orders/lookup")  # G-12 | FR-2, FR-4, AC-1.2, AC-2.1, AC-2.2, AC-4.3, AC-7.1
async def order_lookup(body: LookupIn, request: Request, svc: OrderService = Depends(get_order_service)):
    order, items = await svc.lookup_by_code(body.code, client_ip(request))
    return ok(request, {"order": order_view(order, items), "status_token": order.status_token,
                        # A code holder can look and show it to staff, nothing more (AC-2.2).
                        "capabilities": {"can_view_status": True, "can_modify_settings": False,
                                         "can_regenerate_code": False}})


@router.get("/status/{status_token}")  # G-13 | FR-4, FR-12.7, AC-1.3, AC-4.3
async def order_status(status_token: str, request: Request, svc: OrderService = Depends(get_order_service)):
    order, items = await svc.get_by_status_token(status_token, client_ip(request))
    return ok(request, {"order": order_view(order, items)})


@router.post("/status/{status_token}/payment", status_code=201)  # G-14 | FR-1, FR-11.8
async def record_online_payment(status_token: str, body: PaymentIn, request: Request,
                                idempotency_key: str = Header(..., min_length=8, max_length=64),
                                svc: OrderService = Depends(get_order_service)):
    if body.method != PaymentMethod.ONLINE:
        raise validation_error([FieldError("method", "Use 'online' for payments recorded by the customer.")])
    if not body.reference:
        raise validation_error([FieldError("reference", "A payment reference is required.")])
    order, _ = await svc.get_by_status_token(status_token, client_ip(request))
    payment, order = await svc.record_payment(order, method=body.method, amount=body.amount, reference=body.reference,
                                              idempotency_key=idempotency_key, actor_type=ActorType.GUEST,
                                              actor_id=None, ip=client_ip(request))
    return ok(request, {"payment": payment_view(payment), "order_status": order.status}, 201)
