"""Admin-configurable business rules (FR-8, NFR-5, AC-6.3). A ConfigProvider hides where they
live; v1 slice ships a static provider, the DB-backed one arrives with D-10..D-14."""
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, Field

from app.shared.enums import ColourMode, Orientation, Sides
from app.shared.print_settings import PrintSettings


class PaperSize(BaseModel):
    code: str
    label: str
    enabled: bool = True


class IncompatibleCombination(BaseModel):
    when: dict[str, str]
    reason: str


class PrintOptions(BaseModel):
    paper_sizes: list[PaperSize] = [PaperSize(code="A4", label="A4"), PaperSize(code="A3", label="A3"),
                                    PaperSize(code="A5", label="A5")]
    colour_modes: list[ColourMode] = list(ColourMode)
    sides: list[Sides] = list(Sides)
    orientations: list[Orientation] = list(Orientation)
    pages_per_sheet: list[int] = [1, 2, 4]
    finishing: list[str] = ["none", "staple"]
    max_copies: int = 100
    incompatible_combinations: list[IncompatibleCombination] = []
    defaults: PrintSettings = PrintSettings()


class UploadLimits(BaseModel):
    allowed_file_types: list[str] = ["pdf", "docx", "jpg", "png"]  # SRS 2.5 default
    max_file_size_mb: int = 20
    max_files_per_order: int = 10


class RetentionConfig(BaseModel):
    retention_hours: int = 48
    deletion_tolerance_minutes: int = 5
    audit_log_retention_days: int = 365


class DraftConfig(BaseModel):  # FR-8, FR-11.12, FR-11.14
    inactivity_ttl_minutes: int = 120
    absolute_lifetime_hours: int = 24
    max_drafts_per_ip: int = 5
    max_staged_bytes: int = 100 * 1024 * 1024


class PricingRule(BaseModel):
    name: str
    match: dict[str, str]
    unit_price: Decimal  # per printed face


class PricingConfig(BaseModel):
    currency: str = "INR"
    rules: list[PricingRule] = Field(default_factory=lambda: [
        PricingRule(name=f"{s} {'B&W' if c == 'bw' else 'Colour'} per face",
                    match={"paper_size": s, "colour_mode": c}, unit_price=Decimal(p))
        for s, bw, col in (("A4", "2.00", "10.00"), ("A3", "6.00", "30.00"), ("A5", "1.00", "5.00"))
        for c, p in (("bw", bw), ("colour", col))])
    finishing_fees: dict[str, Decimal] = {"staple": Decimal("1.00")}  # per copy



class PrinterCapabilities(BaseModel):
    paper_sizes: list[str] = ["A4", "A5"]
    colour: bool = True
    duplex: bool = True
    staple: bool = False


class PrinterConfig(BaseModel):
    """Configured local/LAN printer or virtual queue (S-06, FR-12.9)."""
    printer_id: str
    name: str
    status: str = "online"  # online | offline | error
    capabilities: PrinterCapabilities = PrinterCapabilities()


class SystemConfig(BaseModel):
    retention: RetentionConfig = RetentionConfig()
    upload_limits: UploadLimits = UploadLimits()
    print_options: PrintOptions = PrintOptions()
    drafts: DraftConfig = DraftConfig()
    pricing: PricingConfig = PricingConfig()
    printers: list[PrinterConfig] = Field(default_factory=lambda: [
        PrinterConfig(
            printer_id="prn_01",
            name="Front Desk A4 Laser",
            status="online",
            capabilities=PrinterCapabilities(
                paper_sizes=["A4", "A5"], colour=True, duplex=True, staple=False,
            ),
        ),
        PrinterConfig(
            printer_id="prn_pdf",
            name="Virtual PDF Queue",
            status="online",
            capabilities=PrinterCapabilities(
                paper_sizes=["A4", "A3", "A5"], colour=True, duplex=True, staple=True,
            ),
        ),
    ])


class ConfigProvider(Protocol):
    async def get(self) -> SystemConfig: ...


class StaticConfigProvider:
    def __init__(self, config: SystemConfig | None = None) -> None:
        self.config = config or SystemConfig()

    async def get(self) -> SystemConfig:
        return self.config
