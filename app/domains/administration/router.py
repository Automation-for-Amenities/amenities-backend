"""Administrator endpoints (Catalogue 2.5).

D-08 status override; printer catalog CRUD (FR-8, FR-12.9, AC-6.3).
"""

from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request

from app.dependencies import (
    AdminPrincipal,
    OrderServiceDep,
    PrinterAdminServiceDep,
    SessionDep,
)
from app.domains.administration.schemas import (
    PasswordResetIn,
    RetentionExtendIn,
    Section,
    UserCreateIn,
    UserUpdateIn,
)
from app.domains.administration.service import AdminService, user_view
from app.domains.identity.models import UserRole
from app.domains.orders.orders.schemas import AdminStatusIn
from app.domains.printing.admin_schemas import PrinterCreateIn, PrinterUpdateIn
from app.shared.enums import AuditAction, OrderStatus
from app.shared.http import client_ip
from app.shared.responses import iso, ok
from app.shared.utils import utcnow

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
        order,
        body.status,
        actor_type=who.role,
        actor_id=who.user_id,
        ip=client_ip(request),
        reason=body.reason,
        override=True,
    )
    return ok(
        request,
        {
            "order_id": str(order.id),
            "previous_status": prev,
            "status": order.status,
            "updated_at": iso(order.updated_at),
        },
    )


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
    return ok(
        request, {"printers": await svc.list_all(include_disabled=include_disabled)}
    )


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
    print("fjoeiriwierjijr")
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


# ---------------------------------------------------------------------------
# Users, orders, config, audit, reports, health (FR-8, AC-6.x). All admin-only.
# ---------------------------------------------------------------------------


def get_admin_service(
    request: Request, who: AdminPrincipal, session: SessionDep
) -> AdminService:
    return AdminService(session, who, client_ip(request))


Admin = Annotated[AdminService, Depends(get_admin_service)]
Page = Annotated[int, Query(ge=1)]
Size = Annotated[int, Query(ge=1, le=100)]


@router.get("/users")
async def list_users(
    request: Request,
    svc: Admin,
    role: UserRole | None = None,
    is_active: bool | None = None,
    page: Page = 1,
    page_size: Size = 20,
):
    rows, meta = await svc.users(role, is_active, page, page_size)
    return ok(request, {"users": [user_view(u) for u in rows]}, meta=meta)


@router.post("/users", status_code=201)
async def create_user(body: UserCreateIn, request: Request, svc: Admin):
    return ok(
        request, {"user": user_view(await svc.create_user(body.model_dump()))}, 201
    )


@router.get("/users/{user_id}")
async def get_user(user_id: str, request: Request, svc: Admin):
    return ok(request, {"user": user_view(await svc.user(user_id))})


@router.patch("/users/{user_id}")
async def update_user(user_id: str, body: UserUpdateIn, request: Request, svc: Admin):
    user = await svc.update_user(user_id, body.model_dump(exclude_none=True))
    return ok(request, {"user": user_view(user)})


@router.post("/users/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    body: PasswordResetIn,
    request: Request,
    svc: Admin,
):
    temporary_password = await svc.reset_password(
        user_id,
        body.password,
    )

    return ok(
        request,
        {
            "user_id": user_id,
            "temporary_password": temporary_password,
            "must_change_password": True,
        },
    )


@router.get("/orders")  # AC-6.2
async def list_orders(
    request: Request,
    who: AdminPrincipal,
    svc: OrderServiceDep,
    status: OrderStatus | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    page: Page = 1,
    page_size: Size = 20,
):
    rows, meta = await svc.search(
        code=None,
        phone=None,
        name=None,
        created_from=from_,
        created_to=to,
        status=status,
        page=page,
        page_size=page_size,
    )
    return ok(request, {"orders": rows}, meta=meta)


@router.get("/orders/{order_id}")
async def order_detail(
    order_id: str, request: Request, who: AdminPrincipal, svc: OrderServiceDep
):
    order, items = await svc.get_active(order_id)
    return ok(request, {"order": await svc.staff_detail(order, items)})


@router.post("/orders/{order_id}/retention")
async def extend_retention(
    order_id: str, body: RetentionExtendIn, request: Request, svc: Admin
):
    order = await svc.extend_retention(order_id, body.expires_at, body.reason)
    return ok(
        request,
        {
            "order_id": str(order.id),
            "retention_expires_at": iso(order.retention_expires_at),
        },
    )


@router.get("/config")  # AC-6.3
async def get_config(request: Request, who: AdminPrincipal):
    cfg = await request.app.state.config_provider.get()
    return ok(request, {"config": cfg.model_dump(mode="json", exclude={"printers"})})


@router.put("/config/{section}")
async def update_config(
    section: Section,
    body: Annotated[dict[str, Any], Body()],
    request: Request,
    svc: Admin,
):
    current = await request.app.state.config_provider.get()
    return ok(request, {section: await svc.update_config(current, section, body)})


@router.get("/audit-logs")  # AC-7.3
async def audit_logs(
    request: Request,
    svc: Admin,
    action: AuditAction | None = None,
    order_id: UUID | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    page: Page = 1,
    page_size: Size = 50,
):
    rows, meta = await svc.audit_logs(action, order_id, from_, to, page, page_size)
    return ok(request, {"entries": rows}, meta=meta)


@router.get("/reports/summary")
async def report_summary(
    request: Request,
    svc: Admin,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
):
    end = to or utcnow()
    return ok(request, await svc.summary(from_ or end - timedelta(days=30), end))


@router.get("/system/health")
async def system_health(request: Request, svc: Admin):
    return ok(request, await svc.health(request.app.state.storage))
