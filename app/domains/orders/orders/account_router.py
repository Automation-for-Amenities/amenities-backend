"""Account-holder convenience endpoints H-01..H-09 (API Catalogue 2.3).

Auth: Bearer JWT, role account_holder (FR-7, AC-5.2..AC-5.4).
Core guest flows remain account-free (FR-6).
"""
from fastapi import APIRouter, Depends, Header, Query, Request

from app.core.security import Principal, account_holder_only
from app.dependencies import get_draft_service, get_order_service, get_preset_service
from app.domains.administration.audit import record_audit
from app.domains.orders.drafts.models import Draft
from app.domains.orders.drafts.service import DraftService
from app.domains.orders.orders.preset_service import PresetService
from app.domains.orders.orders.schemas import ApplyPresetIn, PresetIn
from app.domains.orders.orders.service import OrderService
from app.domains.orders.orders.views import owner_order_view
from app.shared.enums import ActorType, AuditAction, OrderStatus
from app.shared.http import client_ip
from app.shared.responses import ok

router = APIRouter(prefix="/me", tags=["account"])


# ---------------------------------------------------------------------------
# Order history (H-01, H-02)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Code regenerate / revoke (H-03, H-04 | FR-7, AC-5.3)
# ---------------------------------------------------------------------------

@router.post("/orders/{order_id}/code/regenerate")  # H-03
async def regenerate_code(
    order_id: str,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: OrderService = Depends(get_order_service),
):
    data = await svc.regenerate_code(who.user_id, order_id, client_ip=client_ip(request))
    return ok(request, data)


@router.post("/orders/{order_id}/code/revoke")  # H-04
async def revoke_code(
    order_id: str,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: OrderService = Depends(get_order_service),
):
    data = await svc.revoke_code(who.user_id, order_id, client_ip=client_ip(request))
    return ok(request, data)


# ---------------------------------------------------------------------------
# Print presets (H-05..H-08 | FR-7, AC-5.4)
# ---------------------------------------------------------------------------

@router.get("/presets")  # H-05
async def list_presets(
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: PresetService = Depends(get_preset_service),
):
    return ok(request, {"presets": await svc.list_presets(who.user_id)})


@router.post("/presets", status_code=201)  # H-06
async def create_preset(
    body: PresetIn,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: PresetService = Depends(get_preset_service),
):
    data = await svc.create_preset(
        who.user_id, body.name, body.settings, client_ip=client_ip(request),
    )
    return ok(request, data, status_code=201)


@router.put("/presets/{preset_id}")  # H-07
async def update_preset(
    preset_id: str,
    body: PresetIn,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: PresetService = Depends(get_preset_service),
):
    data = await svc.update_preset(
        who.user_id, preset_id, body.name, body.settings, client_ip=client_ip(request),
    )
    return ok(request, data)


@router.delete("/presets/{preset_id}")  # H-08
async def delete_preset(
    preset_id: str,
    request: Request,
    who: Principal = Depends(account_holder_only),
    svc: PresetService = Depends(get_preset_service),
):
    data = await svc.delete_preset(who.user_id, preset_id, client_ip=client_ip(request))
    return ok(request, data)


# ---------------------------------------------------------------------------
# Apply preset to draft (H-09 | FR-7, FR-12.4, AC-5.4)
# Auth: Bearer account_holder + X-Draft-Token for the target draft.
# ---------------------------------------------------------------------------

async def _authed_draft_for_owner(
    draft_id: str,
    request: Request,
    x_draft_token: str | None = Header(default=None),
    service: DraftService = Depends(get_draft_service),
) -> Draft:
    return await service.authenticate(draft_id, x_draft_token, client_ip(request))


@router.post("/drafts/{draft_id}/apply-preset")  # H-09
async def apply_preset(
    draft_id: str,
    body: ApplyPresetIn,
    request: Request,
    who: Principal = Depends(account_holder_only),
    draft: Draft = Depends(_authed_draft_for_owner),
    presets: PresetService = Depends(get_preset_service),
    drafts: DraftService = Depends(get_draft_service),
):
    settings = await presets.get_owned_settings(who.user_id, body.preset_id)
    data = await drafts.apply_preset(
        draft, settings, body.target_item_ids, body.confirm_overwrite,
    )
    record_audit(
        drafts.session, AuditAction.PRESET_APPLIED,
        actor_type=ActorType.ACCOUNT_HOLDER, actor_user_id=who.user_id,
        client_ip=client_ip(request),
        details={
            "preset_id": body.preset_id,
            "draft_id": draft_id,
            "updated_item_ids": data["updated_item_ids"],
        },
    )
    await drafts.session.commit()
    return ok(request, data)
