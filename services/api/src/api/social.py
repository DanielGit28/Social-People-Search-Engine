"""Social features from Redis, each fetched in ONE pipelined round trip."""

import math
from dataclasses import dataclass, field

from redis.asyncio import Redis

from core import redis_keys as rk
from core.ranking import Viewer

MUTUALS_LIMIT = 1000  # SINTERCARD LIMIT: bounds the cost for hub users


@dataclass(frozen=True)
class ViewerContext:
    viewer: Viewer
    connections: list[int] = field(default_factory=list)
    blocked: list[int] = field(default_factory=list)
    version: int = 0
    index_gen: int = 0

    @property
    def cache_id(self) -> str:
        return "anon" if self.viewer.id is None else str(self.viewer.id)


def _ints(values: set[bytes] | list[bytes]) -> list[int]:
    return sorted(int(v) for v in values)


def _opt_int(raw: bytes | None) -> int | None:
    return int(raw) if raw is not None else None


async def load_viewer(redis: Redis, viewer_id: int | None) -> ViewerContext:
    if viewer_id is None:
        gen = await redis.get(rk.INDEX_GEN)
        return ViewerContext(Viewer(None), index_gen=int(gen or 0))
    pipe = redis.pipeline(transaction=False)
    pipe.smembers(rk.conn(viewer_id))
    pipe.smembers(rk.blk(viewer_id))
    pipe.hgetall(rk.feat(viewer_id))
    pipe.get(rk.ver(viewer_id))
    pipe.get(rk.INDEX_GEN)
    conns, blocked, feat, ver, gen = await pipe.execute()
    viewer = Viewer(
        viewer_id,
        company_id=_opt_int(feat.get(b"company_id")),
        school_id=_opt_int(feat.get(b"school_id")),
        city_id=_opt_int(feat.get(b"city_id")),
    )
    return ViewerContext(viewer, _ints(conns), _ints(blocked), int(ver or 0), int(gen or 0))


@dataclass(frozen=True)
class SocialFeatures:
    deg1: list[bool]
    mutuals: list[int]
    pop: list[float]


POP_KEY = "pop:7d"


async def social_features(redis: Redis, viewer_id: int | None, ids: list[int]) -> SocialFeatures:
    if not ids:
        return SocialFeatures([], [], [])
    pipe = redis.pipeline(transaction=False)
    if viewer_id is not None:
        me = rk.conn(viewer_id)
        pipe.smismember(me, ids)
        for c in ids:
            pipe.sintercard(2, [me, rk.conn(c)], limit=MUTUALS_LIMIT)
    pipe.zmscore(POP_KEY, ids)  # type: ignore[arg-type]
    results = await pipe.execute()

    raw_pop = [float(p or 0.0) for p in results[-1]]
    top = max(raw_pop, default=0.0)
    pop = [math.log1p(p) / math.log1p(top) if top > 0 else 0.0 for p in raw_pop]
    if viewer_id is None:
        return SocialFeatures([False] * len(ids), [0] * len(ids), pop)
    deg1 = [bool(x) for x in results[0]]
    mutuals = [int(x) for x in results[1 : 1 + len(ids)]]
    return SocialFeatures(deg1, mutuals, pop)
