import asyncio
import logging

from fastapi import FastAPI

from app.domains.orders.drafts.service import DraftService
from app.domains.orders.maintenance import sweep_orphans
from app.domains.orders.orders.service import OrderService

log = logging.getLogger(__name__)


async def run_sweeper(app: FastAPI) -> None:
    """Hard-deletes expired drafts and orphaned files (FR-11.12, FR-11.15, AC-9.9, AC-9.14)."""
    st = app.state
    while True:
        try:
            async with st.sessionmaker() as session:
                cfg = await st.config_provider.get()
                await OrderService(
                    session, cfg, st.storage
                ).expire_due_orders()  # FR-5, AC-4.2
                svc = DraftService(session, cfg, st.storage)
                await svc.purge_expired()
                await sweep_orphans(
                    session, st.storage, st.settings.ORPHAN_GRACE_SECONDS
                )
        except Exception:
            log.exception("sweeper run failed")
        await asyncio.sleep(st.settings.SWEEPER_INTERVAL_SECONDS)
