"""Search signals: impressions and clicks go straight to Kafka (fire-and-forget).

No outbox here: these aren't domain writes, nothing in Postgres changes, and losing a click
on a broker hiccup is acceptable. The signals-worker turns clicks into `pop:7d`.
"""

from typing import Annotated, Any, Literal

import structlog
from confluent_kafka import KafkaError, Message
from fastapi import APIRouter, Body, status
from pydantic import BaseModel, ConfigDict, Field

from api.deps import OptionalViewer, ProducerDep
from core.events import TOPIC_SEARCH_EVENTS, TRACE_HEADER, Envelope
from core.logs import get_logger
from core.search.queries import SEARCH_CANDIDATES

log = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["signals"])


class SearchEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["impression", "click"]
    query_hash: str = Field(min_length=1, max_length=64)
    result_id: int = Field(ge=1)
    position: int = Field(ge=0, lt=SEARCH_CANDIDATES)


def _delivery(err: KafkaError | None, _msg: Message) -> None:
    if err is not None:
        log.warning("signals.delivery_failed", error=str(err))


@router.post("/events/search", status_code=status.HTTP_202_ACCEPTED)
async def search_event(
    body: Annotated[SearchEventIn, Body()], viewer: OptionalViewer, producer: ProducerDep
) -> dict[str, Any]:
    """Record an impression or click on a search result (feeds the popularity signal)."""
    trace_id = structlog.contextvars.get_contextvars().get("trace_id")
    env = Envelope(
        event_type="search.click" if body.type == "click" else "search.impression",
        trace_id=trace_id,
        payload={"viewer_id": viewer, **body.model_dump()},
    )
    headers = [(TRACE_HEADER, trace_id.encode())] if trace_id else []
    try:
        producer.produce(
            TOPIC_SEARCH_EVENTS,
            key=str(viewer or 0).encode(),
            value=env.to_bytes(),
            headers=headers,
            on_delivery=_delivery,
        )
        producer.poll(0)  # serve delivery callbacks; never blocks
    except BufferError:
        log.warning("signals.dropped", reason="producer queue full")
        return {"accepted": False}
    return {"accepted": True, "event_id": env.event_id}
