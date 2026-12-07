"""Bearer-JWT authentication and role checks (FR-9, AC-3.3). The role claim is checked on every
request. Assumed token claims: `sub` (user id) and `role` (account_holder | operator | administrator);
adjust here if the identity module issues different claims."""
from dataclasses import dataclass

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


async def get_principal(request: Request,
                        creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    unauth = AppError(401, "UNAUTHENTICATED", "Authentication required.")
    if creds is None:
        raise unauth
    s = request.app.state.settings
    try:
        claims = jwt.decode(creds.credentials, s.SECRET_KEY, algorithms=[s.ALGORITHM])
        role, sub = ActorType(claims["role"]), str(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauth
    if role not in _ROLES:
        raise unauth
    return Principal(sub, role)


def require_roles(*roles: ActorType):
    async def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in roles:
            raise AppError(403, "FORBIDDEN", "You do not have permission for this action.")
        return principal
    return dependency


staff_only = require_roles(ActorType.OPERATOR, ActorType.ADMINISTRATOR)
admin_only = require_roles(ActorType.ADMINISTRATOR)
