"""Backfill path: load OpenSearch and Redis directly from Postgres.

This is separate from the streaming path (outbox -> Kafka -> workers) on purpose: a full
reload reads the source of truth in bulk instead of replaying history. Both write with the
same document builder and the same external versions, so they can't disagree.
"""

import time
from collections.abc import Iterator
from typing import Any

from opensearchpy import helpers
from redis.typing import EncodableT, FieldT

from core import redis_keys as rk
from core.config import get_settings
from core.embeddings import Embedder, add_embeddings, embedder_for
from core.logs import get_logger
from core.pymk import PymkWeights
from core.pymk_engine import PymkEngine
from core.search.admin import ensure_hybrid_pipeline, ensure_index, set_refresh_interval
from core.search.documents import USER_DOCS_ALL, bulk_index_action, to_doc
from core.search.index import ALIAS
from core.sync_clients import make_opensearch, make_pool, make_redis

log = get_logger(__name__)
PROGRESS_EVERY = 50_000


def _stream(sql: str, itersize: int = 5000) -> Iterator[dict[str, Any]]:
    """Server-side cursor so 200K+ rows never sit in memory at once."""
    pool = make_pool(get_settings(), max_size=1)
    try:
        with pool.connection() as conn, conn.cursor(name="bootstrap") as cur:
            cur.itersize = itersize
            cur.execute(sql)
            yield from cur
    finally:
        pool.close()


EMBED_CHUNK = 2000


def _actions(embedder: Embedder | None) -> Iterator[dict[str, Any]]:
    """Bulk actions from Postgres; with S1 on, embeddings are added a chunk at a time."""
    chunk: list[dict[str, Any]] = []

    def flush() -> Iterator[dict[str, Any]]:
        if embedder is not None:
            add_embeddings(embedder, chunk)
        yield from (bulk_index_action(ALIAS, d) for d in chunk)
        chunk.clear()

    for row in _stream(USER_DOCS_ALL):
        chunk.append(to_doc(row))
        if len(chunk) >= EMBED_CHUNK:
            yield from flush()
    yield from flush()


def bootstrap_index(recreate: bool = True) -> dict[str, Any]:
    settings = get_settings()
    os = make_opensearch(settings)
    start = time.perf_counter()
    embedder = embedder_for(settings.embeddings_enabled, settings.embedding_model)
    index = ensure_index(os, recreate=recreate, embedding_dims=embedder.dims if embedder else None)
    if embedder is not None:
        ensure_hybrid_pipeline(os, *settings.hybrid_weights)
    set_refresh_interval(os, "-1")  # no refreshes during the bulk load
    ok = conflicts = 0
    try:
        for success, item in helpers.streaming_bulk(
            os, _actions(embedder), chunk_size=1000, raise_on_error=False, max_retries=3
        ):
            if success:
                ok += 1
            elif next(iter(item.values())).get("status") == 409:
                conflicts += 1  # same version already there (re-run without --recreate)
            else:
                raise RuntimeError(f"bulk index failed: {item}")
            if (ok + conflicts) % PROGRESS_EVERY == 0:
                log.info("bootstrap.index_progress", docs=ok + conflicts)
    finally:
        set_refresh_interval(os, "1s")
    os.indices.refresh(index=ALIAS)
    count = os.count(index=ALIAS)["count"]
    result = {
        "index": index,
        "indexed": ok,
        "conflicts": conflicts,
        "count": count,
        "embeddings": embedder.model_name if embedder else None,
        "seconds": round(time.perf_counter() - start, 1),
    }
    log.info("bootstrap.index_done", **result)
    return result


def bootstrap_redis(flush: bool = True) -> dict[str, Any]:
    """conn:{id}, blk:{id} (both directions merged), feat:{id}. Pipelined in batches."""
    redis = make_redis(get_settings())
    start = time.perf_counter()
    if flush:
        redis.flushdb()  # bootstrap owns the whole keyspace; caches are rebuilt on demand
    pipe = redis.pipeline(transaction=False)
    queued = 0

    def flush_pipe(force: bool = False) -> None:
        nonlocal queued
        if queued >= 5000 or (force and queued):
            pipe.execute()
            queued = 0

    # Connections arrive ordered by user_id, so each user's set is sent in one SADD.
    users_with_conns = 0
    current: int | None = None
    others: list[int] = []
    for row in _stream("SELECT user_id, other_id FROM connections ORDER BY user_id", 20_000):
        if row["user_id"] != current:
            if current is not None:
                pipe.sadd(rk.conn(current), *others)
                queued += 1
                users_with_conns += 1
                flush_pipe()
            current, others = row["user_id"], []
        others.append(row["other_id"])
    if current is not None:
        pipe.sadd(rk.conn(current), *others)
        queued += 1
        users_with_conns += 1

    blocks = 0
    for row in _stream("SELECT blocker_id, blocked_id FROM blocks"):
        pipe.sadd(rk.blk(row["blocker_id"]), row["blocked_id"])
        pipe.sadd(rk.blk(row["blocked_id"]), row["blocker_id"])
        queued += 2
        blocks += 1
        flush_pipe()

    feats = 0
    for row in _stream("SELECT id, company_id, school_id, city_id FROM users"):
        mapping: dict[FieldT, EncodableT] = {
            k: row[k] for k in ("company_id", "school_id", "city_id") if row[k] is not None
        }
        if mapping:
            pipe.hset(rk.feat(row["id"]), mapping=mapping)
            queued += 1
            feats += 1
            flush_pipe()
        if feats % PROGRESS_EVERY == 0 and feats:
            log.info("bootstrap.redis_progress", features=feats)
    flush_pipe(force=True)

    info = redis.info("memory")
    result = {
        "conn_sets": users_with_conns,
        "blocks": blocks,
        "feature_hashes": feats,
        "used_memory_human": info.get("used_memory_human"),
        "seconds": round(time.perf_counter() - start, 1),
    }
    log.info("bootstrap.redis_done", **result)
    return result


def bootstrap_pymk(handles: list[str]) -> dict[str, Any]:
    """Batch path: precompute PYMK for the given users (the demo personas). Everyone else is
    computed lazily on first read; at scale this becomes an offline job (see ADR 0005)."""
    settings = get_settings()
    pool = make_pool(settings, max_size=1)
    try:
        with pool.connection() as conn:
            rows = conn.execute(
                "SELECT id, handle FROM users WHERE handle = ANY(%(h)s) ORDER BY id", {"h": handles}
            ).fetchall()
    finally:
        pool.close()
    engine = PymkEngine(
        make_redis(settings),
        make_opensearch(settings),
        PymkWeights.from_mapping(settings.pymk_weights),
    )
    start = time.perf_counter()
    stored = {row["handle"]: engine.compute(row["id"], "batch") for row in rows}
    result = {
        "users": len(stored),
        "stored": stored,
        "seconds": round(time.perf_counter() - start, 1),
    }
    log.info("bootstrap.pymk_done", **result)
    return result
