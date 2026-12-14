"""Engine / session factory and the FastAPI session dependency.

Kept free of domain and security imports so auth can depend on it without
circular imports (security → session ← dependencies → security is safe).
"""
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine


def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_pre_ping=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped AsyncSession from app.state.sessionmaker."""
    async with request.app.state.sessionmaker() as session:
        yield session
