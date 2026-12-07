
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class CreateUser(BaseModel):
    full_name: str = Field(max_length=100)

    phone: str = Field(max_length=13)

    email: EmailStr | None = Field(default=None, max_length=100)

    password: str = Field(min_length=8, max_length=100)


class LoginRequest(BaseModel):
    phone: str = Field(max_length=13)
    password: str = Field(min_length=8, max_length=100)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: "UserResponse"


class UserResponse(BaseModel):
    id: str
    full_name: str
    phone: str
    email: str | None
    role: str
    created_at: datetime
    updated_at: datetime
    expires_at: datetime

    model_config = ConfigDict(
        from_attributes=True
    )


# Update forward reference
TokenResponse.model_rebuild()