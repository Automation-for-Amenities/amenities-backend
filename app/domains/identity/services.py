"""Application services for registration and the complete token lifecycle."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.config_schema import SystemConfig
from app.domains.identity.models import RefreshToken, User
from app.domains.identity.security import (
    generate_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.shared.exceptions import AppError
from app.shared.utils import new_uuid, parse_uuid, utcnow


class IdentityService:
    def __init__(self, session: AsyncSession, config: SystemConfig, settings: Settings) -> None:
        self.session = session
        self.config = config
        self.settings = settings

    def _issue_access_token(self, user: User) -> str:
        return generate_access_token(
            user_id=str(user.id),
            role=user.role,
            token_version=user.token_version,
            secret_key=self.settings.SECRET_KEY,
            expires_minutes=self.settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            algorithm=self.settings.ALGORITHM,
        )

    def _token_response(self, user: User, refresh_token: str) -> dict[str, Any]:
        return {
            "access_token": self._issue_access_token(user),
            "token_type": "bearer",
            "expires_in": self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "refresh_token": refresh_token,
            "user": {"user_id": str(user.id), "full_name": user.full_name, "role": user.role},
        }

    def _build_refresh_token_record(
        self,
        user_id: UUID,
        raw_token: str,
        issued_at: datetime,
    ) -> RefreshToken:
        return RefreshToken(
            id=new_uuid(),
            user_id=user_id,
            token_hash=hash_refresh_token(raw_token),
            expires_at=issued_at + timedelta(days=self.settings.REFRESH_TOKEN_EXPIRE_DAYS),
            created_at=issued_at,
        )

    async def register(self, data: dict[str, Any]) -> User:
        roll_no = data.get("roll_no")
        email = data.get("email")
        phone = data.get("phone")

        # Normalize
        if roll_no is not None:
            roll_no = roll_no.strip() or None
        if email is not None:
            email = email.strip().lower() or None
        if phone is not None:
            phone = phone.strip() or None

        if not any((roll_no, email, phone)):
            raise AppError(
                422, "VALIDATION_ERROR",
                "At least one of roll_no, email, or phone is required.",
            )

        conditions = []
        if roll_no is not None:
            conditions.append(User.roll_no == roll_no)
        if email is not None:
            conditions.append(User.email == email)
        if phone is not None:
            conditions.append(User.phone == phone)

        existing = await self.session.scalar(select(User).where(or_(*conditions)))
        if existing:
            raise AppError(409, "CONFLICT", "An account with this roll_no, phone, or email already exists.")

        now = utcnow()
        user = User(
            id=uuid4(),
            full_name=data["full_name"],
            roll_no=roll_no,
            phone=phone,
            email=email,
            password_hash=hash_password(data["password"]),
            role="account_holder",
            is_active=True,
            token_version=0,
            created_at=now,
            updated_at=now,
        )
        self.session.add(user)
        try:
            await self.session.commit()
            await self.session.refresh(user)
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError(409, "CONFLICT", "An account with this roll_no, phone, or email already exists.") from exc
        return user
   
    async def login(self, identifier: str, password: str) -> dict[str, Any]:
        normalized = identifier.strip()
        user = await self.session.scalar(
            select(User).where(
                or_(
                    User.email == normalized.lower(),
                    User.phone == normalized,
                    User.roll_no == normalized,
                )
            )
        )
        if user is None or not verify_password(password, user.password_hash):
            raise AppError(401, "INVALID_CREDENTIALS", "Invalid roll_no/email/phone or password.")
        if not user.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "This account has been disabled.")

        refresh_token = generate_refresh_token()
        now = utcnow()
        self.session.add(self._build_refresh_token_record(user.id, refresh_token, now))
        await self.session.commit()
        return self._token_response(user, refresh_token)

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        now = utcnow()
        token_hash = hash_refresh_token(refresh_token)
        record = await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
        if record is None or record.revoked_at is not None or record.expires_at <= now:
            raise AppError(401, "INVALID_REFRESH_TOKEN", "Refresh token is invalid or expired.")

        user = await self.session.get(User, record.user_id)
        if user is None or not user.is_active:
            record.revoked_at = now
            await self.session.commit()
            raise AppError(401, "INVALID_REFRESH_TOKEN", "Refresh token is invalid or expired.")

        # Rotate atomically: the presented token becomes unusable when the replacement is stored.
        record.revoked_at = now
        replacement = generate_refresh_token()
        self.session.add(self._build_refresh_token_record(user.id, replacement, now))
        await self.session.commit()
        # Access token carries the *current* token_version so a logout on another device
        # invalidates this access token on the next request (and after refresh too).
        return self._token_response(user, replacement)

    async def logout(self, refresh_token: str) -> None:
        """Global logout: bump token_version (kills all access JWTs) and revoke every refresh token."""
        now = utcnow()
        token_hash = hash_refresh_token(refresh_token)
        record = await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        if record is None:
            # Idempotent: unknown token is a no-op (do not leak existence).
            return

        user = await self.session.get(User, record.user_id)
        if user is not None:
            user.token_version = int(user.token_version) + 1
            user.updated_at = now

        await self.session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == record.user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await self.session.commit()

    async def get_current_user(self, user_id: str) -> User:
        try:
            user = await self.session.get(User, parse_uuid(user_id))
        except ValueError:
            user = None
        if user is None or not user.is_active:
            raise AppError(401, "UNAUTHENTICATED", "Authentication required.")
        return user
