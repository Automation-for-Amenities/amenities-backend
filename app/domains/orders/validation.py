"""Authoritative server-side Print Settings validation and pricing (FR-12.5, FR-12.6)."""
import math
import re
from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from app.core.config_schema import PricingConfig, PrintOptions
from app.shared.exceptions import AppError, FieldError, validation_error
from app.shared.print_settings import PrintSettings

_RANGE = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$")


def selected_page_count(value: str, page_count: int | None) -> int:
    """Pages printed for a range such as 'all' or '1-3,5'. Raises ValueError with a customer-safe
    message. With page_count=None only the syntax is checked."""
    v = value.strip().lower()
    if v == "all":
        return page_count or 0
    spans: list[tuple[int, int]] = []
    for part in v.split(","):
        m = _RANGE.match(part)
        if not m:
            raise ValueError("Use 'all' or a range such as 1-3,5.")
        start, end = int(m.group(1)), int(m.group(2) or m.group(1))
        if start < 1 or end < start:
            raise ValueError("Invalid page range.")
        if page_count is not None and end > page_count:
            raise ValueError(f"Page range exceeds the detected page count ({page_count}).")
        spans.append((start, end))
    spans.sort()
    total, cur_s, cur_e = 0, *spans[0]
    for s, e in spans[1:]:
        if s <= cur_e + 1:
            cur_e = max(cur_e, e)
        else:
            total, cur_s, cur_e = total + cur_e - cur_s + 1, s, e
    return total + cur_e - cur_s + 1


def merge_settings(base: PrintSettings, provided: dict, prefix: str = "settings") -> PrintSettings:
    try:
        return PrintSettings.model_validate({**base.model_dump(mode="json"), **provided})
    except ValidationError as exc:
        raise validation_error([FieldError(f"{prefix}.{'.'.join(str(p) for p in e['loc'])}", e["msg"])
                                for e in exc.errors()])


def validate_settings(s: PrintSettings, opts: PrintOptions, page_count: int | None,
                      prefix: str = "settings") -> list[FieldError]:
    errs: list[FieldError] = []
    if s.paper_size not in {p.code for p in opts.paper_sizes if p.enabled}:
        errs.append(FieldError(f"{prefix}.paper_size", f"Paper size '{s.paper_size}' is not available."))
    if s.colour_mode not in opts.colour_modes:
        errs.append(FieldError(f"{prefix}.colour_mode", "Colour mode is not available."))
    if s.sides not in opts.sides:
        errs.append(FieldError(f"{prefix}.sides", "Sides option is not available."))
    if s.orientation not in opts.orientations:
        errs.append(FieldError(f"{prefix}.orientation", "Orientation is not available."))
    if s.copies > opts.max_copies:
        errs.append(FieldError(f"{prefix}.copies", f"Copies must be between 1 and {opts.max_copies}."))
    if s.pages_per_sheet not in opts.pages_per_sheet:
        errs.append(FieldError(f"{prefix}.pages_per_sheet", "Pages per sheet value is not available."))
    if s.finishing not in opts.finishing:
        errs.append(FieldError(f"{prefix}.finishing", "Finishing option is not available."))
    try:
        selected_page_count(s.page_range, page_count)
    except ValueError as exc:
        errs.append(FieldError(f"{prefix}.page_range", str(exc)))
    values = s.model_dump(mode="json")
    for combo in opts.incompatible_combinations:
        if all(values.get(k) == v for k, v in combo.when.items()):
            errs.append(FieldError(prefix, combo.reason))
    return errs


def raise_if(errors: list[FieldError]) -> None:
    if errors:
        raise validation_error(errors)


def line_price(s: PrintSettings, page_count: int, pricing: PricingConfig) -> Decimal:
    """price = unit_price(paper, colour) x faces x copies + finishing fee x copies,
    faces = ceil(pages_in_range / pages_per_sheet). Matches the catalogue examples (48.00, 150.00)."""
    faces = math.ceil(selected_page_count(s.page_range, page_count) / s.pages_per_sheet)
    values = s.model_dump(mode="json")
    rule = next((r for r in pricing.rules if all(values.get(k) == v for k, v in r.match.items())), None)
    if rule is None:
        raise AppError(422, "VALIDATION_ERROR", "No price is configured for these settings.",
                       details=[{"field": "settings.paper_size", "message": "No price rule matches."}])
    fee = pricing.finishing_fees.get(s.finishing, Decimal("0"))
    return ((rule.unit_price * faces + fee) * s.copies).quantize(Decimal("0.01"), ROUND_HALF_UP)
