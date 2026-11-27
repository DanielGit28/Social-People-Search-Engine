"""Factories for infrastructure clients plus lightweight health checks."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from confluent_kafka.admin import AdminClient
from opensearchpy import AsyncOpenSearch
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from core.config import Settings


def make_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(settings.database_url, pool_size=10, pool_pre_ping=True)


def make_redis(settings: Settings) -> Redis:
    return Redis.from_url(settings.redis_url, decode_responses=False)


def make_opensearch(settings: Settings) -> AsyncOpenSearch:
    return AsyncOpenSearch(hosts=[settings.opensearch_url], timeout=5)


def make_kafka_admin(settings: Settings) -> AdminClient:
    return AdminClient({"bootstrap.servers": settings.kafka_bootstrap})


HealthCheck = Callable[[], Awaitable[None]]


@dataclass
class Clients:
    engine: AsyncEngine
    redis: Redis
    opensearch: AsyncOpenSearch
    kafka_admin: AdminClient

    @classmethod
    def from_settings(cls, settings: Settings) -> "Clients":
        return cls(
            engine=make_engine(settings),
            redis=make_redis(settings),
            opensearch=make_opensearch(settings),
            kafka_admin=make_kafka_admin(settings),
        )

    async def close(self) -> None:
        await self.engine.dispose()
        await self.redis.aclose()
        await self.opensearch.close()

    def health_checks(self, timeout_s: float) -> dict[str, HealthCheck]:
        async def postgres() -> None:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        async def redis() -> None:
            await self.redis.ping()

        async def opensearch() -> None:
            health = await self.opensearch.cluster.health()
            if health["status"] == "red":
                raise RuntimeError("cluster status red")

        async def kafka() -> None:
            # confluent-kafka is synchronous; keep it off the event loop.
            await asyncio.to_thread(self.kafka_admin.list_topics, timeout=timeout_s)

        return {"postgres": postgres, "redis": redis, "opensearch": opensearch, "kafka": kafka}


async def run_checks(checks: dict[str, HealthCheck], timeout_s: float) -> dict[str, str]:
    """Run all checks concurrently; return {name: "ok" | "error: ..."}."""

    async def one(check: HealthCheck) -> str:
        try:
            await asyncio.wait_for(check(), timeout=timeout_s)
        except Exception as exc:
            return f"error: {type(exc).__name__}: {exc}"[:200]
        return "ok"

    names = list(checks)
    results = await asyncio.gather(*(one(checks[n]) for n in names))
    return dict(zip(names, results, strict=True))
