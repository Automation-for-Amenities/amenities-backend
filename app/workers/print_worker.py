"""Composition root for the Print Worker process.

Wires infrastructure adapters into the port-driven runtime.
Does not import FastAPI, routers, or PrintingService.

Deploy: run on the machine that has the printers and the same disk (or mount)
as UPLOAD_PATH. API may run on any host; both share PostgreSQL only.

  python -m app.workers.print_worker

Env:
  PRINT_BACKEND=auto|cups|windows|none   (default auto)
  CUPS_SERVER=...                        (optional, cups only)
  PRINT_WORKER_POLL_SECONDS, PRINT_WORKER_MAX_ATTEMPTS,
  PRINT_WORKER_COMPLETE_ON_SUBMIT

Optional packages (worker host only):
  cups worker:  pip install pycups
  windows:      pip install pywin32

FR-3, FR-12.9, AC-9.8 — API enqueues; this process claims + submits.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys

from app.config import Settings, get_settings
from app.core.config_schema import StaticConfigProvider
from app.core.db_config_provider import DatabasePrinterConfigProvider
from app.domains.administration.seed import seed_system_config
from app.infrastructure.database.session import make_engine, make_sessionmaker
from app.infrastructure.document_processing.converter import build_converter
from app.infrastructure.printing.document_preparer import LocalDocumentPreparer
from app.infrastructure.printing.factory import build_executor, build_mapper, select_backend_name
from app.infrastructure.printing.job_store import SqlAlchemyPrintJobStore
from app.infrastructure.storage.local import LocalFileStorage
from app.workers.runtime import PrintWorkerRuntime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [print-worker] %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("print_worker")


def _build_runtime(settings: Settings) -> tuple[PrintWorkerRuntime, object]:
    """Assemble worker dependencies. Returns (runtime, engine) for disposal."""
    engine = make_engine(settings.DATABASE_URL)
    sessionmaker = make_sessionmaker(engine)
    storage = LocalFileStorage(settings.UPLOAD_PATH)
    converter = build_converter(settings)
    base_provider = StaticConfigProvider(seed_system_config(settings))
    config_provider = DatabasePrinterConfigProvider(base_provider, sessionmaker)

    backend = os.environ.get("PRINT_BACKEND") or getattr(settings, "PRINT_BACKEND", "auto")
    cups_server = os.environ.get("CUPS_SERVER") or settings.CUPS_SERVER or None
    chosen = select_backend_name(backend)
    log.info("print backend selected: %s (PRINT_BACKEND=%s)", chosen, backend)

    executor = build_executor(backend=backend, cups_server=cups_server)
    mapper = build_mapper(backend=backend)
    store = SqlAlchemyPrintJobStore(sessionmaker, config_provider)
    preparer = LocalDocumentPreparer(storage, converter)

    poll = float(os.environ.get("PRINT_WORKER_POLL_SECONDS", settings.PRINT_WORKER_POLL_SECONDS))
    max_attempts = int(os.environ.get("PRINT_WORKER_MAX_ATTEMPTS", settings.PRINT_WORKER_MAX_ATTEMPTS))
    env_cos = os.environ.get("PRINT_WORKER_COMPLETE_ON_SUBMIT")
    if env_cos is not None:
        complete_on_submit = env_cos not in ("0", "false", "False")
    else:
        complete_on_submit = bool(settings.PRINT_WORKER_COMPLETE_ON_SUBMIT)

    runtime = PrintWorkerRuntime(
        store=store,
        executor=executor,
        preparer=preparer,
        mapper=mapper,
        poll_interval_seconds=poll,
        max_attempts=max_attempts,
        complete_on_submit=complete_on_submit,
    )
    return runtime, engine


async def _amain() -> None:
    settings = get_settings()
    runtime, engine = _build_runtime(settings)

    loop = asyncio.get_running_loop()

    def _stop() -> None:
        log.info("shutdown signal received")
        runtime.request_stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:  # pragma: no cover
            signal.signal(sig, lambda *_: _stop())

    n = await runtime.store.reclaim_stale(stale_after_seconds=300)
    if n:
        log.warning("reclaimed %d stale submitting job(s)", n)

    try:
        await runtime.run_forever()
    finally:
        await engine.dispose()


def main() -> None:
    if sys.platform == "win32":
        # psycopg async mode can't run on Windows' default ProactorEventLoop
        if sys.version_info >= (3, 12):
            asyncio.run(_amain(), loop_factory=asyncio.SelectorEventLoop)
            return
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
