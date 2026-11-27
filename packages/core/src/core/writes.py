"""Write operations. Each runs inside a UnitOfWork and emits its outbox events.

Rule (PLAN.md Section 4): anything that changes an indexed field bumps `users.version`
and emits `user.updated`, so the indexer (the only index writer) always sees a strictly
higher external version.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.errors import Conflict, Forbidden, Invalid, NotFound
from core.events import pair_key
from core.uow import UnitOfWork

EDITABLE_FIELDS = (
    "full_name",
    "headline",
    "title",
    "bio",
    "company_id",
    "school_id",
    "city_id",
    "is_private",
)
CREATE_FIELDS = ("handle", *EDITABLE_FIELDS)


def _fk_or_unique(exc: IntegrityError) -> Exception:
    msg = str(exc.orig)
    if "foreign key" in msg:
        return Invalid("referenced company/school/city does not exist")
    if "unique" in msg or "duplicate key" in msg:
        return Conflict("handle already taken")
    return exc


async def _lock_users(uow: UnitOfWork, ids: list[int]) -> set[int]:
    """Row-lock users in id order (consistent order avoids deadlocks); return found ids."""
    rows = await uow.session.execute(
        text("SELECT id FROM users WHERE id = ANY(:ids) ORDER BY id FOR UPDATE"),
        {"ids": ids},
    )
    return {r[0] for r in rows}


async def _bump_connection_counts(uow: UnitOfWork, ids: list[int], delta: int) -> None:
    rows = await uow.session.execute(
        text(
            "UPDATE users SET connection_count = connection_count + :delta, "
            "version = version + 1, updated_at = now() "
            "WHERE id = ANY(:ids) RETURNING id, version"
        ),
        {"ids": ids, "delta": delta},
    )
    for user_id, version in sorted(rows.all()):
        uow.emit(
            "user",
            user_id,
            "user.updated",
            {"user_id": user_id, "version": version, "changed": ["connection_count"]},
        )


async def update_user(uow: UnitOfWork, user_id: int, changes: dict[str, Any]) -> int:
    """Apply profile edits; returns the new version."""
    changes = {k: v for k, v in changes.items() if k in EDITABLE_FIELDS}
    if not changes:
        raise Invalid("no editable fields given")
    assignments = ", ".join(f"{k} = :{k}" for k in changes)  # keys are whitelisted above
    try:
        row = (
            await uow.session.execute(
                text(
                    f"UPDATE users SET {assignments}, version = version + 1, "
                    "updated_at = now() WHERE id = :user_id RETURNING version"
                ),
                {**changes, "user_id": user_id},
            )
        ).first()
    except IntegrityError as exc:
        raise _fk_or_unique(exc) from exc
    if row is None:
        raise NotFound(f"user {user_id} not found")
    uow.emit(
        "user",
        user_id,
        "user.updated",
        {"user_id": user_id, "version": row[0], "changed": sorted(changes)},
    )
    return int(row[0])


async def create_user(uow: UnitOfWork, fields: dict[str, Any]) -> int:
    fields = {k: v for k, v in fields.items() if k in CREATE_FIELDS and v is not None}
    if not fields.get("handle") or not fields.get("full_name"):
        raise Invalid("handle and full_name are required")
    cols = ", ".join(fields)
    vals = ", ".join(f":{k}" for k in fields)
    try:
        row = (
            await uow.session.execute(
                text(f"INSERT INTO users ({cols}) VALUES ({vals}) RETURNING id, version"), fields
            )
        ).one()
    except IntegrityError as exc:
        raise _fk_or_unique(exc) from exc
    user_id, version = int(row[0]), int(row[1])
    uow.emit("user", user_id, "user.created", {"user_id": user_id, "version": version})
    return user_id


async def _require_pair(uow: UnitOfWork, a: int, b: int) -> None:
    if a == b:
        raise Invalid("a user cannot connect to or block themselves")
    found = await _lock_users(uow, sorted({a, b}))
    missing = {a, b} - found
    if missing:
        raise NotFound(f"user(s) not found: {sorted(missing)}")


async def _is_blocked(uow: UnitOfWork, a: int, b: int) -> bool:
    row = await uow.session.execute(
        text(
            "SELECT 1 FROM blocks WHERE (blocker_id = :a AND blocked_id = :b) "
            "OR (blocker_id = :b AND blocked_id = :a) LIMIT 1"
        ),
        {"a": a, "b": b},
    )
    return row.first() is not None


async def create_connection(uow: UnitOfWork, a: int, b: int) -> bool:
    """Create an accepted connection (both directions). Returns False if it already existed."""
    await _require_pair(uow, a, b)
    if await _is_blocked(uow, a, b):
        raise Forbidden("these users have blocked each other")
    rows = await uow.session.execute(
        text(
            "INSERT INTO connections (user_id, other_id) VALUES (:a, :b), (:b, :a) "
            "ON CONFLICT DO NOTHING RETURNING user_id"
        ),
        {"a": a, "b": b},
    )
    if not rows.all():
        return False
    uow.emit("connection", pair_key(a, b), "connection.created", {"user_id": a, "other_id": b})
    await _bump_connection_counts(uow, [a, b], +1)
    return True


async def _delete_connection_rows(uow: UnitOfWork, a: int, b: int) -> bool:
    rows = await uow.session.execute(
        text(
            "DELETE FROM connections WHERE (user_id = :a AND other_id = :b) "
            "OR (user_id = :b AND other_id = :a) RETURNING user_id"
        ),
        {"a": a, "b": b},
    )
    if not rows.all():
        return False
    uow.emit("connection", pair_key(a, b), "connection.deleted", {"user_id": a, "other_id": b})
    await _bump_connection_counts(uow, [a, b], -1)
    return True


async def delete_connection(uow: UnitOfWork, a: int, b: int) -> bool:
    await _require_pair(uow, a, b)
    return await _delete_connection_rows(uow, a, b)


@dataclass(frozen=True)
class BlockResult:
    created: bool
    connection_removed: bool


async def create_block(uow: UnitOfWork, blocker: int, blocked: int) -> BlockResult:
    """Block a user. Blocking also removes an existing connection between the two."""
    await _require_pair(uow, blocker, blocked)
    rows = await uow.session.execute(
        text(
            "INSERT INTO blocks (blocker_id, blocked_id) VALUES (:a, :b) "
            "ON CONFLICT DO NOTHING RETURNING blocker_id"
        ),
        {"a": blocker, "b": blocked},
    )
    if not rows.all():
        return BlockResult(created=False, connection_removed=False)
    removed = await _delete_connection_rows(uow, blocker, blocked)
    uow.emit(
        "block",
        pair_key(blocker, blocked),
        "block.created",
        {"blocker_id": blocker, "blocked_id": blocked},
    )
    return BlockResult(created=True, connection_removed=removed)
