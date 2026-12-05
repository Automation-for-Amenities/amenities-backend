from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.orders.drafts.service import DraftService


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


async def get_draft_service(request: Request, session: Annotated[AsyncSession, Depends(get_session)]) -> DraftService:
    st = request.app.state
    return DraftService(session, await st.config_provider.get(), st.storage)
