"""Local file storage. Files live under random hex ids, in a staging area (drafts) or an orders
area; nothing is exposed statically, so there are no predictable URLs or listings (NFR-3, AC-7.2).
Deletion is a real unlink (FR-5)."""
import asyncio
import os
import re
from pathlib import Path

_ID = re.compile(r"^[0-9a-f]{32}$")


class LocalFileStorage:
    AREAS = ("staging", "orders")

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        for area in self.AREAS:
            (self.root / area).mkdir(parents=True, exist_ok=True, mode=0o700)

    def _path(self, area: str, storage_id: str) -> Path:
        if area not in self.AREAS or not _ID.match(storage_id):
            raise ValueError("invalid storage reference")
        return self.root / area / storage_id

    def path(self, storage_id: str) -> Path:
        """Filesystem path of a stored order file. Internal use only; never exposed to clients."""
        return self._path("orders", storage_id)

    def staging_path(self, storage_id: str) -> Path:
        """Filesystem path of a staged draft file. Internal use only."""
        return self._path("staging", storage_id)

    async def save_staged(self, storage_id: str, data: bytes) -> None:
        def _write() -> None:
            final = self._path("staging", storage_id)
            tmp = final.with_suffix(".tmp")
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, final)
        await asyncio.to_thread(_write)

    async def promote(self, storage_id: str) -> None:
        await asyncio.to_thread(os.replace, self._path("staging", storage_id), self._path("orders", storage_id))

    async def demote(self, storage_id: str) -> None:
        await asyncio.to_thread(os.replace, self._path("orders", storage_id), self._path("staging", storage_id))

    async def delete(self, area: str, storage_id: str) -> None:
        def _rm() -> None:
            try:
                self._path(area, storage_id).unlink()
            except FileNotFoundError:
                pass
        await asyncio.to_thread(_rm)

    async def list_ids(self, area: str) -> list[tuple[str, float]]:
        def _ls() -> list[tuple[str, float]]:
            return [(p.name, p.stat().st_mtime) for p in (self.root / area).iterdir()
                    if p.is_file() and _ID.match(p.name)]
        return await asyncio.to_thread(_ls)
