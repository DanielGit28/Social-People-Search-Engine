"""People You May Know."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request

from api.deps import PymkDep, Viewer
from api.routes.search import shape
from core.errors import Forbidden
from core.logs import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["pymk"])


@router.get("/users/{user_id}/pymk")
async def get_pymk(
    request: Request,
    user_id: Annotated[int, Path()],
    viewer: Viewer,
    engine: PymkDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    debug: Annotated[int, Query(ge=0, le=1)] = 0,
) -> dict[str, Any]:
    """Suggestions for the viewer, with reasons. Computed lazily if missing or stale.

    Only for yourself: someone else's suggestions would reveal their network."""
    if viewer != user_id:
        raise Forbidden("you can only see your own suggestions")
    result = await asyncio.to_thread(engine.get, user_id, limit)
    log.info(
        "pymk.served",
        user_id=user_id,
        source=result["source"],
        results=len(result["items"]),
        **result["timings"],
    )
    return shape(result, bool(debug), request)
