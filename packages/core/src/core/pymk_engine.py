"""PYMK compute and read (PLAN.md Section 8).

Compute strategy: event-driven for the two users of a connection change (graph-worker),
lazy on read when missing or marked stale (API), batch for demo personas (seed).

- compute: friends-of-friends from Redis (sampled, pipelined) + same company/school from
  OpenSearch (cold start); profiles come from OpenSearch with the suggestion privacy filter,
  so private and blocked users never enter the list. Top 50 -> pymk:{id} / pymk:r:{id}.
- read: the stored ids are re-filtered (connections/blocks made since), re-hydrated and
  re-scored with exact mutual counts, so profile edits and privacy changes show at once.

Synchronous on purpose: the graph-worker is sync; the API runs it in a worker thread.
"""

import json
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from opensearchpy import OpenSearch
from redis import Redis

from core import pymk
from core import redis_keys as rk
from core.logs import get_logger
from core.pymk import PymkWeights
from core.ranking import Candidate, Ranked, Viewer, normalize_pop
from core.search import queries
from core.search.index import ALIAS
from core.search.results import to_candidates, to_item

log = get_logger(__name__)
MUTUALS_LIMIT = 1000  # same SINTERCARD bound as search


def _ints(values: Any) -> set[int]:
    return {int(v) for v in values}


def _opt_int(raw: bytes | None) -> int | None:
    return int(raw) if raw is not None else None


