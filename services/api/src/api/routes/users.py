"""Profile reads (privacy-aware) and the demo persona list."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.deps import OptionalViewer, sessionmaker
from api.social import load_viewer, social_features
from core import demo
from core.errors import NotFound
from core.ranking import Candidate, Weights, rank

router = APIRouter(prefix="/v1", tags=["users"])
Sessions = Annotated[async_sessionmaker[AsyncSession], Depends(sessionmaker)]

PROFILE_SQL = text("""
SELECT u.id, u.handle, u.full_name, u.headline, u.title, u.bio, u.is_private,
       u.connection_count, u.company_id, co.name AS company, u.school_id, s.name AS school,
       u.city_id, ci.name AS city, ci.country, u.version, u.created_at
FROM users u
LEFT JOIN companies co ON co.id = u.company_id
LEFT JOIN schools s ON s.id = u.school_id
LEFT JOIN cities ci ON ci.id = u.city_id
WHERE u.id = :id
""")
RELATION_SQL = text("""
SELECT
  EXISTS (SELECT 1 FROM blocks WHERE (blocker_id = :v AND blocked_id = :u)
                                  OR (blocker_id = :u AND blocked_id = :v)) AS blocked,
  EXISTS (SELECT 1 FROM connections WHERE user_id = :v AND other_id = :u) AS connected
""")


@router.get("/users/{user_id}")
async def get_user(
    request: Request, user_id: Annotated[int, Path()], viewer: OptionalViewer, sm: Sessions
) -> dict[str, Any]:
    """A profile as the viewer may see it. Blocked (either way) or private-and-not-connected
    profiles are reported as not found, so the API never leaks their existence."""
    async with sm() as session:
        row = (await session.execute(PROFILE_SQL, {"id": user_id})).mappings().first()
        if row is None:
            raise NotFound(f"user {user_id} not found")
        is_self = viewer == user_id
        connected = False
        if viewer is not None and not is_self:
            rel = (await session.execute(RELATION_SQL, {"v": viewer, "u": user_id})).one()
            if rel.blocked:
                raise NotFound(f"user {user_id} not found")
            connected = bool(rel.connected)
    if row["is_private"] and not (is_self or connected):
        raise NotFound(f"user {user_id} not found")

    profile = dict(row)
    profile["created_at"] = row["created_at"].isoformat()
    if viewer is None or is_self:
        return {**profile, "degree": 0 if is_self else None, "mutual_count": 0, "reasons": []}

    redis = request.app.state.clients.redis
    ctx = await load_viewer(redis, viewer)
    feats = await social_features(redis, viewer, [user_id])
    cand = Candidate(
        id=user_id,
        raw_text_score=1.0,
        company_id=row["company_id"],
        school_id=row["school_id"],
        city_id=row["city_id"],
        company_name=row["company"],
        school_name=row["school"],
        city_name=row["city"],
        is_deg1=connected,
        mutuals=feats.mutuals[0],
    )
    r = rank(ctx.viewer, [cand], Weights.from_mapping(request.app.state.settings.ranking_weights))[
        0
    ]
    return {**profile, "degree": r.degree, "mutual_count": cand.mutuals, "reasons": r.reasons}


PERSONAS_SQL = text("""
SELECT u.id, u.handle, u.full_name, u.title, co.name AS company, ci.name AS city,
       u.connection_count
FROM users u
LEFT JOIN companies co ON co.id = u.company_id
LEFT JOIN cities ci ON ci.id = u.city_id
WHERE u.handle = ANY(:handles)
""")


@router.get("/demo/personas", tags=["demo"])
async def personas(sm: Sessions) -> list[dict[str, Any]]:
    """The scripted demo users. Use an `id` as the `X-Viewer-Id` header to "view as" them."""
    blurbs = dict(demo.PERSONAS)
    async with sm() as session:
        rows = (await session.execute(PERSONAS_SQL, {"handles": list(blurbs)})).mappings().all()
    by_handle = {r["handle"]: dict(r) for r in rows}
    return [{**by_handle[h], "blurb": blurbs[h]} for h, _ in demo.PERSONAS if h in by_handle]
