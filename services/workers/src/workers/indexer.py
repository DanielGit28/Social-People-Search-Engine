"""Indexer: users.changed -> OpenSearch, using external versioning on users.version.

With S1 on, each micro-batch's profile texts are embedded in one call before the bulk write.

The event is only a "user X changed" signal: the current row is loaded from Postgres, so
replays and out-of-order events can at worst re-send an equal/older version, which
OpenSearch rejects with 409 (counted as already applied). This is the ONLY index writer.
"""

from typing import Any

from opensearchpy import OpenSearch, helpers
from redis import Redis

from core import feed
from core import redis_keys as rk
from core.config import Settings
from core.embeddings import Embedder, add_embeddings, embedder_for
from core.events import TOPIC_USERS
from core.logs import get_logger
from core.search.admin import ensure_hybrid_pipeline, ensure_index
from core.search.documents import USER_DOCS_BY_IDS, bulk_index_action, to_doc
from core.search.index import ALIAS
from core.sync_clients import DictPool, make_opensearch, make_pool, make_redis
from workers.runtime import Received, Runner

log = get_logger(__name__)


class Indexer:
    def __init__(
        self,
        pool: DictPool,
        os: OpenSearch,
        redis: Redis | None,
        refresh: str,
        embedder: Embedder | None = None,
    ) -> None:
        self.pool, self.os, self.redis, self.refresh = pool, os, redis, refresh
        self.embedder = embedder

    def handle(self, batch: list[Received]) -> None:
        latest: dict[int, Received] = {}
        for r in batch:
            uid = r.envelope.payload.get("user_id")
            if isinstance(uid, int):
                latest[uid] = r  # last event per user wins for logging
        if not latest:
            return
        with self.pool.connection() as conn:
            rows = conn.execute(USER_DOCS_BY_IDS, {"ids": list(latest)}).fetchall()
        docs = {row["id"]: to_doc(row) for row in rows}
        if self.embedder is not None:
            add_embeddings(self.embedder, list(docs.values()))  # one batched call
        actions = [bulk_index_action(ALIAS, d) for d in docs.values()]
        _, errors = helpers.bulk(self.os, actions, raise_on_error=False, refresh=self.refresh)
        stale = set()
        for err in errors:
            item: dict[str, Any] = next(iter(err.values()))
            if item.get("status") == 409:  # an equal or newer version is already indexed
                stale.add(int(item["_id"]))
            else:
                raise RuntimeError(f"bulk index failed: {item}")
        applied = len(docs) - len(stale)
        if applied and self.redis is not None:
            # New index generation: every cached search/typeahead result becomes unreachable.
            self.redis.incr(rk.INDEX_GEN)
        entries = []
        for uid, r in latest.items():
            doc = docs.get(uid)
            outcome = "missing" if doc is None else ("stale" if uid in stale else "applied")
            freshness = r.envelope.age_ms()
            log.info(
                "index.applied",
                user_id=uid,
                version=doc and doc["version"],
                outcome=outcome,
                freshness_ms=freshness,
                trace_id=r.envelope.trace_id,
                event_type=r.envelope.event_type,
            )
            entries.append(
                feed.feed_entry(
                    "indexed",
                    r.envelope.event_type,
                    uid,
                    r.envelope.trace_id,
                    outcome=outcome,
                    freshness_ms=freshness,
                )
            )
        if self.redis is not None:
            try:
                feed.push(self.redis, entries)
            except Exception as exc:
                log.warning("feed.push_failed", error=str(exc))


def build(settings: Settings, **runner_kwargs: Any) -> Runner:
    os = make_opensearch(settings)
    embedder = embedder_for(settings.embeddings_enabled, settings.embedding_model)
    ensure_index(os, embedding_dims=embedder.dims if embedder else None)
    if embedder is not None:
        ensure_hybrid_pipeline(os, *settings.hybrid_weights)
    indexer = Indexer(
        make_pool(settings), os, make_redis(settings), settings.index_refresh, embedder
    )
    return Runner("indexer", settings, [TOPIC_USERS], indexer.handle, **runner_kwargs)
