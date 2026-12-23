"""ConfigProvider that overlays admin-managed printers from the database.

Base settings (retention, pricing, …) stay in StaticConfigProvider / seed.
Printers are never hard-coded: empty list until admin creates them (FR-8, AC-6.3).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config_schema import ConfigProvider, SystemConfig
from app.domains.administration.models import SystemConfigRow
from app.domains.printing.printer_model import Printer


class DatabasePrinterConfigProvider:
    """Wraps a base ConfigProvider and replaces .printers with DB rows."""

    def __init__(
        self,
        base: ConfigProvider,
        sessionmaker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._base = base
        self._sessionmaker = sessionmaker

    async def get(self) -> SystemConfig:
        cfg = (await self._base.get()).model_copy(deep=True)
        async with self._sessionmaker() as session:
            saved = await session.get(SystemConfigRow, 1)
            if saved:
                cfg = SystemConfig.model_validate(saved.data)
            rows = list(await session.scalars(
                select(Printer).where(Printer.enabled.is_(True)).order_by(Printer.name)
            ))
        cfg.printers = [r.to_config() for r in rows]
        return cfg
