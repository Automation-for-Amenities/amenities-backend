"""Bearer-JWT authentication and role checks.

Access tokens are JWTs that carry a `tv` (token_version) claim. On every authenticated
request we load the user and reject the token if the user is missing, inactive, or the
version no longer matches (logout / future password-reset bumps the version).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.identity.models import User
from app.infrastructure.database.session import get_session
from app.shared.enums import ActorType
from app.shared.exceptions import AppError
from app.shared.utils import parse_uuid

_bearer = HTTPBearer(auto_error=False)
_ROLES = {ActorType.ACCOUNT_HOLDER, ActorType.OPERATOR, ActorType.ADMINISTRATOR}

SessionDep = Annotated[AsyncSession, Depends(get_session)]

BearerDep = Annotated[HTTPAuthorizationCredentials|None, Depends(_bearer)]


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: ActorType


async def _resolve_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
    *,
    required: bool,
) -> Principal | None:
    unauth = AppError(401, "UNAUTHENTICATED", "Authentication required.")
    if creds is None:
        if required:
            raise unauth
        return None

    settings = request.app.state.settings
    try:
        claims = jwt.decode(creds.credentials, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if claims.get("type") != "access":
            raise ValueError("not an access token")
        subject = str(claims["sub"])
        token_version = int(claims["tv"])
        user_id = parse_uuid(subject)
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        if required:
            raise unauth
        return None

    user = await session.get(User, user_id)
    if user is None or not user.is_active or int(user.token_version) != token_version:
        if required:
            raise unauth
        return None

    try:
        role = ActorType(user.role)
    except ValueError:
        if required:
            raise unauth
        return None
    if role not in _ROLES:
        if required:
            raise unauth
        return None

    return Principal(str(user.id), role)


async def get_principal(
    request: Request,
    session: SessionDep,
    creds: BearerDep,
) -> Principal:
    principal = await _resolve_principal(request, creds, session, required=True)
    assert principal is not None
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def require_roles(*roles: ActorType) -> Callable[..., object]:
    async def dependency(principal: PrincipalDep) -> Principal:
        if principal.role not in roles:
            raise AppError(403, "FORBIDDEN", "You do not have permission for this action.")
        return principal
    return dependency


staff_only = require_roles(ActorType.OPERATOR, ActorType.ADMINISTRATOR)
admin_only = require_roles(ActorType.ADMINISTRATOR)
account_holder_only = require_roles(ActorType.ACCOUNT_HOLDER)


async def get_optional_principal(
    request: Request,
    creds: BearerDep,
    session: SessionDep,
) -> Principal | None:
    """Bearer present and valid → Principal; missing/invalid → None (guest flows stay open)."""
    return await _resolve_principal(request, creds, session, required=False)
