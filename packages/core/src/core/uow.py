"""Unit of work: domain writes and their outbox rows commit in ONE transaction.

    async with UnitOfWork(sessionmaker) as uow:
        await uow.session.execute(...)
        uow.emit("user", user_id, "user.updated", {...})
    # committed here (or rolled back on exception)

The trace_id is taken from the structlog context bound by the API middleware, so every
event carries the id of the request that caused it.
"""

from types import TracebackType
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.db.models import Outbox
from core.events import AggregateType, Envelope, EventType


class UnitOfWork:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker
        self.events: list[Envelope] = []

    async def __aenter__(self) -> "UnitOfWork":
        self.session = self._sessionmaker()
        await self.session.begin()
        self.trace_id: str | None = structlog.contextvars.get_contextvars().get("trace_id")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is None:
                await self.session.commit()
            else:
                await self.session.rollback()
        finally:
            await self.session.close()

    def emit(
        self,
        aggregate_type: AggregateType,
        aggregate_id: int,
        event_type: EventType,
        payload: dict[str, Any],
    ) -> Envelope:
        env = Envelope(event_type=event_type, trace_id=self.trace_id, payload=payload)
        self.session.add(
            Outbox(
                aggregate_type=aggregate_type,
                aggregate_id=aggregate_id,
                event_type=event_type,
                payload=env.model_dump(mode="json"),
                trace_id=self.trace_id,
            )
        )
        self.events.append(env)
        return env
