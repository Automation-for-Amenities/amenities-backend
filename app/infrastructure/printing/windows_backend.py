"""Windows spooler adapter (PrintExecutor + SettingsMapper + inventory).

Optional dependency: pywin32 (win32print). Only required on the Windows
print-host worker — not on the API process (NFR-3, independent deploy).

Implementation is intentionally thin until a Windows print host is wired:
submit raises a clear error if win32print is not installed.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.domains.printing.ports import LiveQueue, SubmitResult

log = logging.getLogger(__name__)

try:
    import win32print  # type: ignore

    _HAS_WIN32 = True
except ImportError:  # pragma: no cover
    win32print = None  # type: ignore
    _HAS_WIN32 = False


def settings_to_windows_options(settings: dict[str, Any]) -> dict[str, str]:
    """Map domain Print Settings to a flat option dict for logging / future DEVMODE.

    Windows GDI/DEVMODE mapping is richer than string options; for v1 we pass
    through a normalised dict and let the spool call use defaults where needed.
    """
    opts: dict[str, str] = {}
    copies = settings.get("copies")
    if copies is not None:
        opts["copies"] = str(int(copies))
    colour = settings.get("colour_mode")
    if colour == "bw":
        opts["color"] = "monochrome"
    elif colour == "colour":
        opts["color"] = "color"
    sides = settings.get("sides")
    if sides == "single":
        opts["duplex"] = "simplex"
    elif sides in ("double_long_edge", "double_short_edge"):
        opts["duplex"] = "vertical" if sides == "double_long_edge" else "horizontal"
    paper = settings.get("paper_size")
    if paper:
        opts["paper"] = str(paper).upper()
    orientation = settings.get("orientation")
    if orientation:
        opts["orientation"] = str(orientation)
    return opts


class WindowsSettingsMapper:
    def to_options(self, settings: dict[str, Any]) -> dict[str, str]:
        return settings_to_windows_options(settings)


class WindowsSpoolBackend:
    """PrintExecutor via win32print when available."""

    def __init__(self) -> None:
        if _HAS_WIN32:
            log.info("win32print available")
        else:
            log.warning("win32print not installed; Windows submit will fail until pywin32 is added")

    @property
    def backend_name(self) -> str:
        return "winspool" if _HAS_WIN32 else "windows-missing"

    def submit(
        self,
        *,
        queue: str,
        file_path: Path,
        title: str,
        options: dict[str, str],
        copies: int = 1,
    ) -> SubmitResult:
        if not _HAS_WIN32:
            raise RuntimeError(
                "Windows print backend requires pywin32 (win32print). "
                "Install on the print-host worker only: pip install pywin32"
            )
        # Minimal ShellExecute-style print: open file with the default verb for
        # the printer is driver-specific. Prefer StartDocPrinter for raw/PDF
        # when a known datatype is available; for v1 use raw file bytes to the
        # named printer when the driver accepts RAW.
        printer_name = queue
        path = str(file_path.resolve())
        try:
            hprinter = win32print.OpenPrinter(printer_name)  # type: ignore[union-attr]
        except Exception as exc:
            raise RuntimeError(f"OpenPrinter({printer_name!r}) failed: {exc}") from exc
        try:
            job_info = {
                "pDocName": title[:64] or "PrintShop",
                "pDatatype": "RAW",
                "pOutputFile": None,
            }
            job_id = win32print.StartDocPrinter(hprinter, 1, (job_info["pDocName"], None, job_info["pDatatype"]))  # type: ignore[union-attr]
            try:
                win32print.StartPagePrinter(hprinter)  # type: ignore[union-attr]
                data = Path(path).read_bytes()
                for _ in range(max(1, copies)):
                    win32print.WritePrinter(hprinter, data)  # type: ignore[union-attr]
                win32print.EndPagePrinter(hprinter)  # type: ignore[union-attr]
            finally:
                win32print.EndDocPrinter(hprinter)  # type: ignore[union-attr]
        finally:
            win32print.ClosePrinter(hprinter)  # type: ignore[union-attr]
        return SubmitResult(backend=self.backend_name, job_ref=str(job_id), queue=printer_name)

    def job_state(self, job_ref: str) -> str | None:
        # Coarse: Windows job status polling can be added later; complete-on-submit is default.
        return None


class WindowsPrinterInventory:
    """Enumerate local printers for S-06 hybrid status on a Windows API/worker host."""

    def list_live(self) -> list[LiveQueue]:
        if not _HAS_WIN32:
            return []
        out: list[LiveQueue] = []
        try:
            flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS  # type: ignore[union-attr]
            for entry in win32print.EnumPrinters(flags):  # type: ignore[union-attr]
                # entry: (flags, description, name, comment) depending on level
                name = ""
                if isinstance(entry, (tuple, list)) and len(entry) >= 3:
                    name = str(entry[2] or entry[1] or "")
                if not name:
                    continue
                out.append(LiveQueue(name=name, state="online"))
        except Exception as exc:  # pragma: no cover
            log.warning("EnumPrinters failed: %s", exc)
            return []
        return out
