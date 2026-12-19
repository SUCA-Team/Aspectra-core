from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from sqlalchemy import select

from app.batch.monitor import ModelMonitor, load_baseline
from app.batch.runner import BatchRunner
from app.batch.worker import BatchWorker
from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.errors import register_error_handlers, use_error_schema_in_openapi
from app.core.latency import latency_recorder
from app.core.predictor import STUB, get_registry
from app.models import ModelVersion
from app.models.enums import ModelStatus
from app.routers import (
    admin_audit,
    admin_orders,
    admin_products,
    admin_runs,
    admin_users,
    analyze,
    auth,
    catalog,
    dashboard,
    health,
    reviews,
    shopping,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    worker = None
    if settings.batch_worker_enabled:
        # Serve the active model version; load it (and the VnCoreNLP JVM) before serving
        # (report 5.3.6). No active version yet (fresh database): the stand-in.
        registry = get_registry()
        async with get_sessionmaker()() as db:
            active = await db.scalar(
                select(ModelVersion.artifact_path).where(ModelVersion.status == ModelStatus.ACTIVE)
            )
        registry.activate(active or STUB)
        await anyio.to_thread.run_sync(registry.active)
        runner = BatchRunner(
            get_sessionmaker(),
            registry,
            settings,
            ModelMonitor(settings, load_baseline(settings.monitoring_baseline_file)),
            latency_recorder,
        )
        worker = BatchWorker(get_engine(), get_sessionmaker(), runner, settings)
        await worker.start()
        app.state.batch_worker = worker
    yield
    if worker is not None:
        await worker.stop()
    await get_engine().dispose()


def create_app() -> FastAPI:
    prefix = get_settings().api_prefix
    app = FastAPI(
        title="Aspectra API",
        version="0.1.0",
        openapi_url=f"{prefix}/openapi.json",
        docs_url=f"{prefix}/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(health.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(admin_users.router, prefix=prefix)
    app.include_router(admin_audit.router, prefix=prefix)
    app.include_router(dashboard.router, prefix=prefix)
    app.include_router(catalog.router, prefix=prefix)
    app.include_router(shopping.router, prefix=prefix)
    app.include_router(admin_orders.router, prefix=prefix)
    app.include_router(admin_products.router, prefix=prefix)
    app.include_router(reviews.router, prefix=prefix)
    app.include_router(analyze.router, prefix=prefix)
    app.include_router(admin_runs.router, prefix=prefix)
    use_error_schema_in_openapi(app)
    return app


app = create_app()
