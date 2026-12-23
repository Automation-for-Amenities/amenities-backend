"""CUPS-backed live printer inventory (PrinterInventory port).

Config remains the catalog; this only reports queue presence + coarse state.
Failures return an empty list so the API can fall back to config status (NFR-3).
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.domains.printing.ports import LiveQueue

if TYPE_CHECKING:
    from app.infrastructure.printing.cups_backend import CupsBackend

log = logging.getLogger(__name__)


class CupsPrinterInventory:
    """PrinterInventory using CupsBackend.list_live_queues()."""

    def __init__(self, backend: CupsBackend | None = None) -> None:
        if backend is None:
            from app.infrastructure.printing.cups_backend import CupsBackend

            backend = CupsBackend()
        self._backend = backend

    def list_live(self) -> list[LiveQueue]:
        try:
            raw = self._backend.list_live_queues()
        except Exception as exc:  # pragma: no cover
            log.warning("CUPS inventory failed: %s", exc)
            return []
        out: list[LiveQueue] = []
        for row in raw or []:
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            state = str(row.get("state") or "unknown").lower()
            if state not in {"online", "offline", "error", "unknown"}:
                state = "unknown"
            out.append(LiveQueue(name=name, state=state))
        return out


class NullPrinterInventory:
    """No live data — service always uses config status."""

    def list_live(self) -> list[LiveQueue]:
        return []
