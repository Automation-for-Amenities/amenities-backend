"""Printer selection from Print Settings vs configured (CUPS-backed) printers.

Used by S-07 when printer_id is omitted: each order item is routed independently
to the best online printer that can apply its properties (FR-3, FR-12.9, AC-9.8).

When printer_id is supplied, the caller forces that printer and relies on
map_settings() to flag capability gaps.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config_schema import PrinterConfig
from app.domains.printing.queue import MappedJob, map_settings
from app.shared.print_settings import PrintSettings


# Settings that block auto-routing when unsupported (job cannot physically print).
_HARD_REQUIREMENTS = frozenset({"paper_size"})


@dataclass(frozen=True)
class RouteDecision:
    printer: PrinterConfig
    mapped: MappedJob
    score: int  # higher = better fit; -1 when forced with flags only
    auto: bool


def _hard_mismatches(mapped: MappedJob) -> list[dict]:
    return [
        f for f in mapped.flagged_settings
        if f.get("setting") in _HARD_REQUIREMENTS
    ]


def score_mapping(mapped: MappedJob) -> int | None:
    """Return fitness score, or None if a hard requirement is unmet.

    Score = 100 - 10*flag_count + bonus for applied finishing/duplex/colour.
    """
    if _hard_mismatches(mapped):
        return None
    flags = len(mapped.flagged_settings)
    applied = set(mapped.applied_settings)
    bonus = 0
    for key in ("colour_mode", "sides", "finishing"):
        if key in applied:
            bonus += 1
    return 100 - 10 * flags + bonus


def online_printers(printers: list[PrinterConfig]) -> list[PrinterConfig]:
    return [p for p in printers if p.status == "online"]


def select_printer_for_item(
    settings: dict,
    printers: list[PrinterConfig],
) -> RouteDecision:
    """Pick the best online printer for one item's Print Settings.

    Raises ValueError if no online printer can satisfy hard requirements
    (e.g. paper size).
    """
    candidates = online_printers(printers)
    if not candidates:
        raise ValueError("No online printers are available.")

    best: RouteDecision | None = None
    for printer in candidates:
        mapped = map_settings(settings, printer)
        score = score_mapping(mapped)
        if score is None:
            continue
        decision = RouteDecision(printer=printer, mapped=mapped, score=score, auto=True)
        if best is None or decision.score > best.score:
            best = decision
        elif best is not None and decision.score == best.score:
            # Deterministic tie-break: prefer lower printer_id
            if printer.printer_id < best.printer.printer_id:
                best = decision

    if best is None:
        # Explain using the first online printer's mapping for diagnostics
        sample = map_settings(settings, candidates[0])
        hard = _hard_mismatches(sample)
        reason = hard[0].get("reason") if hard else "No printer matches the job properties."
        # Try to surface paper size specifically
        ps = PrintSettings.model_validate(settings)
        raise ValueError(
            f"No online printer supports paper size {ps.paper_size!r} "
            f"(and/or other required properties). {reason}"
        )
    return best


def route_forced(
    settings: dict,
    printer: PrinterConfig,
) -> RouteDecision:
    """Force a printer; capability gaps become flagged_settings only."""
    mapped = map_settings(settings, printer)
    score = score_mapping(mapped)
    return RouteDecision(
        printer=printer,
        mapped=mapped,
        score=score if score is not None else -1,
        auto=False,
    )
