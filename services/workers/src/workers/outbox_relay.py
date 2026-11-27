"""Outbox relay: Postgres outbox -> Kafka (at-least-once). Single instance keeps key order.

Loop: lock a batch of unpublished rows (FOR UPDATE SKIP LOCKED) -> produce with the
idempotent producer (acks=all) -> flush -> mark published -> commit. If Kafka is down,
nothing is marked and rows simply wait in the outbox (no data loss).
"""

import json
import signal
import time
from datetime import UTC, datetime

from confluent_kafka import KafkaException, Producer
from redis import Redis

from core import feed
from core.config import Settings
from core.events import TOPIC_BY_AGGREGATE
from core.logs import get_logger
from core.sync_clients import DictPool, make_pool, make_redis
from workers.runtime import make_producer, trace_header

log = get_logger(__name__)

SELECT_BATCH = """
SELECT id, aggregate_type, aggregate_id, event_type, payload, trace_id, created_at
FROM outbox
WHERE published_at IS NULL
ORDER BY id
LIMIT %(limit)s
FOR UPDATE SKIP LOCKED
"""
MARK_PUBLISHED = "UPDATE outbox SET published_at = now() WHERE id = ANY(%(ids)s)"
PRUNE = "DELETE FROM outbox WHERE published_at < now() - interval '1 day'"
PRUNE_EVERY_S = 600


def relay_once(pool: DictPool, producer: Producer, redis: Redis | None, limit: int) -> int:
    with pool.connection() as conn:  # one transaction; commits on clean exit
        rows = conn.execute(SELECT_BATCH, {"limit": limit}).fetchall()
        if not rows:
            return 0
        failures: list[str] = []

        def on_delivery(err: object, _msg: object) -> None:
            if err is not None:
                failures.append(str(err))

        for r in rows:
            producer.produce(
                TOPIC_BY_AGGREGATE[r["aggregate_type"]],
                key=str(r["aggregate_id"]).encode(),
                value=json.dumps(r["payload"]).encode(),
                headers=trace_header(r["trace_id"]),
                on_delivery=on_delivery,
            )
        remaining = producer.flush(10)
        if remaining or failures:
            raise KafkaException(f"{remaining} undelivered, errors: {failures[:3]}")
        conn.execute(MARK_PUBLISHED, {"ids": [r["id"] for r in rows]})

    now = datetime.now(UTC)
    oldest_ms = round((now - rows[0]["created_at"]).total_seconds() * 1000, 1)
    log.info("outbox.published", batch=len(rows), oldest_age_ms=oldest_ms)
    entries = []
    for r in rows:
        topic = TOPIC_BY_AGGREGATE[r["aggregate_type"]]
        log.info(
            "outbox.relayed",
            trace_id=r["trace_id"],
            event_type=r["event_type"],
            topic=topic,
            key=r["aggregate_id"],
            outbox_id=r["id"],
        )
        entries.append(
            feed.feed_entry(
                "relayed", r["event_type"], r["aggregate_id"], r["trace_id"], topic=topic
            )
        )
    if redis is not None:
        try:
            feed.push(redis, entries)
        except Exception as exc:  # the feed is cosmetic; never block the relay on it
            log.warning("feed.push_failed", error=str(exc))
    return len(rows)


def run(settings: Settings) -> None:
    stopping = False

    def stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        log.info("relay.stopping", signal=signal.Signals(signum).name)
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    pool = make_pool(settings, max_size=2)
    producer = make_producer(settings)
    redis = make_redis(settings)
    last_prune = 0.0
    log.info("relay.started", batch=settings.relay_batch_size)
    try:
        while not stopping:
            try:
                n = relay_once(pool, producer, redis, settings.relay_batch_size)
                if time.monotonic() - last_prune > PRUNE_EVERY_S:
                    with pool.connection() as conn:
                        pruned = conn.execute(PRUNE).rowcount
                    last_prune = time.monotonic()
                    if pruned:
                        log.info("outbox.pruned", rows=pruned)
            except Exception as exc:
                log.error("relay.error", error=f"{type(exc).__name__}: {exc}")
                time.sleep(1.0)
                continue
            if n < settings.relay_batch_size:
                time.sleep(settings.relay_poll_interval_s)
    finally:
        producer.flush(5)
        pool.close()
        log.info("relay.stopped")
