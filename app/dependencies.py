from collections.abc import AsyncIterator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.identity.services import IdentityService
from app.domains.orders.orders.service import OrderService
from app.domains.orders.orders.preset_service import PresetService
from app.domains.orders.drafts.service import DraftService


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


async def get_draft_service(request: Request, session: AsyncSession = Depends(get_session)) -> DraftService:
    st = request.app.state
    return DraftService(session, await st.config_provider.get(), st.storage, st.converter)


async def get_order_service(request: Request, session: AsyncSession = Depends(get_session)) -> OrderService:
    st = request.app.state
    return OrderService(session, await st.config_provider.get(), st.storage, st.lookup_limiter)


async def get_preset_service(request: Request, session: AsyncSession = Depends(get_session)) -> PresetService:
    st = request.app.state
    return PresetService(session, await st.config_provider.get())


async def get_identity_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> IdentityService:
    st = request.app.state

    return IdentityService(
        session,
        await st.config_provider.get(),
        st.settings,
    )