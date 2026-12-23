"""Admin request bodies for printer catalog CRUD."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrinterCapabilitiesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper_sizes: list[str] = Field(default_factory=lambda: ["A4"])
    colour: bool = True
    duplex: bool = True
    staple: bool = False


class PrinterCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    printer_id: str = Field(min_length=3, max_length=150)
    name: str = Field(min_length=1, max_length=150)
    queue_name: str = Field(min_length=1, max_length=150)
    status: Literal["online", "offline", "disabled"] = "online"
    capabilities: PrinterCapabilitiesIn = Field(default_factory=PrinterCapabilitiesIn)


class PrinterUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    queue_name: str | None = Field(default=None, min_length=1, max_length=120)
    status: Literal["online", "offline", "disabled"] | None = None
    enabled: bool | None = None
    capabilities: PrinterCapabilitiesIn | None = None
