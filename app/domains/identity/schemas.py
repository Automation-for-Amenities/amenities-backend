
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CreateUser(BaseModel):
    customer_name: str = Field(max_length=100)

    phone_number: str = Field(max_length=13)

    email: str | None = Field(default=None, max_length=100)

    password: str = Field(max_length=100)


class UserResponse(BaseModel):
    id: str

    customer_name: str

    phone_number: str

    email: str | None

    created_at: datetime
    
    updated_at: datetime

    expires_at: datetime

    model_config = ConfigDict(
        from_attributes=True
    )