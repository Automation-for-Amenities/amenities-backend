"""Prepare a printable file path from local storage (+ optional LibreOffice convert).

Implements ports.DocumentPreparer. Worker-only; API never imports this.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path

from app.infrastructure.document_processing.converter import DocumentConverter
from app.infrastructure.storage.local import LocalFileStorage

log = logging.getLogger(__name__)


class LocalDocumentPreparer:
    def __init__(
        self,
        storage: LocalFileStorage,
        converter: DocumentConverter | None = None,
    ) -> None:
        self.storage = storage
        self.converter = converter

    async def prepare(self, *, storage_id: str, detected_type: str) -> Path:
        src = self.storage.path(storage_id)
        if not src.is_file():
            raise FileNotFoundError(f"storage file missing: {storage_id}")

        detected = (detected_type or "").lower().lstrip(".")
        if detected == "pdf" or src.suffix.lower() == ".pdf":
            return src

        if self.converter is None or not self.converter.available:
            log.warning("no converter; submitting original %s (%s)", src, detected)
            return src

        data = await asyncio.to_thread(src.read_bytes)
        pdf_bytes = await self.converter.to_pdf(data, detected or "bin")
        tmp = Path(tempfile.mkstemp(prefix="printshop_job_", suffix=".pdf")[1])
        await asyncio.to_thread(tmp.write_bytes, pdf_bytes)
        return tmp

    def cleanup(self, path: Path, *, storage_id: str) -> None:
        try:
            if storage_id not in str(path) and path.name.startswith("printshop_job_"):
                path.unlink(missing_ok=True)
        except Exception as exc:
            log.warning("failed to cleanup %s: %s", path, exc)