class PymkEngine:
    def __init__(self, redis: Redis, os: OpenSearch, weights: PymkWeights | None = None) -> None:
        self.redis, self.os = redis, os
        self.weights = weights or PymkWeights()

    # --- shared helpers -------------------------------------------------------------

    def _graph(self, user_id: int) -> tuple[Viewer, set[int], set[int]]:
        pipe = self.redis.pipeline(transaction=False)
        pipe.smembers(rk.conn(user_id))
        pipe.smembers(rk.blk(user_id))
        pipe.hgetall(rk.feat(user_id))
        conns, blocked, feat = pipe.execute()
        viewer = Viewer(
            user_id,
            company_id=_opt_int(feat.get(b"company_id")),
            school_id=_opt_int(feat.get(b"school_id")),
            city_id=_opt_int(feat.get(b"city_id")),
        )
        return viewer, _ints(conns), _ints(blocked)

    def _hits(self, body: dict[str, Any] | None) -> list[dict[str, Any]]:
        if body is None:
            return []
        hits: list[dict[str, Any]] = self.os.search(index=ALIAS, body=body)["hits"]["hits"]
        return hits

    def _with_features(
        self, hits: list[dict[str, Any]], mutuals: dict[int, int]
    ) -> list[Candidate]:
        candidates = to_candidates(hits)
        ids = [c.id for c in candidates]
        raw = self.redis.zmscore(rk.POP_7D, ids) if ids else []  # type: ignore[arg-type]
        pop = normalize_pop([float(p or 0.0) for p in raw])
        return [
            replace(c, mutuals=mutuals.get(c.id, 0), pop=p)
            for c, p in zip(candidates, pop, strict=True)
        ]

    # --- compute --------------------------------------------------------------------

    def _mutual_counts(self, conns: set[int], exclude: set[int]) -> Counter[int]:
        if not conns:
            return Counter()
        friends = sorted(conns)
        pipe = self.redis.pipeline(transaction=False)
        for f in friends:
            pipe.scard(rk.conn(f))
        sample = pymk.sample_friends(dict(zip(friends, pipe.execute(), strict=True)))
        for f in sample:
            pipe.smembers(rk.conn(f))
        return pymk.count_mutuals((_ints(m) for m in pipe.execute()), exclude)

    def compute(self, user_id: int, trigger: str) -> int:
        """Recompute and store the top suggestions. Returns how many were stored."""
        start = time.perf_counter()
        viewer, conns, blocked = self._graph(user_id)
        exclude = conns | blocked | {user_id}
        mutuals = self._mutual_counts(conns, exclude)
        allowed = queries.suggestion_filter(user_id, exclude)

        hits: dict[int, dict[str, Any]] = {}
        fof = pymk.top_by_mutuals(mutuals)
        if fof:
            for h in self._hits(queries.docs_by_ids_query(fof, allowed)):
                hits[int(h["_source"]["id"])] = h
        cold = queries.cold_start_query(
            allowed, viewer.company_id, viewer.school_id, pymk.COLD_START_LIMIT
        )
        for h in self._hits(cold):
            hits.setdefault(int(h["_source"]["id"]), h)

        candidates = self._with_features(list(hits.values()), mutuals)
        ranked = pymk.score(viewer, candidates, self.weights)[: pymk.STORED]
        self._store(user_id, ranked, trigger)
        log.info(
            "pymk.recomputed",
            user_id=user_id,
            trigger=trigger,
            candidates=len(candidates),
            fof=len(mutuals),
            stored=len(ranked),
            ms=round((time.perf_counter() - start) * 1000, 1),
        )
        return len(ranked)

    def _store(self, user_id: int, ranked: list[Ranked], trigger: str) -> None:
        zkey, hkey = rk.pymk(user_id), rk.pymk_details(user_id)
        details: dict[str, str] = {
            "_at": datetime.now(UTC).isoformat(),
            "_trigger": trigger,
            **{
                str(r.candidate.id): json.dumps({"m": r.candidate.mutuals, "r": r.reasons})
                for r in ranked
            },
        }
        pipe = self.redis.pipeline(transaction=True)
        pipe.delete(zkey, hkey)
        if ranked:
            pipe.zadd(zkey, {str(r.candidate.id): r.score for r in ranked})
            pipe.expire(zkey, rk.PYMK_TTL_S)
        # The hash always exists after a compute (even with zero suggestions): it marks
        # "computed", so an empty result isn't recomputed on every read.
        pipe.hset(hkey, mapping=details)  # type: ignore[arg-type]
        pipe.expire(hkey, rk.PYMK_TTL_S)
        pipe.execute()

    def on_connection_change(self, pairs: list[tuple[int, int]]) -> None:
        """Event path: recompute both users now; their friends' lists go stale (lazy)."""
        users = {u for pair in pairs for u in pair}
        for u in sorted(users):
            self.compute(u, "event")
        pipe = self.redis.pipeline(transaction=False)
        for u in users:
            pipe.smembers(rk.conn(u))
        friends = set().union(*(_ints(m) for m in pipe.execute())) - users
        if friends:
            self.redis.sadd(rk.PYMK_STALE, *friends)

    # --- read -----------------------------------------------------------------------

    def get(self, user_id: int, limit: int = 10) -> dict[str, Any]:
        start = time.perf_counter()
        pipe = self.redis.pipeline(transaction=False)
        pipe.hget(rk.pymk_details(user_id), "_at")
        pipe.sismember(rk.PYMK_STALE, str(user_id))
        computed_at, stale = pipe.execute()
        source = "stored"
        if computed_at is None or stale:
            # Clear the mark BEFORE computing: a mark set while we compute must survive.
            self.redis.srem(rk.PYMK_STALE, user_id)
            self.compute(user_id, "lazy")
            source = "lazy"
            computed_at = self.redis.hget(rk.pymk_details(user_id), "_at")

        viewer, conns, blocked = self._graph(user_id)
        exclude = conns | blocked | {user_id}
        stored = [int(x) for x in self.redis.zrevrange(rk.pymk(user_id), 0, -1)]  # type: ignore[arg-type]
        ids = [i for i in stored if i not in exclude]
        items: list[dict[str, Any]] = []
        if ids:
            hits = self._hits(
                queries.docs_by_ids_query(ids, queries.suggestion_filter(user_id, exclude))
            )
            hit_ids = [int(h["_source"]["id"]) for h in hits]
            pipe = self.redis.pipeline(transaction=False)
            for c in hit_ids:
                pipe.sintercard(2, [rk.conn(user_id), rk.conn(c)], limit=MUTUALS_LIMIT)
            mutuals = dict(zip(hit_ids, (int(m) for m in pipe.execute()), strict=True))
            candidates = self._with_features(hits, mutuals)
            ranked = pymk.score(viewer, candidates, self.weights)[:limit]
            items = [to_item(r) for r in ranked]
        return {
            "user_id": user_id,
            "items": items,
            "source": source,
            "computed_at": computed_at.decode() if isinstance(computed_at, bytes) else computed_at,
            "timings": {"total_ms": round((time.perf_counter() - start) * 1000, 2)},
        }
