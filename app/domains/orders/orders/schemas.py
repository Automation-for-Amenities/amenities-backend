from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import OrderStatus, PaymentMethod


class LookupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=32)


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: PaymentMethod
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    reference: str | None = Field(default=None, max_length=100)


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: OrderStatus
    note: str | None = Field(default=None, max_length=200)


class AdminStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: OrderStatus
    reason: str = Field(min_length=3, max_length=300)


class PrintedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    printed: bool
