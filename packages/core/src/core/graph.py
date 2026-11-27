"""Redis graph-state commands shared by the API (sync block path) and the graph-worker.

Functions only QUEUE commands on a pipeline, so they work with both `redis.Redis` and
`redis.asyncio.Redis` pipelines; the caller executes. Every change bumps the affected
viewers' `ver:{id}`, which invalidates their versioned cache keys.
"""

from typing import Any

from core import redis_keys as rk


def queue_connection_state(pipe: Any, a: int, b: int, connected: bool) -> None:
    if connected:
        pipe.sadd(rk.conn(a), b)
        pipe.sadd(rk.conn(b), a)
    else:
        pipe.srem(rk.conn(a), b)
        pipe.srem(rk.conn(b), a)
    pipe.incr(rk.ver(a))
    pipe.incr(rk.ver(b))


def queue_block_state(pipe: Any, a: int, b: int, blocked: bool) -> None:
    """`blk:{id}` merges both directions: if either blocked the other, each excludes the other."""
    if blocked:
        pipe.sadd(rk.blk(a), b)
        pipe.sadd(rk.blk(b), a)
    else:
        pipe.srem(rk.blk(a), b)
        pipe.srem(rk.blk(b), a)
    pipe.incr(rk.ver(a))
    pipe.incr(rk.ver(b))


def queue_features(pipe: Any, user_id: int, features: dict[str, int | None]) -> None:
    pipe.delete(rk.feat(user_id))
    present = {k: v for k, v in features.items() if v is not None}
    if present:
        pipe.hset(rk.feat(user_id), mapping=present)
    pipe.incr(rk.ver(user_id))
