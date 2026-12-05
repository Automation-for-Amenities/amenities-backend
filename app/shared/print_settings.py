"""FR-12.1 Print Settings value object (pure data; validated against admin config in
app/domains/orders/validation.py)."""
from pydantic import BaseModel, ConfigDict, Field

from app.shared.enums import ColourMode, Orientation, Sides


class PrintSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paper_size: str = "A4"
    colour_mode: ColourMode = ColourMode.BW
    sides: Sides = Sides.DOUBLE_LONG_EDGE
    copies: int = Field(default=1, ge=1)
    orientation: Orientation = Orientation.AUTO
    page_range: str = Field(default="all", max_length=100)
    pages_per_sheet: int = Field(default=1, ge=1)
    finishing: str = "none"
