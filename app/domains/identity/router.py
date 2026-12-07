from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.security import Principal, get_principal
from app.dependencies import get_identity_service
from app.domains.identity.schemas import LoginIn, LogoutIn, RefreshIn, RegisterIn
from app.domains.identity.services import IdentityService
from app.shared.responses import ok

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register", status_code=201)
async def register(
    body: RegisterIn,
    request: Request,
    svc: IdentityService = Depends(get_identity_service),
) -> Any:
    user = await svc.register(body.model_dump())
    return ok(request, {"user": {
        "user_id": str(user.id), "full_name": user.full_name,
        "phone": user.phone, "email": user.email, "role": user.role,
    }}, 201)


@router.post("/login")
async def login(
    body: LoginIn,
    request: Request,
    svc: IdentityService = Depends(get_identity_service),
) -> Any:
    result = await svc.login(identifier=body.identifier, password=body.password)
    return ok(request, result)


@router.post("/refresh")
async def refresh(
    body: RefreshIn,
    request: Request,
    svc: IdentityService = Depends(get_identity_service),
) -> Any:
    return ok(request, await svc.refresh(body.refresh_token))


@router.post("/logout")
async def logout(
    body: LogoutIn,
    request: Request,
    svc: IdentityService = Depends(get_identity_service),
) -> Any:
    await svc.logout(body.refresh_token)
    return ok(request, {"message": "Logged out successfully."})


@router.get("/me")
async def me(
    request: Request,
    principal: Principal = Depends(get_principal),
    svc: IdentityService = Depends(get_identity_service),
) -> Any:
    user = await svc.get_current_user(principal.user_id)
    return ok(request, {"user": {
        "user_id": str(user.id), "full_name": user.full_name,
        "phone": user.phone, "email": user.email, "role": user.role,
    }})
