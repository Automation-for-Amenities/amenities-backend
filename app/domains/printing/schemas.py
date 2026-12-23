from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrintRequestIn(BaseModel):
    """S-07 body: submit order items to the print queue (FR-3, FR-12.9, AC-9.8).

    printer_id is optional. When omitted, each item is auto-routed to the best
    online (CUPS-backed) printer that matches its Print Settings. When set, all
    selected items are attached to that printer; unsupported properties are flagged.
    """
    model_config = ConfigDict(extra="forbid")
    printer_id: str | None = Field(
        default=None,
        max_length=40,
        description="Optional. Omit to auto-select per item from online printers.",
    )
    item_ids: Literal["all"] | list[str] = "all"
