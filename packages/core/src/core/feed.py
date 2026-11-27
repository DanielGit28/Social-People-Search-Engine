"""Pipeline event feed for the demo (`GET /v1/debug/recent-events`): a capped Redis list."""

import json
from datetime import UTC, datetime
from typing import Any

from redis import Redis

from core import redis_keys as rk


def feed_entry(
    stage: str, event_type: str, key: int | str, trace_id: str | None, **detail: Any
) -> str:
    return json.dumps(
        {
            "ts": datetime.now(UTC).isoformat(),
            "stage": stage,
            "event_type": event_type,
            "key": key,
            "trace_id": trace_id,
            **detail,
        },
        default=str,
    )


def push(redis: Redis, entries: list[str]) -> None:
    if not entries:
        return
    pipe = redis.pipeline(transaction=False)
    pipe.lpush(rk.EVENTS_RECENT, *entries)
    pipe.ltrim(rk.EVENTS_RECENT, 0, rk.EVENTS_RECENT_MAX - 1)
    pipe.execute()
