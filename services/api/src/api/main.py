"""FastAPI application factory."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import async_sessionmaker

from api import problems
from api.middleware import TraceMiddleware
from api.ratelimit import RateLimitMiddleware
from api.routes import meta, pymk, search, signals, users, writes
from core.clients import Clients, run_checks
from core.config import Settings, get_settings
from core.embeddings import get_embedder
from core.logs import configure_logging, get_logger

log = get_logger(__name__)


async def _close_lazy(app: FastAPI) -> None:
    """Clients created on first use by api.deps (PYMK engine, signals producer)."""
    producer = getattr(app.state, "producer", None)
    if producer is not None:
        await asyncio.to_thread(producer.flush, 3)
    engine = getattr(app.state, "pymk", None)
    if engine is not None:
        engine.redis.close()
        engine.os.close()


async def _warm_embedder(model: str) -> None:
    try:
        await asyncio.to_thread(get_embedder(model).warm_up)
    except Exception as exc:
        log.warning("embeddings.warmup_failed", model=model, error=str(exc))


def create_app(settings: Settings | None = None, clients: Clients | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.clients = clients or Clients.from_settings(settings)
        app.state.sessionmaker = async_sessionmaker(
            app.state.clients.engine, expire_on_commit=False
        )
        if settings.embeddings_enabled and settings.env != "test":
            # Load the embedding model off the request path; a failure only disables hybrid.
            app.state.warmup = asyncio.create_task(_warm_embedder(settings.embedding_model))
        log.info("api.started", env=settings.env)
        yield
        await _close_lazy(app)
        await app.state.clients.close()
        log.info("api.stopped")

    app = FastAPI(title="People Search API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    # Starlette runs the last-added middleware first: trace wraps everything, incl. 429s.
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(TraceMiddleware)
    problems.install(app)
    app.include_router(search.router)
    app.include_router(users.router)
    app.include_router(writes.router)
    app.include_router(pymk.router)
    app.include_router(signals.router)
    app.include_router(meta.router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        """Liveness: the process is up and serving."""
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    async def ready(request: Request) -> JSONResponse:
        """Readiness: every dependency answers."""
        timeout = settings.readiness_timeout_s
        checks = request.app.state.clients.health_checks(timeout)
        results = await run_checks(checks, timeout)
        ok = all(v == "ok" for v in results.values())
        if not ok:
            log.warning("ready.failed", checks=results)
        return JSONResponse(
            {"status": "ok" if ok else "degraded", "checks": results},
            status_code=200 if ok else 503,
        )

    return app


def build() -> FastAPI:
    """Uvicorn entrypoint (`--factory api.main:build`)."""
    settings = get_settings()
    json = None if settings.log_format == "auto" else settings.log_format == "json"
    configure_logging(settings.service_name, settings.env, settings.log_level, json=json)
    return create_app(settings)
