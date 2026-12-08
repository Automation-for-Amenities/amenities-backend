"""Administrator endpoints (Catalogue 2.5). Only D-08 so far; the rest follow in the admin slice."""
from fastapi import APIRouter, Depends, Request

from app.core.security import Principal, admin_only
from app.dependencies import get_order_service
from app.domains.orders.orders.schemas import AdminStatusIn
from app.domains.orders.orders.service import OrderService
from app.shared.http import client_ip
from app.shared.responses import iso, ok

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/orders/{order_id}/status")  # D-08 | FR-4.2 (audited override), FR-8, AC-1.5, AC-6.2
async def override_status(order_id: str, body: AdminStatusIn, request: Request,
                          who: Principal = Depends(admin_only), svc: OrderService = Depends(get_order_service)):
    order, _ = await svc.get_active(order_id)
    prev, order = await svc.transition(order, body.status, actor_type=who.role, actor_id=who.user_id,
                                       ip=client_ip(request), reason=body.reason, override=True)
    return ok(request, {"order_id": str(order.id), "previous_status": prev, "status": order.status,
                        "updated_at": iso(order.updated_at)})
