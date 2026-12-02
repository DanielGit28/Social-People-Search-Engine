"""Signals-worker: search.events -> daily click ZSETs -> rolling `pop:7d` (PLAN.md Section 5).

- click: `ZINCRBY clicks:d:{yyyymmdd} 1 {result_id}` (TTL 8 days), keyed by the event's own
  date, so a late or replayed event lands on the right day.
- Every POP_REBUILD_INTERVAL_S: `ZUNIONSTORE pop:7d` over the last 7 daily keys.
- Effectively-once: each click is counted inside a Lua script that first does
  `SET sig:seen:{event_id} NX`, so replays and redeliveries never double count, and a crash
  can't separate "marked seen" from "counted".

Popularity lives only in Redis: the re-ranker reads it with ZMSCORE. It is never written to
OpenSearch, where it would conflict with external versioning (the indexer is the only writer).
"""

import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from redis import Redis

from core import feed
from core import redis_keys as rk
from core.config import Settings
from core.events import TOPIC_SEARCH_EVENTS
from core.logs import get_logger
from core.sync_clients import make_redis
from workers.runtime import Received, Runner

log = get_logger(__name__)
POP_WINDOW_DAYS = 7

# KEYS[1] = seen marker, KEYS[2] = daily ZSET; ARGV[1] = ttl seconds, ARGV[2] = result id
COUNT_ONCE = """
if redis.call('SET', KEYS[1], 1, 'NX', 'EX', ARGV[1]) then
  redis.call('ZINCRBY', KEYS[2], 1, ARGV[2])
  redis.call('EXPIRE', KEYS[2], ARGV[1])
  return 1
end
return 0
"""


def day_key(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y%m%d")


def window_days(today: date, n: int = POP_WINDOW_DAYS) -> list[str]:
    """The last `n` days including today, as yyyymmdd, newest first."""
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(n)]


class SignalsWorker:
    def __init__(
        self,
        redis: Redis,
        rebuild_every_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.redis, self.rebuild_every_s, self.clock = redis, rebuild_every_s, clock
        self.count_once = redis.register_script(COUNT_ONCE)
        self.last_rebuild: float | None = None

    def handle(self, batch: list[Received]) -> None:
        clicks = [r for r in batch if r.envelope.event_type == "search.click"]
        impressions = sum(r.envelope.event_type == "search.impression" for r in batch)
        counted: list[Received] = []
        if clicks:
            pipe = self.redis.pipeline(transaction=False)
            for r in clicks:
                result_id = int(r.envelope.payload["result_id"])
                self.count_once(
                    keys=[
                        rk.signal_seen(r.envelope.event_id),
                        rk.clicks_day(day_key(r.envelope.occurred_at)),
                    ],
                    args=[rk.CLICKS_TTL_S, result_id],
                    client=pipe,
                )
            counted = [r for r, ok in zip(clicks, pipe.execute(), strict=True) if ok]
        log.info(
            "signals.applied",
            clicks=len(counted),
            duplicates=len(clicks) - len(counted),
            impressions=impressions,
        )
        entries = [
            feed.feed_entry(
                "signals",
                "search.click",
                int(r.envelope.payload["result_id"]),
                r.envelope.trace_id,
                position=r.envelope.payload.get("position"),
            )
            for r in counted
        ]
        try:
            feed.push(self.redis, entries)
        except Exception as exc:
            log.warning("feed.push_failed", error=str(exc))

    def tick(self) -> None:
        now = self.clock()
        if self.last_rebuild is None or now - self.last_rebuild >= self.rebuild_every_s:
            self.rebuild_pop()
            self.last_rebuild = now

    def rebuild_pop(self, today: date | None = None) -> dict[str, Any]:
        keys = [rk.clicks_day(d) for d in window_days(today or datetime.now(UTC).date())]
        # Missing days count as empty; if every day is missing the result is empty and
        # ZUNIONSTORE removes pop:7d, which the re-ranker reads as "no popularity".
        members = self.redis.zunionstore(rk.POP_7D, keys)
        log.info("pop.rebuilt", members=members, days=len(keys))
        return {"members": members}


def build(settings: Settings, **runner_kwargs: Any) -> Runner:
    worker = SignalsWorker(make_redis(settings), settings.pop_rebuild_interval_s)
    return Runner(
        "signals-worker",
        settings,
        [TOPIC_SEARCH_EVENTS],
        worker.handle,
        tick=worker.tick,
        **runner_kwargs,
    )
