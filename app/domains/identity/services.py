from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domains.identity.models import User, UserRole
from app.domains.identity.repository import UserRepository
from app.domains.identity.schemas import CreateUser, LoginRequest, TokenResponse, UserResponse
from app.shared.enums import ActorType
from app.shared.exceptions import AppError


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class UserService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repository = UserRepository(db)
        self.settings = get_settings()

    def _hash_password(self, password: str) -> str:
        return pwd_context.hash(password)

    def _verify_password(self, plain_password: str, hashed_password: str) -> bool:
        return pwd_context.verify(plain_password, hashed_password)

    def _create_access_token(self, user_id: str, role: str) -> str:
        expire = datetime.now(timezone.utc) + timedelta(minutes=self.settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        to_encode = {"sub": user_id, "role": role, "exp": expire}
        return jwt.encode(to_encode, self.settings.SECRET_KEY, algorithm=self.settings.ALGORITHM)

    def _user_to_response(self, user: User) -> UserResponse:
        return UserResponse(
            id=str(user.id),
            full_name=user.name,
            phone=user.phone,
            email=user.email,
            role=user.role,
            created_at=user.created_at,
            updated_at=user.updated_at,
            expires_at=user.expires_at
        )

    async def register_user(self, data: CreateUser) -> TokenResponse:
        print(f"Registering user with data: {data}")
        # Check if phone number already exists
        if await self.repository.get_by_phone(data.phone):
            raise AppError(409, "PHONE_EXISTS", "A user with this phone number already exists.")

        # Check if email already exists (if provided)
        if data.email and await self.repository.get_by_email(data.email):
            raise AppError(409, "EMAIL_EXISTS", "A user with this email already exists.")

        # Create new user
        expires_at = datetime.now(timezone.utc) + timedelta(days=365)  # 1 year expiry
        user = User(
            name=data.full_name,
            phone=data.phone,
            email=data.email,
            password_hash=self._hash_password(data.password),
            role=UserRole.ACCOUNT_HOLDER,
            expires_at=expires_at
        )

        print(f"Creating user: {user}")
        created_user = await self.repository.create(user)
        await self.db.commit()
        await self.db.refresh(created_user)

        # Generate token
        access_token = self._create_access_token(str(created_user.id), created_user.role)
        expires_in = self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

        return TokenResponse(
            access_token=access_token,
            expires_in=expires_in,
            user=self._user_to_response(created_user)
        )

    async def login(self, data: LoginRequest) -> TokenResponse:
        user = await self.repository.get_by_phone(data.phone)
        if not user:
            raise AppError(401, "INVALID_CREDENTIALS", "Invalid phone number or password.")

        if not self._verify_password(data.password, user.password_hash):
            raise AppError(401, "INVALID_CREDENTIALS", "Invalid phone number or password.")

        if not user.status:
            raise AppError(403, "ACCOUNT_DISABLED", "Your account has been disabled.")

        # Generate token
        access_token = self._create_access_token(str(user.id), user.role)
        expires_in = self.settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

        return TokenResponse(
            access_token=access_token,
            expires_in=expires_in,
            user=self._user_to_response(user)
        )

    async def get_all_users(self) -> list[UserResponse]:
        users = await self.repository.get_all()
        return [self._user_to_response(user) for user in users]

    async def get_user_by_id(self, user_id: str) -> UserResponse | None:
        from uuid import UUID
        try:
            user_uuid = UUID(user_id)
        except ValueError:
            return None
        user = await self.repository.get_by_id(user_uuid)
        if user:
            return self._user_to_response(user)
        return None