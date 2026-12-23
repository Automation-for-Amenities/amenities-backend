from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.identity.models import UserRole
from app.domains.identity.schemas import RegisterIn


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreateIn(RegisterIn):
    role: UserRole = UserRole.ACCOUNT_HOLDER


class UserUpdateIn(_Strict):
    full_name: str | None = Field(None, min_length=2, max_length=100)
    role: UserRole | None = None
    is_active: bool | None = None


class PasswordResetIn(_Strict):
    password: str | None = Field(default=None, min_length=8, max_length=128)


class RetentionExtendIn(_Strict):
    expires_at: datetime
    reason: str = Field(min_length=3, max_length=200)


Section = Literal["retention", "upload-limits", "print-options", "pricing", "drafts"]
