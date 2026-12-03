"""Read path: cache -> retrieve (OpenSearch, privacy inside) -> re-rank (Redis) -> explain."""

import asyncio
import base64
import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any

from opensearchpy import AsyncOpenSearch
from redis.asyncio import Redis

from api.social import ViewerContext, load_viewer, social_features
from core.config import Settings
from core.embeddings import Embedder, is_zero
from core.errors import Invalid
from core.logs import get_logger
from core.ranking import Candidate, Ranked, Weights, rank
from core.search import queries
from core.search.index import ALIAS, HYBRID_PIPELINE
from core.search.results import facets, to_candidates, to_item

log = get_logger(__name__)
MAX_SEARCH_RESULTS = queries.SEARCH_CANDIDATES


@dataclass
class Timer:
    marks: dict[str, float]

    @classmethod
    def start(cls) -> "Timer":
        return cls({"_t0": time.perf_counter()})

    def lap(self, name: str, since: float) -> float:
        self.marks[name] = round((time.perf_counter() - since) * 1000, 2)
        return time.perf_counter()

    def result(self) -> dict[str, float]:
        out = {k: v for k, v in self.marks.items() if not k.startswith("_")}
        out["total_ms"] = round((time.perf_counter() - self.marks["_t0"]) * 1000, 2)
        return out


def normalize_query(q: str) -> str:
    folded = unicodedata.normalize("NFKD", q).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", folded.lower()).strip()


def query_hash(q: str) -> str:
    return hashlib.sha1(normalize_query(q).encode()).hexdigest()[:12]


def encode_cursor(offset: int, index_gen: int = 0) -> str:
    raw = json.dumps({"o": offset, "g": index_gen}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[int, int | None]:
    """-> (offset, index generation the pagination started at; None for page 1)."""
    if not cursor:
        return 0, None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded))
        offset, gen = int(data["o"]), int(data.get("g", 0))
    except Exception as exc:
        raise Invalid("invalid cursor") from exc
    if not 0 <= offset <= MAX_SEARCH_RESULTS:
        raise Invalid("invalid cursor")
    return offset, gen


