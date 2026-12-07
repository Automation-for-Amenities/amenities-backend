"""Bearer-JWT authentication and role checks."""

from dataclasses import dataclass
from typing import Callable

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.shared.enums import ActorType
from app.shared.exceptions import AppError

_bearer = HTTPBearer(auto_error=False)
_ROLES = {ActorType.ACCOUNT_HOLDER, ActorType.OPERATOR, ActorType.ADMINISTRATOR}


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: ActorType


async def get_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    unauth = AppError(401, "UNAUTHENTICATED", "Authentication required.")
    if creds is None:
        raise unauth
    settings = request.app.state.settings
    try:
        claims = jwt.decode(creds.credentials, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if claims.get("type") != "access":
            raise unauth
        role, subject = ActorType(claims["role"]), str(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauth
    if role not in _ROLES or not subject:
        raise unauth
    return Principal(subject, role)


def require_roles(*roles: ActorType) -> Callable[..., object]:
    async def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in roles:
            raise AppError(403, "FORBIDDEN", "You do not have permission for this action.")
        return principal
    return dependency


staff_only = require_roles(ActorType.OPERATOR, ActorType.ADMINISTRATOR)
admin_only = require_roles(ActorType.ADMINISTRATOR)
