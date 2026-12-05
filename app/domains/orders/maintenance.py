"""Cross-cutting file hygiene for the whole orders domain."""
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.orders.drafts.models import DraftItem
from app.domains.orders.orders.models import OrderItem
from app.infrastructure.storage.local import LocalFileStorage


async def sweep_orphans(session: AsyncSession, storage: LocalFileStorage, grace_seconds: int) -> int:
    """FR-11.15, AC-9.14: delete any staged or stored file with no DB record (older than the grace
    period, so a file mid-way through an upload or submit is never touched)."""
    known = {"staging": set((await session.scalars(select(DraftItem.storage_id))).all()),
             "orders": set((await session.scalars(select(OrderItem.storage_id))).all())}
    removed, now = 0, time.time()
    for area, ids in known.items():
        for sid, mtime in await storage.list_ids(area):
            if sid not in ids and now - mtime >= grace_seconds:
                await storage.delete(area, sid)
                removed += 1
    return removed
