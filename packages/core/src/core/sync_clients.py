"""Synchronous clients for workers and seed jobs (the API uses core.clients, async)."""

from opensearchpy import OpenSearch
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool
from redis import Redis

from core.config import Settings

DictPool = ConnectionPool[Connection[DictRow]]


def pg_url(settings: Settings) -> str:
    return settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def make_pool(settings: Settings, max_size: int = 4) -> DictPool:
    return ConnectionPool(
        pg_url(settings),
        connection_class=Connection[DictRow],
        min_size=1,
        max_size=max_size,
        kwargs={"row_factory": dict_row},
        open=True,
    )


def make_redis(settings: Settings) -> Redis:
    return Redis.from_url(settings.redis_url)


def make_opensearch(settings: Settings) -> OpenSearch:
    return OpenSearch(hosts=[settings.opensearch_url], timeout=30)
