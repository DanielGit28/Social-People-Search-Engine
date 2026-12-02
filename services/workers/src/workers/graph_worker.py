"""Graph-worker: keeps Redis graph state (conn:/blk:/feat:/ver:) equal to Postgres.

Events are treated as "pair X changed" / "user X changed" notifications; the handler reads
the CURRENT truth from Postgres and applies it, so duplicates, replays and reordering all
converge to the database state by construction.

After a connection change it also recomputes PYMK for both users (event-driven) and marks
their friends' lists stale (recomputed lazily on read).
"""

import time
from typing import Any

from psycopg import Connection
from psycopg.rows import DictRow
from redis import Redis

from core import feed, graph
from core import redis_keys as rk
from core.config import Settings
from core.events import TOPIC_BLOCKS, TOPIC_CONNECTIONS, TOPIC_USERS
from core.logs import get_logger
from core.pymk import PymkWeights
from core.pymk_engine import PymkEngine
from core.sync_clients import DictPool, make_opensearch, make_pool, make_redis
from workers.runtime import Received, Runner

log = get_logger(__name__)

CONNECTED = """
SELECT EXISTS (SELECT 1 FROM connections WHERE user_id = %(a)s AND other_id = %(b)s) AS v
"""
BLOCKED = """
SELECT EXISTS (
    SELECT 1 FROM blocks
    WHERE (blocker_id = %(a)s AND blocked_id = %(b)s) OR (blocker_id = %(b)s AND blocked_id = %(a)s)
) AS v
"""
FEATURES = "SELECT id, company_id, school_id, city_id FROM users WHERE id = ANY(%(ids)s)"


def _exists(conn: Connection[DictRow], sql: str, a: int, b: int) -> bool:
    row = conn.execute(sql, {"a": a, "b": b}).fetchone()
    return bool(row and row["v"])


def _pair(payload: dict[str, Any], x: str, y: str) -> tuple[int, int]:
    a, b = int(payload[x]), int(payload[y])
    return (a, b) if a < b else (b, a)


class GraphWorker:
    def __init__(self, pool: DictPool, redis: Redis, pymk: PymkEngine | None = None) -> None:
        self.pool, self.redis, self.pymk = pool, redis, pymk

    def handle(self, batch: list[Received]) -> None:
        conn_pairs: dict[tuple[int, int], Received] = {}
        block_pairs: dict[tuple[int, int], Received] = {}
        users: dict[int, Received] = {}
        for r in batch:
            p, et = r.envelope.payload, r.envelope.event_type
            if et.startswith("connection."):
                conn_pairs[_pair(p, "user_id", "other_id")] = r
            elif et.startswith("block."):
                block_pairs[_pair(p, "blocker_id", "blocked_id")] = r
            elif et.startswith("user."):
                users[int(p["user_id"])] = r

        pipe = self.redis.pipeline(transaction=True)
        applied: list[tuple[Received, str, dict[str, Any]]] = []
        with self.pool.connection() as conn:
            for (a, b), r in conn_pairs.items():
                connected = _exists(conn, CONNECTED, a, b)
                graph.queue_connection_state(pipe, a, b, connected)
                applied.append((r, f"{a}-{b}", {"connected": connected}))
            for (a, b), r in block_pairs.items():
                blocked = _exists(conn, BLOCKED, a, b)
                graph.queue_block_state(pipe, a, b, blocked)
                applied.append((r, f"{a}-{b}", {"blocked": blocked}))
            if users:
                rows = conn.execute(FEATURES, {"ids": list(users)}).fetchall()
                for row in rows:
                    graph.queue_features(
                        pipe, row["id"], {k: row[k] for k in ("company_id", "school_id", "city_id")}
                    )
                    applied.append((users[row["id"]], str(row["id"]), {"features": True}))
        pipe.execute()

        entries = []
        if conn_pairs:
            entries += self._refresh_pymk(conn_pairs)
        for r, key, state in applied:
            log.info(
                "graph.applied",
                event_type=r.envelope.event_type,
                key=key,
                trace_id=r.envelope.trace_id,
                lag_ms=r.envelope.age_ms(),
                **state,
            )
            if not r.envelope.event_type.startswith("user."):
                entries.append(
                    feed.feed_entry(
                        "graph", r.envelope.event_type, key, r.envelope.trace_id, **state
                    )
                )
        try:
            feed.push(self.redis, entries)
        except Exception as exc:
            log.warning("feed.push_failed", error=str(exc))

    def _refresh_pymk(self, pairs: dict[tuple[int, int], Received]) -> list[str]:
        """Best effort: graph state is already applied, so a PYMK failure must not fail (and
        replay) the batch. Affected users are marked stale and recompute lazily instead."""
        if self.pymk is None:
            return []
        start = time.perf_counter()
        users = sorted({u for pair in pairs for u in pair})
        try:
            self.pymk.on_connection_change(list(pairs))
        except Exception as exc:
            log.warning("pymk.event_recompute_failed", users=users, error=str(exc))
            self.redis.sadd(rk.PYMK_STALE, *users)
            return []
        ms = round((time.perf_counter() - start) * 1000, 1)
        return [
            feed.feed_entry("pymk", "pymk.recomputed", f"{a}-{b}", r.envelope.trace_id, ms=ms)
            for (a, b), r in pairs.items()
        ]


def build(settings: Settings, **runner_kwargs: Any) -> Runner:
    redis = make_redis(settings)
    engine = PymkEngine(
        redis, make_opensearch(settings), PymkWeights.from_mapping(settings.pymk_weights)
    )
    worker = GraphWorker(make_pool(settings), redis, engine)
    topics = [TOPIC_CONNECTIONS, TOPIC_BLOCKS, TOPIC_USERS]
    return Runner("graph-worker", settings, topics, worker.handle, **runner_kwargs)
