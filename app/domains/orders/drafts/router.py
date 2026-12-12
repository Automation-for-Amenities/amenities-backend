"""Draft endpoints G-02..G-11 (API Catalogue 2.1). Auth: Draft Token header. No account needed (FR-6)."""

import json

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.security import Principal, get_optional_principal
from app.dependencies import get_draft_service
from app.domains.orders.drafts.models import Draft
from app.domains.orders.drafts.schemas import (
    ApplySettingsIn,
    CreateDraftIn,
    ReorderIn,
    SettingsIn,
    SubmitIn,
)
from app.domains.orders.drafts.service import DraftService
from app.shared.enums import ActorType
from app.shared.exceptions import AppError
from app.shared.http import client_ip
from app.shared.responses import ok

router = APIRouter(prefix="/public", tags=["guest"])


async def authed_draft(
    draft_id: str,
    request: Request,
    x_draft_token: str | None = Header(default=None),
    service: DraftService = Depends(get_draft_service),
) -> Draft:
    return await service.authenticate(draft_id, x_draft_token, client_ip(request))


@router.get("/config")  # G-02 | FR-1, FR-12.1, FR-12.2
async def public_config(
    request: Request, service: DraftService = Depends(get_draft_service)
):
    c = service.config
    return ok(
        request,
        {
            "upload_limits": c.upload_limits.model_dump(mode="json"),
            "print_options": {
                "paper_sizes": [
                    {"code": p.code, "label": p.label}
                    for p in c.print_options.paper_sizes
                    if p.enabled
                ],
                "colour_modes": [m.value for m in c.print_options.colour_modes],
                "sides": [s.value for s in c.print_options.sides],
                "max_copies": c.print_options.max_copies,
                "orientations": [o.value for o in c.print_options.orientations],
                "pages_per_sheet": c.print_options.pages_per_sheet,
                "finishing": c.print_options.finishing,
            },
            "defaults": c.print_options.defaults.model_dump(mode="json"),
            "currency": c.pricing.currency,
            "retention_hours": c.retention.retention_hours,
        },
    )


@router.post("/drafts", status_code=201)  # G-03 | FR-1, FR-11.10/.11, AC-9.13
async def create_draft(
    request: Request,
    body: CreateDraftIn | None = None,
    service: DraftService = Depends(get_draft_service),
    principal: Principal | None = Depends(get_optional_principal),
):
    owner = (
        principal.user_id
        if principal and principal.role == ActorType.ACCOUNT_HOLDER
        else None
    )
    draft, token = await service.create_draft(
        client_ip(request), body.default_settings if body else None, owner_user_id=owner
    )
    return ok(request, {**await service.view(draft), "draft_token": token}, 201)


@router.get("/drafts/{draft_id}")  # G-04
async def get_draft(
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    return ok(request, await service.view(draft))


@router.post(
    "/drafts/{draft_id}/files", status_code=201
)  # G-05 | FR-1, FR-11.2/.3, AC-9.13
async def add_file(
    request: Request,
    file: UploadFile = File(...),
    settings: str | None = Form(default=None),
    page_count: int | None = Form(default=None, ge=1, le=5000),
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    provided: dict = {}
    if settings:
        try:
            provided = json.loads(settings)
            if not isinstance(provided, dict):
                raise ValueError
        except ValueError:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Invalid settings.",
                details=[{"field": "settings", "message": "Must be a JSON object."}],
            )
    limit = service.config.upload_limits.max_file_size_mb * 1024 * 1024
    data = await file.read(limit + 1)  # never buffer more than the limit
    return ok(
        request,
        await service.add_file(draft, file.filename, data, provided, page_count),
        201,
    )


@router.get("/drafts/{draft_id}/files/{item_id}/file")
async def preview_file(
    draft_id: str,
    item_id: str,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    path, filename, media_type = await service.preview_file(draft, item_id)
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/drafts/{draft_id}/files/{item_id}")  # G-06
async def remove_file(
    item_id: str,
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    return ok(request, await service.remove_file(draft, item_id))


@router.put("/drafts/{draft_id}/reorder")  # G-07
async def reorder(
    body: ReorderIn,
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    return ok(request, await service.reorder(draft, body.item_ids))


@router.put("/drafts/{draft_id}/default-settings")  # G-08 | FR-12.2, AC-9.3
async def set_defaults(
    body: SettingsIn,
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    data = await service.set_defaults(draft, body.settings)
    return ok(
        request,
        {
            "default_settings": data["default_settings"],
            "items": data["items"],
            "pricing": data["pricing"],
        },
    )


@router.put(
    "/drafts/{draft_id}/files/{item_id}/settings"
)  # G-09 | FR-12.1/.5/.6, AC-9.2, AC-9.5
async def set_item_settings(
    item_id: str,
    body: SettingsIn,
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    return ok(request, await service.set_item_settings(draft, item_id, body.settings))


@router.post("/drafts/{draft_id}/apply-settings")  # G-10 | FR-12.3, AC-9.3
async def apply_settings(
    body: ApplySettingsIn,
    request: Request,
    draft: Draft = Depends(authed_draft),
    service: DraftService = Depends(get_draft_service),
):
    return ok(
        request,
        await service.apply_settings(
            draft, body.source_item_id, body.target_item_ids, body.confirm_overwrite
        ),
    )


@router.post(
    "/drafts/{draft_id}/submit", status_code=201
)  # G-11 | FR-11.13, AC-1.1, AC-9.1, AC-9.11
async def submit(
    draft_id: str,
    body: SubmitIn,
    request: Request,
    x_draft_token: str | None = Header(default=None),
    service: DraftService = Depends(get_draft_service),
    principal: Principal | None = Depends(get_optional_principal),
):
    # Locks the draft row so a concurrent second submit waits, then gets 410.
    draft = await service.authenticate(
        draft_id, x_draft_token, client_ip(request), lock=True
    )
    # Prefer the JWT owner when present; otherwise keep any owner set at draft creation (FR-7).
    owner = None
    if principal and principal.role == ActorType.ACCOUNT_HOLDER:
        owner = principal.user_id
    elif draft.owner_user_id:
        owner = draft.owner_user_id
    result = await service.submit(
        draft,
        contact=body.contact.model_dump() if body.contact else None,
        payment_method=body.payment_method,
        recovery_pin=body.recovery_pin,
        client_ip=client_ip(request),
        owner_user_id=owner,
    )
    return ok(request, result, 201)
