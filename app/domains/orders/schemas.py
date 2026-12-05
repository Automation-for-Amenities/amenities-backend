
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import OrderStatus

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.shared.enums import PaymentMethod

class OrderCreate(BaseModel):

    customer_name: str | None = Field(
        default=None,
        max_length=100
    )

    phone_number: str | None = Field(
        default=None,
        max_length=20
    )


class OrderResponse(BaseModel):

    id: UUID

    customer_id: UUID | None

    customer_name: str | None

    phone_number: str | None

    status: OrderStatus

    created_at: datetime

    updated_at: datetime

    expires_at: datetime

    model_config = ConfigDict(
        from_attributes=True
    )




class CreateDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_settings: dict[str, Any] | None = None


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: dict[str, Any]


class ReorderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_ids: list[str]


class ApplySettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_item_id: str
    target_item_ids: Literal["all"] | list[str]
    confirm_overwrite: bool = False


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=100)
    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = re.sub(r"[\s-]", "", v)
        if not re.fullmatch(r"\+?\d{7,15}", v):
            raise ValueError("Enter a valid phone number.")
        return v


class SubmitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact: ContactIn | None = None
    payment_method: PaymentMethod = PaymentMethod.COUNTER
    recovery_pin: str | None = Field(default=None, pattern=r"^\d{4,6}$")