class SearchService:
    def __init__(
        self,
        redis: Redis,
        os: AsyncOpenSearch,
        settings: Settings,
        embedder: Embedder | None = None,
    ) -> None:
        self.redis, self.os, self.settings = redis, os, settings
        self.embedder = embedder

    @property
    def weights(self) -> Weights:
        return Weights.from_mapping(self.settings.ranking_weights)

    async def _retrieve_and_rank(
        self,
        ctx: ViewerContext,
        body: dict[str, Any],
        timer: Timer,
        params: dict[str, str] | None = None,
        mode: str = "keyword",
    ) -> list[Ranked]:
        t = time.perf_counter()
        res = await self.os.search(index=ALIAS, body=body, params=params)
        t = timer.lap("os_ms", t)
        timer.marks["os_took_ms"] = float(res.get("took", 0))
        candidates = to_candidates(res["hits"]["hits"])
        feats = await social_features(self.redis, ctx.viewer.id, [c.id for c in candidates])
        enriched = [
            Candidate(**{**c.__dict__, "is_deg1": d1, "mutuals": m, "pop": p})
            for c, d1, m, p in zip(candidates, feats.deg1, feats.mutuals, feats.pop, strict=True)
        ]
        ranked = rank(ctx.viewer, enriched, self.weights.for_mode(mode))
        timer.lap("rerank_ms", t)
        timer.marks["candidates"] = len(candidates)
        return ranked

    async def _cached(self, key: str) -> list[dict[str, Any]] | None:
        raw = await self.redis.get(key)
        return json.loads(raw) if raw else None

    async def typeahead(self, viewer_id: int | None, q: str, limit: int) -> dict[str, Any]:
        timer = Timer.start()
        t = time.perf_counter()
        ctx = await load_viewer(self.redis, viewer_id)
        norm = normalize_query(q)
        key = f"c:t:{ctx.cache_id}:{ctx.version}:{ctx.index_gen}:{limit}:{norm}"
        items = await self._cached(key)
        t = timer.lap("redis_ms", t)
        cache_hit = items is not None
        if items is None:
            privacy = queries.privacy_filter(viewer_id, ctx.connections, ctx.blocked)
            ranked = await self._retrieve_and_rank(ctx, queries.typeahead_query(q, privacy), timer)
            items = [to_item(r) for r in ranked[:limit]]
            await self.redis.set(key, json.dumps(items), ex=self.settings.typeahead_cache_ttl_s)
        timings = timer.result()
        self._log("typeahead.completed", viewer_id, q, {}, cache_hit, timings, len(items))
        return {
            "query": q,
            "query_hash": query_hash(q),
            "items": items,
            "cache_hit": cache_hit,
            "timings": timings,
        }

    async def search(
        self,
        viewer_id: int | None,
        q: str,
        filters: dict[str, int | None],
        cursor: str | None,
        limit: int,
        mode: str = "keyword",
    ) -> dict[str, Any]:
        timer = Timer.start()
        offset, cursor_gen = decode_cursor(cursor)
        # Hybrid needs text to embed and a loaded model; otherwise it's plain keyword search
        # (browse with filters only, or S1 disabled). The response says which mode ran.
        hybrid = mode == "hybrid" and bool(q.strip()) and self.embedder is not None
        vector: list[float] | None = None
        if hybrid and self.embedder is not None:
            t = time.perf_counter()
            try:
                vector = await asyncio.to_thread(self.embedder.embed_query, q)
            except Exception as exc:  # model unavailable: degrade to keyword, don't fail
                log.warning("embeddings.query_failed", error=f"{type(exc).__name__}: {exc}")
                hybrid = False
            if vector is not None and is_zero(vector):
                hybrid = False  # only unknown words (a rare name): nothing semantic to match
            timer.lap("embed_ms", t)
        t = time.perf_counter()
        ctx = await load_viewer(self.redis, viewer_id)
        active = {k: v for k, v in filters.items() if v is not None}
        digest = hashlib.sha1(
            json.dumps(
                {"q": normalize_query(q), "f": active, "m": "hybrid" if hybrid else "keyword"},
                sort_keys=True,
            ).encode()
        ).hexdigest()
        # Later pages reuse the generation page 1 saw, so pagination stays stable under writes.
        gen = ctx.index_gen if cursor_gen is None else cursor_gen
        key = f"c:s:{ctx.cache_id}:{ctx.version}:{gen}:{digest}"
        ranked_items = await self._cached(key)
        t = timer.lap("redis_ms", t)
        cache_hit = ranked_items is not None
        if ranked_items is None:
            privacy = queries.privacy_filter(viewer_id, ctx.connections, ctx.blocked)
            params = None
            if hybrid and vector is not None:
                size = self.settings.hybrid_candidates
                body = queries.hybrid_query(q, vector, privacy, **active, size=size)
                params = {"search_pipeline": HYBRID_PIPELINE}
            else:
                body = queries.search_query(q, privacy, **active)
            ranked = await self._retrieve_and_rank(
                ctx, body, timer, params, "hybrid" if hybrid else "keyword"
            )
            ranked_items = [to_item(r) for r in ranked]
            await self.redis.set(key, json.dumps(ranked_items), ex=self.settings.search_cache_ttl_s)
        page = ranked_items[offset : offset + limit]
        end = offset + len(page)
        next_cursor = encode_cursor(end, gen) if end < len(ranked_items) else None
        timings = timer.result()
        self._log(
            "search.completed", viewer_id, q, active, cache_hit, timings, len(page),
            mode="hybrid" if hybrid else "keyword",
        )  # fmt: skip
        return {
            "query": q,
            "mode": "hybrid" if hybrid else "keyword",
            "query_hash": query_hash(q),
            "filters": active,
            "items": page,
            "total": len(ranked_items),
            "facets": facets(ranked_items),
            "next_cursor": next_cursor,
            "cache_hit": cache_hit,
            "timings": timings,
        }

    def _log(
        self,
        event: str,
        viewer_id: int | None,
        q: str,
        filters: dict[str, int],
        cache_hit: bool,
        timings: dict[str, float],
        results: int,
        **extra_fields: Any,
    ) -> None:
        extra = {"query": q} if self.settings.log_raw_queries else {}
        log.info(
            event,
            viewer_id=viewer_id,
            query_hash=query_hash(q),
            query_len=len(q),
            filters=filters,
            cache_hit=cache_hit,
            results=results,
            **timings,
            **extra,
            **extra_fields,
        )
