"""Request dependencies: viewer identity, unit of work, Redis, PYMK engine, signals producer."""

from typing import Annotated

from confluent_kafka import Producer
from fastapi import Depends, Header, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core import sync_clients
from core.config import Settings
from core.embeddings import FastEmbedder, get_embedder
from core.errors import Unauthorized
from core.pymk import PymkWeights
from core.pymk_engine import PymkEngine
from core.uow import UnitOfWork


def optional_viewer(
    x_viewer_id: Annotated[int | None, Header(description="Demo identity ('view as')")] = None,
) -> int | None:
    return x_viewer_id


def require_viewer(viewer: Annotated[int | None, Depends(optional_viewer)]) -> int:
    if viewer is None:
        raise Unauthorized("send the X-Viewer-Id header (demo identity)")
    return viewer


def sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.sessionmaker


def uow(sm: Annotated[async_sessionmaker[AsyncSession], Depends(sessionmaker)]) -> UnitOfWork:
    return UnitOfWork(sm)


def redis(request: Request) -> Redis:
    return request.app.state.clients.redis


def pymk_engine(request: Request) -> PymkEngine:
    """Created on first use. The engine is synchronous (shared with the graph-worker), so it
    gets its own sync clients and the route runs it in a worker thread."""
    state = request.app.state
    if getattr(state, "pymk", None) is None:
        settings: Settings = state.settings
        state.pymk = PymkEngine(
            sync_clients.make_redis(settings),
            sync_clients.make_opensearch(settings),
            PymkWeights.from_mapping(settings.pymk_weights),
        )
    engine: PymkEngine = state.pymk
    return engine


def embedder(request: Request) -> FastEmbedder | None:
    """The query embedder for `mode=hybrid`, or None when S1 is off. The model loads once per
    process (lifespan warms it in the background, so the first hybrid search isn't slow)."""
    settings: Settings = request.app.state.settings
    if not settings.embeddings_enabled:
        return None
    return get_embedder(settings.embedding_model)


def signals_producer(request: Request) -> Producer:
    """Fire-and-forget Kafka producer for search.events (created on first use). Losing a
    click on a broker hiccup is acceptable, so no idempotence and acks=1."""
    state = request.app.state
    if getattr(state, "producer", None) is None:
        state.producer = Producer(
            {
                "bootstrap.servers": state.settings.kafka_bootstrap,
                "acks": 1,
                "linger.ms": 20,
                "message.timeout.ms": 5000,
            }
        )
    producer: Producer = state.producer
    return producer


Viewer = Annotated[int, Depends(require_viewer)]
OptionalViewer = Annotated[int | None, Depends(optional_viewer)]
UoW = Annotated[UnitOfWork, Depends(uow)]
RedisDep = Annotated[Redis, Depends(redis)]
PymkDep = Annotated[PymkEngine, Depends(pymk_engine)]
ProducerDep = Annotated[Producer, Depends(signals_producer)]
