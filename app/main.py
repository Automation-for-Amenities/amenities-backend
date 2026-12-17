import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware.request_context import request_context
from app.api.router import api_router
from app.config import Settings, get_settings
from app.core.config_schema import ConfigProvider, StaticConfigProvider
from app.core.db_config_provider import DatabasePrinterConfigProvider
from app.domains.administration.seed import seed_system_config
from app.infrastructure.background.sweeper import run_sweeper
from app.infrastructure.database.session import make_engine, make_sessionmaker
from app.infrastructure.document_processing.converter import DocumentConverter, build_converter
from app.infrastructure.storage.local import LocalFileStorage
from app.shared.exceptions import register_exception_handlers
from app.shared.rate_limit import FailureLimiter


log = logging.getLogger(__name__)


def _log_task_failure(task: asyncio.Task) -> None:
    """Done-callback: surface background-task crashes immediately instead of at shutdown (or never)."""
    if task.cancelled():
        return
    exc = task.exception()  # also marks the exception as retrieved
    if exc is not None:
        log.error("Background task %r crashed", task.get_name(), exc_info=exc)


async def _stop_task(task: asyncio.Task, timeout: float = 5.0) -> None:
    """Cancel a task and wait (bounded) for it to finish. Never raises.

    asyncio.wait neither re-raises the task's exception nor re-cancels it on timeout,
    so a task that already crashed, or one that ignores cancellation, can't break shutdown.
    """
    task.cancel()
    _, pending = await asyncio.wait({task}, timeout=timeout)
    if pending:
        log.warning("Task %r did not stop within %.1fs; abandoning it", task.get_name(), timeout)


async def _check_converter(app: FastAPI) -> None:
    """Proves LibreOffice can really convert (snap/permission problems show up here, not on a
    customer's upload). On failure conversion is switched off and customers confirm page counts."""
    conv = app.state.converter
    if not conv.available:
        return
    try:
        conv.purge_stale()
        error = await conv.self_test()
    except Exception as exc:  # a crashing check must still disable the converter
        error = f"{type(exc).__name__}: {exc}"
    if error:
        log.warning(
            "LibreOffice was found at %s but a test conversion failed: %s. Page counts for "
            "documents will be customer-confirmed. If it is a snap install, use the .deb "
            "version or keep CONVERT_TEMP_DIR inside your home folder.",
            conv.path, error,
        )
        conv.path = None
    else:
        log.info("Document converter ready: %s", conv.path)


def create_app(settings: Settings | None = None, config_provider: ConfigProvider | None = None,
               database_url: str | None = None, converter: DocumentConverter | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks: list[asyncio.Task] = []
        if settings.SWEEPER_ENABLED:
            tasks.append(asyncio.create_task(run_sweeper(app), name="sweeper"))
        tasks.append(asyncio.create_task(_check_converter(app), name="converter-check"))
        for t in tasks:
            t.add_done_callback(_log_task_failure)
        try:
            yield
        finally:
            try:
                for t in tasks:
                    await _stop_task(t)
            finally:
                await app.state.engine.dispose()

    app = FastAPI(title=settings.APP_NAME, version=settings.APP_VERSION, debug=settings.DEBUG, lifespan=lifespan)
    engine = make_engine(database_url or settings.DATABASE_URL)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.storage = LocalFileStorage(settings.UPLOAD_PATH)
    app.state.converter = converter or build_converter(settings)
    base_cfg = config_provider or StaticConfigProvider(seed_system_config(settings))
    # Printers come from DB (admin CRUD), not hard-coded SystemConfig defaults.
    app.state.config_provider = DatabasePrinterConfigProvider(base_cfg, app.state.sessionmaker)
    app.state.lookup_limiter = (FailureLimiter(settings.LOOKUP_FAIL_LIMIT, settings.LOOKUP_FAIL_WINDOW_SECONDS)
                                if settings.LOOKUP_FAIL_LIMIT > 0 else None)
    # Last-added middleware is outermost: CORS wraps request_context, so CORS headers
    # land on every response, including errors.
    app.middleware("http")(request_context)
    app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type", "X-Draft-Token", "Idempotency-Key", "X-Request-ID"],
                       expose_headers=["X-Request-ID", "Retry-After"])
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app