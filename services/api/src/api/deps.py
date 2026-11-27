"""Request dependencies: viewer identity, unit of work, Redis."""

from typing import Annotated

from fastapi import Depends, Header, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.errors import Unauthorized
from core.uow import UnitOfWork


def optional_viewer(
    x_viewer_id: Annotated[int | None, Header(description="Demo identity ('view as')")] = None,
) -> int | None:
    return x_viewer_id


def require_viewer(viewer: Annotated[int | None, Depends(optional_viewer)]) -> int:
    if viewer is None:
        raise Unauthorized("send the X-Viewer-Id header (demo identity)")
    return viewer


def sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.sessionmaker


def uow(sm: Annotated[async_sessionmaker[AsyncSession], Depends(sessionmaker)]) -> UnitOfWork:
    return UnitOfWork(sm)


def redis(request: Request) -> Redis:
    return request.app.state.clients.redis


Viewer = Annotated[int, Depends(require_viewer)]
OptionalViewer = Annotated[int | None, Depends(optional_viewer)]
UoW = Annotated[UnitOfWork, Depends(uow)]
RedisDep = Annotated[Redis, Depends(redis)]
