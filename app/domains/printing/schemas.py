from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrintRequestIn(BaseModel):
    """S-07 body: submit order items to a print queue (FR-3, FR-12.9, AC-9.8)."""
    model_config = ConfigDict(extra="forbid")
    printer_id: str = Field(min_length=1, max_length=40)
    item_ids: Literal["all"] | list[str] = "all"
