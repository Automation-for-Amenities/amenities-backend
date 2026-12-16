"""Ports (interfaces) for the print-execution boundary.

Domain and API depend on these abstractions only.
Infrastructure and the worker process provide the implementations.

Keeps FastAPI free of CUPS / claim-loop concerns (FR-3, FR-12.9, NFR-3).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

# --- DTOs crossing the boundary (no SQLAlchemy / CUPS types) ---


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    order_id: UUID
    order_item_id: UUID
    printer_id: str
    attempt_count: int
    applied_settings: list[str]
    flagged_settings: list[dict]


@dataclass(frozen=True)
class ItemPrintContext:
    """Everything the worker needs from an order item to print one file."""
    order_item_id: UUID
    storage_id: str
    original_filename: str
    detected_type: str
    settings: dict[str, Any]
    already_printed: bool


@dataclass(frozen=True)
class PrinterTarget:
    printer_id: str
    name: str
    status: str
    queue_name: str
    capabilities: dict[str, Any]


@dataclass(frozen=True)
class SubmitResult:
    backend: str
    job_ref: str  # CUPS job id or CLI token
    queue: str


# --- Ports ---


class PrintExecutor(Protocol):
    """Submit a printable file to a physical/virtual queue (CUPS, spool, …)."""

    @property
    def backend_name(self) -> str: ...

    def submit(
        self,
        *,
        queue: str,
        file_path: Path,
        title: str,
        options: dict[str, str],
        copies: int = 1,
    ) -> SubmitResult: ...

    def job_state(self, job_ref: str) -> str | None:
        """Optional coarse state: completed | processing | pending | cancelled | unknown."""
        ...


class PrintJobStore(Protocol):
    """Persistence for the print-queue state machine (claim / progress / fail)."""

    async def claim_next(self) -> ClaimedJob | None: ...

    async def load_item(self, order_item_id: UUID) -> ItemPrintContext | None: ...

    async def resolve_printer(self, printer_id: str) -> PrinterTarget | None: ...

    async def mark_submitted(self, job_id: UUID, *, job_ref: str, backend: str, queue: str) -> None: ...

    async def mark_completed(self, job_id: UUID, *, order_item_id: UUID, job_ref: str | None) -> None: ...

    async def mark_failed(self, job_id: UUID, message: str) -> None: ...

    async def requeue(self, job_id: UUID, message: str) -> None: ...

    async def reclaim_stale(self, *, stale_after_seconds: int = 300) -> int: ...


class DocumentPreparer(Protocol):
    """Turn a stored order file into a path the executor can print."""

    async def prepare(self, *, storage_id: str, detected_type: str) -> Path: ...

    def cleanup(self, path: Path, *, storage_id: str) -> None: ...


class SettingsMapper(Protocol):
    """Map domain Print Settings → executor option dict (CUPS IPP keys, etc.)."""

    def to_options(self, settings: dict[str, Any]) -> dict[str, str]: ...


@dataclass(frozen=True)
class LiveQueue:
    """One CUPS (or equivalent) queue observed at query time."""
    name: str
    state: str  # online | offline | error | unknown


class PrinterInventory(Protocol):
    """Live printer/queue discovery. Config remains the catalog + capabilities.

    Implementations must be fast and failure-tolerant (return [] / raise nothing
    that aborts the request without a fallback path in the service).
    """

    def list_live(self) -> list[LiveQueue]:
        """Snapshot of queues currently known to the print subsystem."""
        ...
