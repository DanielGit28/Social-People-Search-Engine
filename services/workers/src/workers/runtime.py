"""Shared consumer runtime (PLAN.md Section 5, "consumer standards").

- micro-batches (`consume(n, timeout)`), manual offset commit after successful processing
- a failing batch is retried 3x with backoff, then processed message-by-message so only
  the poison message(s) go to `<topic>.dlq`
- undecodable messages go straight to the DLQ
- SIGTERM/SIGINT stop the loop after the current batch (graceful shutdown)
"""

import signal
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from confluent_kafka import Consumer, KafkaError, Message, Producer
from pydantic import ValidationError

from core.config import Settings
from core.events import TRACE_HEADER, Envelope, dlq
from core.logs import get_logger

log = get_logger(__name__)

BACKOFF_S = (0.2, 0.5, 1.0)


@dataclass(frozen=True)
class Received:
    topic: str
    partition: int
    offset: int
    key: str | None
    envelope: Envelope


Handler = Callable[[list[Received]], None]
DeadLetter = Callable[[str, bytes | None, bytes | None, str], None]  # topic, key, value, reason


def make_producer(settings: Settings, **overrides: Any) -> Producer:
    return Producer(
        {
            "bootstrap.servers": settings.kafka_bootstrap,
            "enable.idempotence": True,
            "acks": "all",
            "linger.ms": 5,
            **overrides,
        }
    )


def decode(msg: Message) -> Received:
    raw = msg.value()
    if raw is None:
        raise ValueError("empty message")
    key = msg.key()
    return Received(
        topic=msg.topic() or "",
        partition=msg.partition() or 0,
        offset=msg.offset() or 0,
        key=key.decode() if key else None,
        envelope=Envelope.from_bytes(raw),
    )


def process_batch(
    messages: Sequence[Message],
    handle: Handler,
    dead_letter: DeadLetter,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Decode, handle with retries, isolate poison messages. Returns once all are settled."""
    good: list[Received] = []
    for m in messages:
        try:
            good.append(decode(m))
        except (ValidationError, ValueError) as exc:
            dead_letter(m.topic() or "", m.key(), m.value(), f"undecodable: {exc}")
    if not good:
        return
    for attempt, delay in enumerate((0.0, *BACKOFF_S)):
        if delay:
            sleep(delay)
        try:
            handle(good)
            return
        except Exception as exc:
            log.warning(
                "consumer.batch_failed",
                attempt=attempt + 1,
                size=len(good),
                error=f"{type(exc).__name__}: {exc}",
            )
    # Still failing: one at a time, so a single poison message can't block the partition.
    by_offset = {(m.topic(), m.partition(), m.offset()): m for m in messages}
    for r in good:
        try:
            handle([r])
        except Exception as exc:
            raw = by_offset[(r.topic, r.partition, r.offset)]
            log.error(
                "consumer.message_failed",
                topic=r.topic,
                offset=r.offset,
                trace_id=r.envelope.trace_id,
                exc_info=exc,
            )
            dead_letter(r.topic, raw.key(), raw.value(), f"{type(exc).__name__}: {exc}")


class Runner:
    def __init__(
        self,
        name: str,
        settings: Settings,
        topics: Sequence[str],
        handle: Handler,
        group_id: str | None = None,
        exit_when_idle_s: float | None = None,
        tick: Callable[[], None] | None = None,
    ) -> None:
        self.name = name
        self.settings = settings
        self.topics = list(topics)
        self.handle = handle
        self.group_id = group_id or name
        self.exit_when_idle_s = exit_when_idle_s
        self.tick = tick  # periodic work, called once per poll loop (also when idle)
        self.stopping = False

    def _stop(self, signum: int, _frame: object) -> None:
        log.info("consumer.stopping", signal=signal.Signals(signum).name)
        self.stopping = True

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        consumer = Consumer(
            {
                "bootstrap.servers": self.settings.kafka_bootstrap,
                "group.id": self.group_id,
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
                "partition.assignment.strategy": "cooperative-sticky",
            }
        )
        producer = make_producer(self.settings)

        def dead_letter(topic: str, key: bytes | None, value: bytes | None, reason: str) -> None:
            producer.produce(
                dlq(topic), key=key, value=value, headers=[("error", reason[:500].encode())]
            )
            producer.flush(5)
            log.error("consumer.dlq", topic=topic, dlq_topic=dlq(topic), reason=reason[:200])

        consumer.subscribe(self.topics)
        log.info("consumer.started", group=self.group_id, topics=self.topics)
        idle_since = time.monotonic()
        try:
            while not self.stopping:
                if self.tick is not None:
                    self._run_tick(self.tick)
                batch = consumer.consume(
                    self.settings.consumer_batch_size, self.settings.consumer_batch_timeout_s
                )
                messages = [m for m in batch if not self._is_error(m)]
                if not messages:
                    idle = time.monotonic() - idle_since
                    if self.exit_when_idle_s is not None and idle > self.exit_when_idle_s:
                        log.info("consumer.idle_exit", group=self.group_id)
                        break
                    continue
                process_batch(messages, self.handle, dead_letter)
                consumer.commit(asynchronous=False)
                idle_since = time.monotonic()
        finally:
            consumer.close()
            producer.flush(5)
            log.info("consumer.stopped", group=self.group_id)

    @staticmethod
    def _run_tick(tick: Callable[[], None]) -> None:
        try:
            tick()
        except Exception as exc:  # periodic work must never kill the consumer loop
            log.warning("consumer.tick_failed", error=f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _is_error(m: Message) -> bool:
        err = m.error()
        if err is None:
            return False
        if err.code() != KafkaError._PARTITION_EOF:
            log.warning("consumer.kafka_error", error=str(err))
        return True


def trace_header(trace_id: str | None) -> list[tuple[str, str | bytes | None]]:
    return [(TRACE_HEADER, trace_id.encode())] if trace_id else []
