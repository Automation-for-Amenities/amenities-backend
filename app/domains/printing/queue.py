"""Print-queue adapter: map Print Settings to printer capabilities and submit jobs.

v1 uses a local spool directory (offline / LAN). A CUPS or vendor driver can replace
LocalSpoolQueue without changing the service layer (FR-3, FR-12.9, AC-9.8, NFR-3).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config_schema import PrinterConfig
from app.shared.print_settings import PrintSettings
from app.shared.utils import utcnow


# Settings keys that map 1:1 onto typical print-queue options.
_SETTING_KEYS = (
    "paper_size",
    "colour_mode",
    "sides",
    "copies",
    "orientation",
    "page_range",
    "pages_per_sheet",
    "finishing",
)


@dataclass(frozen=True)
class MappedJob:
    applied_settings: list[str]
    flagged_settings: list[dict]
    ticket: dict


def map_settings(settings: dict, printer: PrinterConfig) -> MappedJob:
    """Split Print Settings into those the printer can apply and those staff must handle."""
    ps = PrintSettings.model_validate(settings)
    values = ps.model_dump(mode="json")
    caps = printer.capabilities
    applied: list[str] = []
    flagged: list[dict] = []

    if values["paper_size"] in caps.paper_sizes:
        applied.append("paper_size")
    else:
        flagged.append({"setting": "paper_size", "value": values["paper_size"],
                        "reason": "Printer does not support this paper size."})

    if values["colour_mode"] == "colour" and not caps.colour:
        flagged.append({"setting": "colour_mode", "value": "colour",
                        "reason": "Printer is monochrome only."})
    else:
        applied.append("colour_mode")

    duplex = values["sides"] != "single"
    if duplex and not caps.duplex:
        flagged.append({"setting": "sides", "value": values["sides"],
                        "reason": "Printer does not support duplex."})
    else:
        applied.append("sides")

    applied.append("copies")
    applied.append("orientation")
    applied.append("page_range")
    applied.append("pages_per_sheet")

    if values["finishing"] != "none" and values["finishing"] == "staple" and not caps.staple:
        flagged.append({"setting": "finishing", "value": values["finishing"],
                        "reason": "Printer cannot staple automatically."})
    elif values["finishing"] != "none" and values["finishing"] not in ("none", "staple"):
        flagged.append({"setting": "finishing", "value": values["finishing"],
                        "reason": "Finishing option is not available on this printer."})
    else:
        applied.append("finishing")

    ticket = {
        "settings": {k: values[k] for k in _SETTING_KEYS if k in applied},
        "flagged": flagged,
        "printer_id": printer.printer_id,
    }
    return MappedJob(applied_settings=applied, flagged_settings=flagged, ticket=ticket)


class PrintQueuePort(Protocol):
    async def submit(
        self,
        *,
        job_id: str,
        order_id: str,
        item_id: str,
        storage_path: Path | None,
        original_filename: str,
        mapped: MappedJob,
    ) -> str:
        """Submit one file to the queue. Returns queue-side reference / status token."""
        ...


class LocalSpoolQueue:
    """Offline spool: write a JSON job ticket next to an optional file symlink/copy path.

    Does not require internet or an external print server (NFR / AC-8.3).
    """

    def __init__(self, spool_dir: Path) -> None:
        self.spool_dir = spool_dir
        self.spool_dir.mkdir(parents=True, exist_ok=True)

    async def submit(
        self,
        *,
        job_id: str,
        order_id: str,
        item_id: str,
        storage_path: Path | None,
        original_filename: str,
        mapped: MappedJob,
    ) -> str:
        payload = {
            "job_id": job_id,
            "order_id": order_id,
            "item_id": item_id,
            "original_filename": original_filename,
            "storage_path": str(storage_path) if storage_path else None,
            "submitted_at": utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            **mapped.ticket,
        }
        path = self.spool_dir / f"{job_id}.json"
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return "queued"
