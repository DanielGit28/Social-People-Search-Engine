"""Event envelope and topic routing (PLAN.md Section 5)."""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "user.created",
    "user.updated",
    "connection.created",
    "connection.deleted",
    "block.created",
    "search.impression",
    "search.click",
]
AggregateType = Literal["user", "connection", "block"]

TOPIC_USERS = "users.changed"
TOPIC_CONNECTIONS = "connections.changed"
TOPIC_BLOCKS = "blocks.changed"
TOPIC_SEARCH_EVENTS = "search.events"
TOPIC_BY_AGGREGATE: dict[str, str] = {
    "user": TOPIC_USERS,
    "connection": TOPIC_CONNECTIONS,
    "block": TOPIC_BLOCKS,
}
ALL_TOPICS = (TOPIC_USERS, TOPIC_CONNECTIONS, TOPIC_BLOCKS, TOPIC_SEARCH_EVENTS)
TRACE_HEADER = "trace_id"


def dlq(topic: str) -> str:
    return f"{topic}.dlq"


def pair_key(a: int, b: int) -> int:
    """Partition key for pair events: both directions of a pair land on one partition."""
    return min(a, b)


class Envelope(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: EventType
    schema_version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str | None = None
    payload: dict[str, Any]

    def to_bytes(self) -> bytes:
        return self.model_dump_json().encode()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "Envelope":
        return cls.model_validate_json(raw)

    def age_ms(self, now: datetime | None = None) -> float:
        return round(((now or datetime.now(UTC)) - self.occurred_at).total_seconds() * 1000, 1)
