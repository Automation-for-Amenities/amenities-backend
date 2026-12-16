"""Select PrintExecutor + SettingsMapper for the worker host OS.

PRINT_BACKEND env / Settings:
  auto     — win32 → windows, else cups (default)
  cups     — CUPS / lp / lpr (Linux, macOS, *nix with cupsd)
  windows  — Windows spooler (win32print when installed)
  none     — no-op executor (tests / API-only hosts)

pycups is an optional dependency: install only on CUPS worker hosts
  pip install 'pycups'   # or extras: printshop[cups]

Windows: pip install pywin32  (only on the Windows print host)

FR-3, FR-12.9, NFR-3 — API process never needs these packages.
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Literal

from app.domains.printing.ports import PrintExecutor, SettingsMapper

log = logging.getLogger(__name__)

BackendName = Literal["auto", "cups", "windows", "none"]


def resolve_backend_name(explicit: str | None = None) -> BackendName:
    raw = (explicit or os.environ.get("PRINT_BACKEND") or "auto").strip().lower()
    if raw in ("auto", "cups", "windows", "none"):
        return raw  # type: ignore[return-value]
    log.warning("Unknown PRINT_BACKEND=%r; using auto", raw)
    return "auto"


def select_backend_name(explicit: str | None = None) -> str:
    """Return concrete backend id: cups | windows | none."""
    name = resolve_backend_name(explicit)
    if name == "auto":
        if sys.platform.startswith("win"):
            return "windows"
        return "cups"
    return name


def build_executor(
    *,
    backend: str | None = None,
    cups_server: str | None = None,
) -> PrintExecutor:
    """Construct the OS print executor. Never raises on missing optional deps —
    falls through to a clear NoneExecutor so the worker can log and exit cleanly.
    """
    chosen = select_backend_name(backend)
    if chosen == "cups":
        from app.infrastructure.printing.cups_backend import CupsBackend

        return CupsBackend(server=cups_server)
    if chosen == "windows":
        from app.infrastructure.printing.windows_backend import WindowsSpoolBackend

        return WindowsSpoolBackend()
    from app.infrastructure.printing.none_backend import NoneExecutor

    return NoneExecutor()


def build_mapper(*, backend: str | None = None) -> SettingsMapper:
    chosen = select_backend_name(backend)
    if chosen == "cups":
        from app.infrastructure.printing.cups_backend import CupsSettingsMapper

        return CupsSettingsMapper()
    if chosen == "windows":
        from app.infrastructure.printing.windows_backend import WindowsSettingsMapper

        return WindowsSettingsMapper()
    from app.infrastructure.printing.none_backend import NoneSettingsMapper

    return NoneSettingsMapper()


def build_inventory(*, backend: str | None = None, cups_server: str | None = None):
    """Live queue discovery for S-06 hybrid status. Safe on API hosts without printers."""
    chosen = select_backend_name(backend)
    if chosen == "cups":
        try:
            from app.infrastructure.printing.cups_backend import CupsBackend
            from app.infrastructure.printing.inventory import CupsPrinterInventory

            return CupsPrinterInventory(CupsBackend(server=cups_server))
        except Exception as exc:  # pragma: no cover
            log.warning("CUPS inventory unavailable (%s); using null inventory", exc)
    if chosen == "windows":
        try:
            from app.infrastructure.printing.windows_backend import WindowsPrinterInventory

            return WindowsPrinterInventory()
        except Exception as exc:  # pragma: no cover
            log.warning("Windows inventory unavailable (%s); using null inventory", exc)
    from app.infrastructure.printing.inventory import NullPrinterInventory

    return NullPrinterInventory()
