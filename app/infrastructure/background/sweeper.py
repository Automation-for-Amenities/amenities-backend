import asyncio
import logging

from fastapi import FastAPI

from app.domains.orders.drafts.service import DraftService

log = logging.getLogger(__name__)


async def run_sweeper(app: FastAPI) -> None:
    """Hard-deletes expired drafts and orphaned files (FR-11.12, FR-11.15, AC-9.9, AC-9.14)."""
    st = app.state
    while True:
        try:
            async with st.sessionmaker() as session:
                svc = DraftService(session, await st.config_provider.get(), st.storage)
                await svc.purge_expired()
                await svc.sweep_orphans(st.settings.ORPHAN_GRACE_SECONDS)
        except Exception:
            log.exception("sweeper run failed")
        await asyncio.sleep(st.settings.SWEEPER_INTERVAL_SECONDS)
