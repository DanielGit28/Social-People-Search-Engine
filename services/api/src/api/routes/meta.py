"""Supporting reads for the frontend: the live pipeline feed and reference-data lookup."""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.deps import RedisDep, sessionmaker
from core import redis_keys as rk

router = APIRouter(prefix="/v1")
Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(sessionmaker)]


@router.get("/debug/recent-events", tags=["debug"])
async def recent_events(
    redis: RedisDep, limit: Annotated[int, Query(ge=1, le=rk.EVENTS_RECENT_MAX)] = 50
) -> list[dict[str, Any]]:
    """The last pipeline events (relayed -> indexed / graph -> pymk, signals), newest first."""
    raw = await redis.lrange(rk.EVENTS_RECENT, 0, limit - 1)
    return [json.loads(r) for r in raw]


# Fixed SQL per kind (no string-built identifiers). Accent-insensitive "contains" match on
# small tables (~40 cities, ~150 schools, ~2,000 companies), so a sequential scan is fine.
REFERENCE_SQL = {
    kind: text(f"""
        SELECT id, name FROM {kind}
        WHERE :q = '' OR translate(lower(name), 'áéíóúüñ', 'aeiouun') LIKE '%' || :q || '%'
        ORDER BY (translate(lower(name), 'áéíóúüñ', 'aeiouun') LIKE :q || '%') DESC, name, id
        LIMIT :limit
    """)
    for kind in ("companies", "schools", "cities")
}


def _fold(q: str) -> str:
    return q.strip().lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))


@router.get("/reference/{kind}", tags=["reference"])
async def reference(
    kind: Annotated[Literal["companies", "schools", "cities"], Path()],
    sm: Sessions,
    q: Annotated[str, Query(max_length=60)] = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[dict[str, Any]]:
    """Companies, schools or cities by name (accent-insensitive; prefix matches first),
    for the profile editor's pickers."""
    async with sm() as session:
        rows = await session.execute(REFERENCE_SQL[kind], {"q": _fold(q), "limit": limit})
        return [dict(r) for r in rows.mappings()]
