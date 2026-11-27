"""Write endpoints: domain change + outbox row in one transaction (transactional outbox).

Identity is the demo `X-Viewer-Id` header: you may edit only yourself, and connect or
block only on your own behalf.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Path, status
from pydantic import BaseModel, ConfigDict, Field

from api.deps import RedisDep, UoW, Viewer
from core import graph, writes
from core.errors import Forbidden
from core.logs import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["writes"])


class UserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(None, min_length=1, max_length=120)
    headline: str | None = Field(None, max_length=220)
    title: str | None = Field(None, max_length=120)
    bio: str | None = Field(None, max_length=1000)
    company_id: int | None = None
    school_id: int | None = None
    city_id: int | None = None
    is_private: bool | None = None


class UserCreate(UserPatch):
    handle: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,39}$")
    full_name: str = Field(min_length=1, max_length=120)


class Pair(BaseModel):
    user_id: int
    other_id: int


class BlockIn(BaseModel):
    blocked_id: int


@router.patch("/users/{user_id}")
async def patch_user(
    user_id: Annotated[int, Path()], body: UserPatch, viewer: Viewer, uow: UoW
) -> dict[str, object]:
    if viewer != user_id:
        raise Forbidden("you can only edit your own profile")
    changes = body.model_dump(exclude_unset=True)
    async with uow:
        version = await writes.update_user(uow, user_id, changes)
    log.info("user.updated", user_id=user_id, version=version, changed=sorted(changes))
    return {"id": user_id, "version": version, "changed": sorted(changes)}


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, uow: UoW) -> dict[str, object]:
    async with uow:
        user_id = await writes.create_user(uow, body.model_dump(exclude_unset=True))
    log.info("user.created", user_id=user_id)
    return {"id": user_id, "version": 1}


def _own_pair(viewer: int, pair: Pair) -> tuple[int, int]:
    if viewer not in (pair.user_id, pair.other_id):
        raise Forbidden("you can only change your own connections")
    return pair.user_id, pair.other_id


@router.post("/connections")
async def connect(pair: Annotated[Pair, Body()], viewer: Viewer, uow: UoW) -> dict[str, object]:
    a, b = _own_pair(viewer, pair)
    async with uow:
        created = await writes.create_connection(uow, a, b)
    log.info("connection.created" if created else "connection.exists", user_id=a, other_id=b)
    return {"user_id": a, "other_id": b, "created": created}


@router.delete("/connections")
async def disconnect(pair: Annotated[Pair, Body()], viewer: Viewer, uow: UoW) -> dict[str, object]:
    a, b = _own_pair(viewer, pair)
    async with uow:
        deleted = await writes.delete_connection(uow, a, b)
    log.info("connection.deleted" if deleted else "connection.absent", user_id=a, other_id=b)
    return {"user_id": a, "other_id": b, "deleted": deleted}


@router.post("/blocks")
async def block(body: BlockIn, viewer: Viewer, uow: UoW, redis: RedisDep) -> dict[str, object]:
    async with uow:
        result = await writes.create_block(uow, viewer, body.blocked_id)
    if result.created:
        # Safety-critical: apply to Redis now so the block holds on the very next request.
        # The graph-worker reconciles from Postgres when the event arrives.
        pipe = redis.pipeline(transaction=True)
        graph.queue_block_state(pipe, viewer, body.blocked_id, blocked=True)
        if result.connection_removed:
            graph.queue_connection_state(pipe, viewer, body.blocked_id, connected=False)
        await pipe.execute()
    log.info(
        "block.created",
        blocker_id=viewer,
        blocked_id=body.blocked_id,
        created=result.created,
        connection_removed=result.connection_removed,
    )
    return {
        "blocked_id": body.blocked_id,
        "created": result.created,
        "connection_removed": result.connection_removed,
    }
