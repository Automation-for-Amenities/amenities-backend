"""Account-holder convenience endpoints H-01..H-02 (API Catalogue 2.3).

Auth: Bearer JWT, role account_holder (FR-7, AC-5.2). Core guest flows remain account-free (FR-6).
"""
from fastapi import APIRouter, Depends, Query, Request

from app.core.security import Principal, account_holder_only
from app.dependencies import get_order_service
from app.domains.orders.orders.service import OrderService
from app.domains.orders.orders.views import owner_order_view
from app.shared.enums import OrderStatus
from app.shared.http import client_ip
from app.shared.responses import ok
from app.domains.administration.audit import record_audit
from app.shared.enums import ActorType, AuditAction

router = APIRouter(prefix="/me", tags=["account"])


@router.get("/orders")  # H-01 | FR-7, AC-5.2
async def list_my_orders(
    request: Request,
    status: OrderStatus | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    who: Principal = Depends(account_holder_only),
    svc: OrderService = Depends(get_order_service),
):
    rows, meta = await svc.list_for_owner(
        who.user_id, status=status, page=page, page_size=page_size,
    )
    return ok(request, {"orders": rows}, meta=meta)


@router.get("/orders/{order_id}")  # H-02 | FR-7, FR-12.7, AC-5.2
async def get_my_order(
    order_id: str,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: OrderService = Depends(get_order_service),
):
    order, items = await svc.get_owned(who.user_id, order_id)
    record_audit(
        svc.session, AuditAction.CODE_ACCESSED,
        actor_type=ActorType.ACCOUNT_HOLDER, actor_user_id=who.user_id,
        order_id=order.id, client_ip=client_ip(request),
        details={"via": "owner_history"},
    )
    await svc.session.commit()
    return ok(request, {
        "order": owner_order_view(order, items),
        "pickup_code": order.pickup_code if order.code_status == "active" else None,
        "code_status": order.code_status,
        "status_url": f"/status/{order.status_token}",
    })
