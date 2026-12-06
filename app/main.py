import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.middleware.request_context import request_context
from app.api.router import api_router
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.core.config_schema import ConfigProvider, StaticConfigProvider
from app.domains.administration.seed import seed_system_config
from app.infrastructure.background.sweeper import run_sweeper
from app.infrastructure.database.session import make_engine, make_sessionmaker
from app.infrastructure.storage.local import LocalFileStorage
from app.shared.exceptions import register_exception_handlers
from app.shared.rate_limit import FailureLimiter


def create_app(settings: Settings | None = None, config_provider: ConfigProvider | None = None,
               database_url: str | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(run_sweeper(app)) if settings.SWEEPER_ENABLED else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await app.state.engine.dispose()

    app = FastAPI(title=settings.APP_NAME, version=settings.APP_VERSION, debug=settings.DEBUG, lifespan=lifespan)
    engine = make_engine(database_url or settings.DATABASE_URL)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.storage = LocalFileStorage(settings.UPLOAD_PATH)
    app.state.config_provider = config_provider or StaticConfigProvider(seed_system_config(settings))
    app.state.lookup_limiter = (FailureLimiter(settings.LOOKUP_FAIL_LIMIT, settings.LOOKUP_FAIL_WINDOW_SECONDS)
                                if settings.LOOKUP_FAIL_LIMIT > 0 else None)
    app.middleware("http")(request_context)
    app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type", "X-Draft-Token", "Idempotency-Key", "X-Request-ID"],
                       expose_headers=["X-Request-ID", "Retry-After"])
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app


